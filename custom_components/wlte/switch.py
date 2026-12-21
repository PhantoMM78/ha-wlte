"""Relay switches of the WLTE integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import RELAY_COUNT
from .coordinator import WlteConfigEntry, WlteCoordinator
from .entity import WlteEntity

# Commands are serialized by the coordinator.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WlteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one switch per relay."""
    async_add_entities(
        WlteRelaySwitch(entry.runtime_data, index)
        for index in range(1, RELAY_COUNT + 1)
    )


class WlteRelaySwitch(WlteEntity, SwitchEntity):
    """One relay of the controller."""

    _attr_translation_key = "relay"

    def __init__(self, coordinator: WlteCoordinator, index: int) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, f"relay_{index}")
        self._index = index
        self._attr_translation_placeholders = {"number": str(index)}

    @property
    def available(self) -> bool:
        """Return whether the relay state is known."""
        device = self.coordinator.data
        return super().available and device.online and self._index in device.relays

    @property
    def is_on(self) -> bool | None:
        """Return the state of the relay."""
        return self.coordinator.data.relays.get(self._index)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch the relay on."""
        await self.coordinator.async_set_relay(self._index, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the relay off."""
        await self.coordinator.async_set_relay(self._index, False)
