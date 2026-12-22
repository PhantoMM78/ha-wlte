"""Tests of the config flow."""

from datetime import timedelta

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.wlte.const import DOMAIN

from .conftest import (
    DATA,
    DEVICE_ID,
    DEVICES_URL,
    TOKEN,
    TOKEN_URL,
    command_posts,
    device_list,
)

CREDENTIALS = {k: DATA[k] for k in ("client_id", "client_secret")}


async def _submit(hass: HomeAssistant):
    """Submit the API client keys."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["step_id"] == "user"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )


async def _choose(hass: HomeAssistant, result, device_id: str = DEVICE_ID):
    """Pick a device from the list."""
    assert result["step_id"] == "device"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"device_id": device_id}
    )
    await hass.async_block_till_done()
    return result


def _options(result) -> list[dict[str, str]]:
    """Return the entries of the drop-down list."""
    return next(iter(result["data_schema"].schema.values())).config["options"]


async def test_user_flow(hass: HomeAssistant, mock_api: AiohttpClientMocker) -> None:
    """Keys, then a choice from the list; no command is sent."""
    result = await _submit(hass)
    assert _options(result) == [
        {"value": DEVICE_ID, "label": f"Controller ({DEVICE_ID})"}
    ]
    result = await _choose(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Controller"
    assert result["data"] == DATA
    assert not command_posts(mock_api)


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (401, {"code": "AUTH_INVALID"}, "invalid_auth"),
        (403, {"code": "APP_DISABLED"}, "invalid_auth"),
        (429, {"code": "RATE_LIMITED"}, "rate_limited"),
        (500, {"code": "INTERNAL_ERROR"}, "unknown"),
    ],
)
async def test_token_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    status: int,
    body: dict,
    error: str,
) -> None:
    """Token errors are shown in the form."""
    aioclient_mock.post(TOKEN_URL, status=status, json=body)
    result = await _submit(hass)
    assert result["errors"] == {"base": error}


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"exc": TimeoutError()}, "cannot_connect"),
        ({"status": 403, "json": {"code": "AUTH_SCOPE_DENIED"}}, "missing_scope"),
        ({"json": {"code": "SUCCESS", "data": {"devices": []}}}, "no_devices"),
        ({"text": "<html>"}, "unknown"),
    ],
)
async def test_device_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    kwargs: dict,
    error: str,
) -> None:
    """Device list errors are shown in the form."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.get(DEVICES_URL, **kwargs)
    result = await _submit(hass)
    assert result["errors"] == {"base": error}


async def test_all_configured(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """One device cannot be added twice."""
    entry.add_to_hass(hass)
    result = await _submit(hass)
    assert result["reason"] == "all_devices_configured"


async def test_only_new_devices_are_offered(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """A configured controller is left out of the list."""
    other = "xyz987654321"
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.get(DEVICES_URL, json=device_list(device_ids=(DEVICE_ID, other)))
    entry.add_to_hass(hass)
    result = await _submit(hass)
    assert [o["value"] for o in _options(result)] == [other]
    result = await _choose(hass, result, other)
    assert result["data"]["device_id"] == other
    assert not command_posts(aioclient_mock)


@pytest.mark.parametrize("source", ["reauth", "reconfigure"])
async def test_update_credentials(
    hass: HomeAssistant,
    mock_api: AiohttpClientMocker,
    entry: MockConfigEntry,
    source: str,
) -> None:
    """New keys replace the old ones and the device stays."""
    entry.add_to_hass(hass)
    if source == "reauth":
        result = await entry.start_reauth_flow(hass)
    else:
        result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"client_id": "new", "client_secret": "new-secret"}
    )
    await hass.async_block_till_done()
    assert result["reason"] == f"{source}_successful"
    assert entry.data == {**DATA, "client_id": "new", "client_secret": "new-secret"}
    assert not command_posts(mock_api)


async def test_title_without_api_name(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A neutral title is built when the API has no name."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.get(DEVICES_URL, json=device_list(name=None))
    result = await _choose(hass, await _submit(hass))
    assert result["title"] == f"WLTE {DEVICE_ID}"


async def test_options(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """The interval is limited, saved and applied without any command."""
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval == timedelta(seconds=30)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    for value in (29, 601):
        with pytest.raises(InvalidData):
            await hass.config_entries.options.async_configure(
                result["flow_id"], {"update_interval": value}
            )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"update_interval": 300}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {"update_interval": 300}
    assert entry.runtime_data.update_interval == timedelta(seconds=300)
    assert not command_posts(mock_api)
