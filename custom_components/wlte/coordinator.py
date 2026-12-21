"""Data update coordinator of the WLTE integration."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    WlteAuthError,
    WlteClient,
    WlteCommandFailedError,
    WlteCommandUnknownError,
    WlteDevice,
    WlteDeviceNotFoundError,
    WlteError,
    WlteRateLimitError,
    WlteScopeError,
)
from .const import (
    CONF_DEVICE_ID,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

# How long a confirmed relay state may override an older cached one.
CONFIRMED_STATE_TTL = 60

type WlteConfigEntry = ConfigEntry[WlteCoordinator]


@dataclass(frozen=True, slots=True)
class _ConfirmedState:
    """Relay state confirmed by a command."""

    is_on: bool
    command_time: datetime | None
    expires_at: float


class WlteCoordinator(DataUpdateCoordinator[WlteDevice]):
    """Read the state of one controller and send relay commands to it."""

    config_entry: WlteConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: WlteConfigEntry, client: WlteClient
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
            ),
        )
        self.client = client
        self.device_id: str = entry.data[CONF_DEVICE_ID]
        self._command_lock = asyncio.Lock()
        self._confirmed: dict[int, _ConfirmedState] = {}

    async def _async_update_data(self) -> WlteDevice:
        """Fetch the state of the controller."""
        try:
            device = await self.client.async_get_device(self.device_id)
        except WlteAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except WlteRateLimitError as err:
            raise UpdateFailed(str(err), retry_after=err.retry_after) from err
        except WlteDeviceNotFoundError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="device_not_found"
            ) from err
        except WlteError as err:
            raise UpdateFailed(str(err)) from err
        return self._apply_confirmed(device)

    def _apply_confirmed(self, device: WlteDevice) -> WlteDevice:
        """Keep confirmed relay states while the cached state is older."""
        relays = dict(device.relays)
        now = time.monotonic()
        for index, confirmed in list(self._confirmed.items()):
            caught_up = (
                confirmed.command_time is not None
                and device.state_updated_at is not None
                and device.state_updated_at >= confirmed.command_time
            )
            if (
                caught_up
                or now >= confirmed.expires_at
                or relays.get(index) is confirmed.is_on
            ):
                del self._confirmed[index]
            else:
                relays[index] = confirmed.is_on
        return replace(device, relays=relays)

    async def async_set_relay(self, index: int, turn_on: bool) -> None:
        """Send one relay command on behalf of the user. It is never repeated."""
        async with self._command_lock:
            self._confirmed.pop(index, None)
            try:
                command_time = await self.client.async_set_relay(
                    self.device_id, index, turn_on
                )
            except WlteCommandUnknownError as err:
                await self.async_request_refresh()
                raise self._command_error("command_unknown", index) from err
            except WlteCommandFailedError as err:
                await self.async_request_refresh()
                raise self._command_error("command_failed", index) from err
            except WlteAuthError as err:
                self.config_entry.async_start_reauth(self.hass)
                raise self._command_error("invalid_auth", index) from err
            except WlteScopeError as err:
                raise self._command_error("missing_control_scope", index) from err
            except WlteError as err:
                _LOGGER.debug("Relay %s command rejected: %s", index, err)
                raise self._command_error("command_rejected", index) from err

            self._confirmed[index] = _ConfirmedState(
                turn_on, command_time, time.monotonic() + CONFIRMED_STATE_TTL
            )
            self.async_set_updated_data(
                replace(self.data, relays={**self.data.relays, index: turn_on})
            )

    @staticmethod
    def _command_error(key: str, index: int) -> HomeAssistantError:
        """Build a translated error of a relay command."""
        return HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key=key,
            translation_placeholders={"number": str(index)},
        )
