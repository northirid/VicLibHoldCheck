"""Data update coordinator for Victorian Libraries Hold Check."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import ApiError, AuthError, async_authenticate, async_get_holds
from .const import (
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    EVENT_HOLD_READY,
)

_LOGGER = logging.getLogger(__name__)

type LibraryConfigEntry = ConfigEntry[HoldsCoordinator]


class HoldsCoordinator(DataUpdateCoordinator[list[dict[str, Any]]]):
    """Poll HoldsGet and fire an event when a hold newly becomes ready."""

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

    async def _async_setup(self) -> None:
        stored = await self._store.async_load()
        self._notified = set((stored or {}).get("notified", []))

    async def _async_fetch(self) -> list[dict[str, Any]]:
        """Fetch holds, logging in again once if the stored session is rejected."""
        http = async_get_clientsession(self.hass)
        conf = dict(self.config_entry.data)
        try:
            return await async_get_holds(http, conf)
        except AuthError as err:
            _LOGGER.debug("Session rejected (%s); logging in again", err)

        # A failed login raises AuthError, which stops polling until re-auth,
        # so a wrong PIN is never retried in a loop.
        conf.update(await async_authenticate(http, conf))
        self.hass.config_entries.async_update_entry(self.config_entry, data=conf)
        try:
            return await async_get_holds(http, conf)
        except AuthError:
            _LOGGER.warning(
                "Holds request was rejected immediately after a successful login"
            )
            raise

    async def _async_update_data(self) -> list[dict[str, Any]]:
        try:
            holds = await self._async_fetch()
        except AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except ApiError as err:
            raise UpdateFailed(str(err)) from err

        ready = {h["hold_id"]: h for h in holds if h["ready"]}
        for hold_id in sorted(set(ready) - self._notified):
            hold = ready[hold_id]
            self.hass.bus.async_fire(
                EVENT_HOLD_READY,
                {
                    "hold_id": hold_id,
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

        return holds
