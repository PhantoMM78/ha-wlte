"""Connectivity sensor of the WLTE integration."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import WlteConfigEntry, WlteCoordinator
from .entity import WlteEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WlteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the connectivity sensor."""
    async_add_entities([WlteConnectivitySensor(entry.runtime_data)])


class WlteConnectivitySensor(WlteEntity, BinarySensorEntity):
    """Whether the controller is reachable through the cloud."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "availability"

    def __init__(self, coordinator: WlteCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "availability")

    @property
    def available(self) -> bool:
        """Stay available so that a lost connection reads as disconnected."""
        return True

    @property
    def is_on(self) -> bool:
        """Return True when the API answers and reports the controller online."""
        return self.coordinator.last_update_success and self.coordinator.data.online
