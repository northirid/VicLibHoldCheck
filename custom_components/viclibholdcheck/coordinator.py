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

from .api import (
    ApiError,
    AuthError,
    async_authenticate,
    async_get_holds,
    async_refresh_session,
)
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

# How often to re-read the list of linked accounts (and refresh the session)
# when linked accounts are enabled. Also done once on every startup/reload.
ACCOUNTS_REFRESH_INTERVAL = 24 * 60 * 60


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
        self._last_refresh: float | None = None

    async def _async_setup(self) -> None:
        stored = await self._store.async_load()
        self._notified = set((stored or {}).get("notified", []))

    def _refresh_due(self) -> bool:
        last = self._last_refresh
        return last is None or time.monotonic() - last > ACCOUNTS_REFRESH_INTERVAL

    async def _async_refresh_session(
        self, http: aiohttp.ClientSession, conf: dict[str, Any]
    ) -> None:
        """Refresh the session and account list; ``conf`` is updated in place.

        Uses the stored AuthToken first (no PIN involved). Only if the library
        rejects that does it fall back to a full card + PIN login. A rejected
        login raises AuthError, which stops polling until re-auth, so a wrong
        PIN is never retried in a loop.

        Each outcome is logged at INFO so the timing of every login is visible.
        """
        self._last_refresh = time.monotonic()
        before = [a["user_id"] for a in get_accounts(self.config_entry)]
        try:
            conf.update(await async_refresh_session(http, conf))
            _LOGGER.info("Refreshed the library session from the saved token")
        except AuthError as err:
            _LOGGER.info(
                "Saved library session was rejected (%s); logging in with "
                "card number and PIN",
                err,
            )
            conf.update(await async_authenticate(http, conf))
            _LOGGER.info("Logged in to the library with card number and PIN")
        self.hass.config_entries.async_update_entry(self.config_entry, data=conf)

        after = [a["user_id"] for a in get_accounts(self.config_entry)]
        if after != before and self.data is not None:
            # Entities are created per account at setup, so rebuild them.
            _LOGGER.info("Linked accounts changed; reloading the integration")
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)

    async def _async_fetch_linked(
        self,
        http: aiohttp.ClientSession,
        conf: dict[str, Any],
        accounts: list[dict[str, str]],
        result: dict[str, Holds],
    ) -> None:
        """Fetch linked accounts into ``result``, skipping any that fail."""
        for account in accounts:
            uid = account["user_id"]
            try:
                result[uid] = await async_get_holds(http, conf, uid)
            except ApiError as err:
                _LOGGER.warning(
                    "Could not read holds for %s: %s", account["name"], err
                )
                if self.data and uid in self.data:
                    result[uid] = self.data[uid]  # keep the last known state

    async def _async_fetch(self) -> dict[str, Holds]:
        """Fetch holds for every account, refreshing the session if needed."""
        http = async_get_clientsession(self.hass)
        conf = dict(self.config_entry.data)
        include_linked = bool(self.config_entry.options.get(CONF_INCLUDE_LINKED))
        refreshed = False

        if include_linked and self._refresh_due():
            await self._async_refresh_session(http, conf)
            refreshed = True
            if len(get_accounts(self.config_entry)) == 1:
                _LOGGER.warning(
                    "Linked accounts are enabled, but the library lists no "
                    "linked accounts for this login"
                )

        try:
            main = await async_get_holds(http, conf)
        except AuthError as err:
            if refreshed:
                _LOGGER.warning(
                    "Holds request was rejected immediately after a fresh session"
                )
                raise
            _LOGGER.debug("Session rejected (%s); refreshing it", err)
            await self._async_refresh_session(http, conf)
            try:
                main = await async_get_holds(http, conf)
            except AuthError:
                _LOGGER.warning(
                    "Holds request was rejected immediately after a fresh session"
                )
                raise

        accounts = get_accounts(self.config_entry)
        _LOGGER.debug("Reading holds for %d account(s)", len(accounts))
        result: dict[str, Holds] = {accounts[0]["user_id"]: main}
        await self._async_fetch_linked(http, conf, accounts[1:], result)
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
