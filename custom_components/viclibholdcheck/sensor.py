"""Sensors for Victorian Libraries Hold Check."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
import hashlib
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HoldsCoordinator, LibraryConfigEntry, get_accounts

Holds = list[dict[str, Any]]


def _brief(hold: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": hold["title"],
        "author": hold["author"],
        "status": hold["status"],
        "pickup_location": hold["pickup_location"],
        "pickup_by": hold["pickup_by"],
    }


def _count(pred: Callable[[dict[str, Any]], bool]) -> Callable[[Holds], int]:
    return lambda holds: sum(1 for h in holds if pred(h))


def _listing(pred: Callable[[dict[str, Any]], bool]) -> Callable[[Holds], dict]:
    return lambda holds: {"holds": [_brief(h) for h in holds if pred(h)]}


def _earliest_deadline(holds: Holds) -> datetime | None:
    dates = [h["pickup_expiry"] for h in holds if h["ready"] and h["pickup_expiry"]]
    return min(dates) if dates else None


@dataclass(frozen=True, kw_only=True)
class HoldSensorDescription(SensorEntityDescription):
    value_fn: Callable[[Holds], Any]
    attrs_fn: Callable[[Holds], dict[str, Any]] | None = None


SENSORS: tuple[HoldSensorDescription, ...] = (
    HoldSensorDescription(
        key="ready",
        translation_key="ready",
        icon="mdi:book-check",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count(lambda h: h["ready"]),
        attrs_fn=_listing(lambda h: h["ready"]),
    ),
    HoldSensorDescription(
        key="in_transit",
        translation_key="in_transit",
        icon="mdi:truck-delivery",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count(lambda h: h["in_transit"]),
        attrs_fn=_listing(lambda h: h["in_transit"]),
    ),
    HoldSensorDescription(
        key="placed",
        translation_key="placed",
        icon="mdi:book-clock",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count(lambda h: h["placed"]),
        attrs_fn=_listing(lambda h: h["placed"]),
    ),
    HoldSensorDescription(
        key="total",
        translation_key="total",
        icon="mdi:book-multiple",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=len,
        attrs_fn=_listing(lambda h: True),
    ),
    HoldSensorDescription(
        key="pickup_deadline",
        translation_key="pickup_deadline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_earliest_deadline,
    ),
)


def _short_id(user_id: str) -> str:
    """Stable short id so card numbers don't end up in registry identifiers."""
    return hashlib.sha1(user_id.encode()).hexdigest()[:10]  # noqa: S324


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LibraryConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    accounts = get_accounts(entry)
    async_add_entities(
        HoldSensor(
            coordinator,
            entry,
            account,
            description,
            is_main=index == 0,
            multi=len(accounts) > 1,
        )
        for index, account in enumerate(accounts)
        for description in SENSORS
    )


class HoldSensor(CoordinatorEntity[HoldsCoordinator], SensorEntity):
    """A holds summary sensor for one library account."""

    _attr_has_entity_name = True
    entity_description: HoldSensorDescription

    def __init__(
        self,
        coordinator: HoldsCoordinator,
        entry: LibraryConfigEntry,
        account: dict[str, str],
        description: HoldSensorDescription,
        *,
        is_main: bool,
        multi: bool,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._user_id = account["user_id"]

        # The main account keeps the ids used before linked accounts existed.
        if is_main:
            self._attr_unique_id = f"{entry.entry_id}_{description.key}"
            device_id = entry.entry_id
        else:
            short = _short_id(self._user_id)
            self._attr_unique_id = f"{entry.entry_id}_{short}_{description.key}"
            device_id = f"{entry.entry_id}_{short}"

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=f"Library holds ({account['name']})" if multi else "Library holds",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        return super().available and self._user_id in (self.coordinator.data or {})

    @property
    def native_value(self) -> Any:
        holds = (self.coordinator.data or {}).get(self._user_id)
        if holds is None:
            return None
        return self.entity_description.value_fn(holds)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        holds = (self.coordinator.data or {}).get(self._user_id)
        if holds is None:
            return None
        return self.entity_description.attrs_fn(holds)
