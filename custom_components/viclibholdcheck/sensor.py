"""Sensors for Victorian Libraries Hold Check."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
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
from .coordinator import HoldsCoordinator, LibraryConfigEntry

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


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LibraryConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(HoldSensor(coordinator, entry, d) for d in SENSORS)


class HoldSensor(CoordinatorEntity[HoldsCoordinator], SensorEntity):
    """A holds summary sensor."""

    _attr_has_entity_name = True
    entity_description: HoldSensorDescription

    def __init__(
        self,
        coordinator: HoldsCoordinator,
        entry: LibraryConfigEntry,
        description: HoldSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Library holds",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
