"""Data update coordinator for Victorian Libraries Hold Check."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
import logging
import time
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import ApiError, AuthError, async_authenticate, async_get_holds
from .const import (
    CONF_ACCOUNTS,
    CONF_INCLUDE_LINKED,
    CONF_SCAN_INTERVAL,
    CONF_USER_ID,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    EVENT_HOLD_READY,
)

_LOGGER = logging.getLogger(__name__)

type LibraryConfigEntry = ConfigEntry[HoldsCoordinator]

Holds = list[dict[str, Any]]

# Minimum gap between "fresh login to fix linked accounts" attempts. Every login
# registers a device on the library account, so don't do it on every poll.
LINKED_RELOGIN_INTERVAL = 6 * 60 * 60


def get_accounts(entry: ConfigEntry) -> list[dict[str, str]]:
    """Accounts to read: the logged-in one first, then linked ones if enabled."""
    data = entry.data
    main_id = data[CONF_USER_ID]
    stored: list[Mapping[str, str]] = data.get(CONF_ACCOUNTS) or []
    names = {a["user_id"]: a["name"] for a in stored}
    accounts = [{"user_id": main_id, "name": names.get(main_id) or "Library"}]
    if entry.options.get(CONF_INCLUDE_LINKED):
        accounts += [
            {"user_id": a["user_id"], "name": a["name"]}
            for a in stored
            if a["user_id"] != main_id
        ]
    return accounts


class HoldsCoordinator(DataUpdateCoordinator[dict[str, Holds]]):
    """Poll HoldsGet and fire an event when a hold newly becomes ready.

    ``data`` maps each account's user id to its holds.
    """

    config_entry: LibraryConfigEntry

    def __init__(self, hass: HomeAssistant, entry: LibraryConfigEntry) -> None:
        minutes = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(minutes=minutes),
        )
        self._store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}"
        )
        self._notified: set[str] = set()
        self._last_linked_login: float | None = None

    async def _async_setup(self) -> None:
        stored = await self._store.async_load()
        self._notified = set((stored or {}).get("notified", []))

    async def _async_login(
        self, http: aiohttp.ClientSession, conf: dict[str, Any]
    ) -> None:
        """Log in again and persist the new session (conf is updated in place)."""
        # A failed login raises AuthError, which stops polling until re-auth,
        # so a wrong PIN is never retried in a loop.
        conf.update(await async_authenticate(http, conf))
        self.hass.config_entries.async_update_entry(self.config_entry, data=conf)

    def _may_refresh_for_linked(self) -> bool:
        last = self._last_linked_login
        return last is None or time.monotonic() - last > LINKED_RELOGIN_INTERVAL

    async def _async_fetch_linked(
        self,
        http: aiohttp.ClientSession,
        conf: dict[str, Any],
        accounts: list[dict[str, str]],
        result: dict[str, Holds],
    ) -> list[tuple[str, ApiError]]:
        """Fetch linked accounts into ``result``; return the ones that failed."""
        failed: list[tuple[str, ApiError]] = []
        for account in accounts:
            uid = account["user_id"]
            try:
                result[uid] = await async_get_holds(http, conf, uid)
            except ApiError as err:
                failed.append((account["name"], err))
                result.pop(uid, None)
                if self.data and uid in self.data:
                    result[uid] = self.data[uid]  # keep the last known state
        return failed

    async def _async_fetch(self) -> dict[str, Holds]:
        """Fetch holds for every account, logging in again if needed."""
        http = async_get_clientsession(self.hass)
        conf = dict(self.config_entry.data)
        fresh_login = False

        # Learn the linked accounts on first run after the option is switched on.
        if self.config_entry.options.get(CONF_INCLUDE_LINKED) and not conf.get(
            CONF_ACCOUNTS
        ):
            await self._async_login(http, conf)
            fresh_login = True

        try:
            main = await async_get_holds(http, conf)
        except AuthError as err:
            _LOGGER.debug("Session rejected (%s); logging in again", err)
            await self._async_login(http, conf)
            fresh_login = True
            try:
                main = await async_get_holds(http, conf)
            except AuthError:
                _LOGGER.warning(
                    "Holds request was rejected immediately after a successful login"
                )
                raise

        accounts = get_accounts(self.config_entry)
        result: dict[str, Holds] = {accounts[0]["user_id"]: main}
        failed = await self._async_fetch_linked(http, conf, accounts[1:], result)

        # The session may predate a change to the linked accounts (e.g. they were
        # removed and re-added in the app). Log in once more, at most every few
        # hours, which also refreshes the stored list of linked accounts.
        if failed and not fresh_login and self._may_refresh_for_linked():
            self._last_linked_login = time.monotonic()
            _LOGGER.info("Linked accounts failed; logging in again to refresh them")
            try:
                await self._async_login(http, conf)
            except ApiError as err:
                _LOGGER.warning("Fresh login for linked accounts failed: %s", err)
            else:
                accounts = get_accounts(self.config_entry)
                result = {accounts[0]["user_id"]: main}
                failed = await self._async_fetch_linked(
                    http, conf, accounts[1:], result
                )

        for name, err in failed:
            _LOGGER.warning("Could not read holds for %s: %s", name, err)
        return result

    async def _async_update_data(self) -> dict[str, Holds]:
        try:
            data = await self._async_fetch()
        except AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except ApiError as err:
            raise UpdateFailed(str(err)) from err

        names = {a["user_id"]: a["name"] for a in get_accounts(self.config_entry)}
        ready: dict[str, tuple[str, dict[str, Any]]] = {}
        for uid, holds in data.items():
            for hold in holds:
                if hold["ready"]:
                    ready[hold["hold_id"]] = (uid, hold)

        for hold_id in sorted(set(ready) - self._notified):
            uid, hold = ready[hold_id]
            self.hass.bus.async_fire(
                EVENT_HOLD_READY,
                {
                    "hold_id": hold_id,
                    "account": names.get(uid),
                    "title": hold["title"],
                    "author": hold["author"],
                    "pickup_location": hold["pickup_location"],
                    "pickup_by": hold["pickup_by"],
                },
            )

        # Forget holds that are no longer ready so a re-ready hold notifies again.
        current = set(ready)
        if current != self._notified:
            self._notified = current
            await self._store.async_save({"notified": sorted(current)})

        return data
