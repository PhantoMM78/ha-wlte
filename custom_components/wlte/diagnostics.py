"""Diagnostics of the WLTE integration. Credentials are not included."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from .api import WlteError
from .coordinator import WlteConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: WlteConfigEntry
) -> dict[str, Any]:
    """Return the last known state and the device configuration."""
    coordinator = entry.runtime_data
    try:
        config = await coordinator.client.async_get_device_config(coordinator.device_id)
    except WlteError as err:
        config = {"error": str(err)}
    config.pop("deviceId", None)

    device = asdict(coordinator.data)
    device.pop("device_id")
    device.pop("name")
    device["sensors"] = {
        f"{kind}_{index}": reading
        for (kind, index), reading in device["sensors"].items()
    }
    return {
        "last_update_success": coordinator.last_update_success,
        "device": device,
        "config": config,
    }
