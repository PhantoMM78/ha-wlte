"""Config flow of the WLTE integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import probatio as vol

from .api import (
    WlteAuthError,
    WlteClient,
    WlteConnectionError,
    WlteDevice,
    WlteError,
    WlteRateLimitError,
    WlteScopeError,
)
from .const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_DEVICE_ID,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    MAX_UPDATE_INTERVAL,
    MIN_UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

CREDENTIALS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CLIENT_ID): TextSelector(),
        vol.Required(CONF_CLIENT_SECRET): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)


OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_UPDATE_INTERVAL): vol.All(
            NumberSelector(
                NumberSelectorConfig(
                    min=MIN_UPDATE_INTERVAL,
                    max=MAX_UPDATE_INTERVAL,
                    step=1,
                    unit_of_measurement="s",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Coerce(int),
        )
    }
)


class WlteOptionsFlow(OptionsFlowWithReload):
    """Change how often the cloud is polled."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the update interval."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA,
                {
                    CONF_UPDATE_INTERVAL: self.config_entry.options.get(
                        CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL
                    )
                },
            ),
        )


class WlteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a WLTE controller."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> WlteOptionsFlow:
        """Return the options flow."""
        return WlteOptionsFlow()

    def __init__(self) -> None:
        """Initialize the flow."""
        self._credentials: dict[str, str] = {}
        self._devices: dict[str, WlteDevice] = {}

    async def _async_fetch_devices(
        self, credentials: Mapping[str, str]
    ) -> tuple[list[WlteDevice], str]:
        """Check the credentials and list the devices, using read requests only."""
        client = WlteClient(
            async_get_clientsession(self.hass),
            credentials[CONF_CLIENT_ID],
            credentials[CONF_CLIENT_SECRET],
        )
        try:
            return await client.async_get_devices(), ""
        except WlteAuthError:
            return [], "invalid_auth"
        except WlteScopeError:
            return [], "missing_scope"
        except WlteRateLimitError:
            return [], "rate_limited"
        except WlteConnectionError:
            return [], "cannot_connect"
        except WlteError as err:
            _LOGGER.warning("Validation failed: %s", err)
            return [], "unknown"

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the API client keys."""
        errors: dict[str, str] = {}
        if user_input is not None:
            credentials = {key: value.strip() for key, value in user_input.items()}
            devices, error = await self._async_fetch_devices(credentials)
            if error:
                errors["base"] = error
            elif not devices:
                errors["base"] = "no_devices"
            else:
                configured = self._async_current_ids()
                self._devices = {
                    device.device_id: device
                    for device in devices
                    if device.device_id not in configured
                }
                if not self._devices:
                    return self.async_abort(reason="all_devices_configured")
                self._credentials = credentials
                return await self.async_step_device()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA,
                {
                    k: v
                    for k, v in (user_input or {}).items()
                    if k != CONF_CLIENT_SECRET
                },
            ),
            errors=errors,
        )

    async def async_step_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user choose one of the available devices."""
        if user_input is not None:
            device_id = user_input[CONF_DEVICE_ID]
            await self.async_set_unique_id(device_id)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=self._devices[device_id].name or f"WLTE {device_id}",
                data={**self._credentials, CONF_DEVICE_ID: device_id},
            )

        options = [
            SelectOptionDict(
                value=device_id,
                label=f"{device.name} ({device_id})" if device.name else device_id,
            )
            for device_id, device in self._devices.items()
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_DEVICE_ID): SelectSelector(
                    SelectSelectorConfig(
                        options=options, mode=SelectSelectorMode.DROPDOWN
                    )
                )
            }
        )
        suggested = {CONF_DEVICE_ID: options[0]["value"]} if len(options) == 1 else {}
        return self.async_show_form(
            step_id="device",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication after the credentials were rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for new credentials."""
        return await self._async_update_credentials(
            "reauth_confirm", self._get_reauth_entry(), user_input
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the credentials of an existing entry."""
        return await self._async_update_credentials(
            "reconfigure", self._get_reconfigure_entry(), user_input
        )

    async def _async_update_credentials(
        self, step_id: str, entry: Any, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            updates = {key: value.strip() for key, value in user_input.items()}
            devices, error = await self._async_fetch_devices(updates)
            if not error and entry.data[CONF_DEVICE_ID] not in {
                device.device_id for device in devices
            }:
                error = "device_not_found"
            if error:
                errors["base"] = error
            else:
                return self.async_update_reload_and_abort(entry, data_updates=updates)

        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA, {CONF_CLIENT_ID: entry.data[CONF_CLIENT_ID]}
            ),
            errors=errors,
        )
