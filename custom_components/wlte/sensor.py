"""Temperature and humidity sensors of the WLTE integration."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import WlteSensorReading
from .const import SENSOR_INDEXES
from .coordinator import WlteConfigEntry, WlteCoordinator
from .entity import WlteEntity

PARALLEL_UPDATES = 0

# API reading type -> (entity key, device class)
SENSOR_TYPES = {
    "TEMP": ("temperature", SensorDeviceClass.TEMPERATURE),
    "HUMI": ("humidity", SensorDeviceClass.HUMIDITY),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WlteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add temperature and humidity for both sensor inputs."""
    async_add_entities(
        WlteSensor(entry.runtime_data, kind, index)
        for index in SENSOR_INDEXES
        for kind in SENSOR_TYPES
    )


class WlteSensor(WlteEntity, SensorEntity):
    """One reading of a sensor input."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: WlteCoordinator, kind: str, index: int) -> None:
        """Initialize the sensor."""
        key, device_class = SENSOR_TYPES[kind]
        super().__init__(coordinator, f"{key}_{index}")
        self._reading_key = (kind, index)
        self._attr_device_class = device_class
        self._attr_translation_key = key
        self._attr_translation_placeholders = {"number": str(index)}

    @property
    def _reading(self) -> WlteSensorReading | None:
        return self.coordinator.data.sensors.get(self._reading_key)

    @property
    def available(self) -> bool:
        """Return whether the probe delivers a reading."""
        reading = self._reading
        return (
            super().available
            and self.coordinator.data.online
            and reading is not None
            and reading.status in (None, "ONLINE")
        )

    @property
    def native_value(self) -> float | None:
        """Return the measured value."""
        return reading.value if (reading := self._reading) else None

    @property
    def native_unit_of_measurement(self) -> str:
        """Return the unit of the reading."""
        if self.device_class is SensorDeviceClass.HUMIDITY:
            return PERCENTAGE
        if (reading := self._reading) and reading.unit in ("°F", "℉"):
            return UnitOfTemperature.FAHRENHEIT
        return UnitOfTemperature.CELSIUS
