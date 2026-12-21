"""Base entity of the WLTE integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import WlteCoordinator


class WlteEntity(CoordinatorEntity[WlteCoordinator]):
    """Entity that belongs to a WLTE controller."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: WlteCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        device_id = coordinator.device_id
        self._attr_unique_id = f"{device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=coordinator.data.name or coordinator.config_entry.title,
            manufacturer=MANUFACTURER,
            model=coordinator.data.device_type,
            serial_number=device_id,
        )
