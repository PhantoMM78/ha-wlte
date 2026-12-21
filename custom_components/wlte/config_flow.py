"""Config flow of the WLTE integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import probatio as vol

from .api import (
    WlteAuthError,
    WlteClient,
    WlteConnectionError,
    WlteDeviceNotFoundError,
    WlteError,
    WlteRateLimitError,
    WlteScopeError,
)
from .const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_DEVICE_ID,
    DEFAULT_NAME,
    DOMAIN,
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
USER_SCHEMA = CREDENTIALS_SCHEMA.extend({vol.Required(CONF_DEVICE_ID): TextSelector()})


class WlteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a WLTE controller."""

    VERSION = 1

    async def _async_validate(self, data: Mapping[str, str]) -> str | None:
        """Check credentials and device with read requests only."""
        client = WlteClient(
            async_get_clientsession(self.hass),
            data[CONF_CLIENT_ID],
            data[CONF_CLIENT_SECRET],
        )
        try:
            await client.async_get_device(data[CONF_DEVICE_ID])
        except WlteAuthError:
            return "invalid_auth"
        except WlteScopeError:
            return "missing_scope"
        except WlteRateLimitError:
            return "rate_limited"
        except WlteConnectionError:
            return "cannot_connect"
        except WlteDeviceNotFoundError:
            return "device_not_found"
        except WlteError as err:
            _LOGGER.warning("Validation failed: %s", err)
            return "unknown"
        return None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle setup started by the user."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {key: value.strip() for key, value in user_input.items()}
            await self.async_set_unique_id(data[CONF_DEVICE_ID])
            self._abort_if_unique_id_configured()
            if error := await self._async_validate(data):
                errors["base"] = error
            else:
                return self.async_create_entry(title=DEFAULT_NAME, data=data)

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                USER_SCHEMA,
                {
                    k: v
                    for k, v in (user_input or {}).items()
                    if k != CONF_CLIENT_SECRET
                },
            ),
            errors=errors,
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
            if error := await self._async_validate({**entry.data, **updates}):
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
