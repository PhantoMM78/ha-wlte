"""Tests of setup, entities and relay commands."""

import logging

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.wlte.api import WlteClient
from custom_components.wlte.const import API_BASE_URL, DOMAIN

from .conftest import (
    COMMAND_URL,
    DEVICE_ID,
    DEVICES_URL,
    TOKEN,
    TOKEN_URL,
    command,
    command_posts,
    device_list,
)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _entity_id(hass: HomeAssistant, platform: str, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{DEVICE_ID}_{key}"
    )
    assert entity_id
    return entity_id


def _state(hass: HomeAssistant, platform: str, key: str) -> str:
    return hass.states.get(_entity_id(hass, platform, key)).state


async def _switch(hass: HomeAssistant, index: int, service: str = "turn_on") -> None:
    await hass.services.async_call(
        "switch",
        service,
        {"entity_id": _entity_id(hass, "switch", f"relay_{index}")},
        blocking=True,
    )


async def test_setup_and_reload_send_no_commands(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """Nine entities appear; setup, reload and unload only read."""
    await _setup(hass, entry)
    registry = er.async_get(hass)
    assert len(er.async_entries_for_config_entry(registry, entry.entry_id)) == 9
    assert [_state(hass, "switch", f"relay_{i}") for i in range(1, 5)] == [
        "off",
        "off",
        "on",
        "off",
    ]
    assert _state(hass, "sensor", "temperature_2") == "-3.2"
    assert _state(hass, "sensor", "humidity_1") == "40"
    assert _state(hass, "binary_sensor", "availability") == "on"

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not command_posts(mock_api)
    assert not [c for c in mock_api.mock_calls if c[1].path.endswith(DEVICE_ID)]


async def test_offline(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    entry: MockConfigEntry,
) -> None:
    """An offline controller cannot be switched."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.get(DEVICES_URL, json=device_list(online=False))
    await _setup(hass, entry)
    assert _state(hass, "switch", "relay_1") == "unavailable"
    assert _state(hass, "sensor", "temperature_1") == "unavailable"
    assert _state(hass, "binary_sensor", "availability") == "off"


async def test_connection_lost(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """A lost connection is reported by the connectivity sensor."""
    await _setup(hass, entry)
    mock_api.clear_requests()
    mock_api.get(DEVICES_URL, exc=TimeoutError())
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, "switch", "relay_1") == "unavailable"
    assert _state(hass, "binary_sensor", "availability") == "off"


async def test_setup_retry_and_auth_failure(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    entry: MockConfigEntry,
) -> None:
    """Rejected keys start reauthentication."""
    aioclient_mock.post(TOKEN_URL, status=401, json={"code": "AUTH_INVALID"})
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == [SOURCE_REAUTH]


@pytest.mark.parametrize(
    ("service", "action"), [("turn_on", "ON"), ("turn_off", "OFF")]
)
async def test_command(
    hass: HomeAssistant,
    mock_api: AiohttpClientMocker,
    entry: MockConfigEntry,
    service: str,
    action: str,
) -> None:
    """One command for one relay; the confirmed state survives a stale poll."""
    mock_api.post(
        COMMAND_URL, status=202, json={"data": {"command": command("SUCCESS")}}
    )
    await _setup(hass, entry)
    index = 1 if action == "ON" else 3
    await _switch(hass, index, service)

    posts = command_posts(mock_api)
    assert len(posts) == 1
    assert posts[0][2] == {"relays": [{"index": index, "action": action}]}
    assert posts[0][3]["Idempotency-Key"]
    assert _state(hass, "switch", f"relay_{index}") == action.lower()
    assert _state(hass, "switch", "relay_2") == "off"

    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, "switch", f"relay_{index}") == action.lower()


async def test_command_is_polled(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """A pending command is queried, not sent again."""
    mock_api.post(COMMAND_URL, status=202, json={"data": {"command": command("SENT")}})
    mock_api.get(f"{API_BASE_URL}/commands/cmd1", json={"data": command("SUCCESS")})
    await _setup(hass, entry)
    await _switch(hass, 2)
    assert len(command_posts(mock_api)) == 1
    assert _state(hass, "switch", "relay_2") == "on"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"exc": TimeoutError()},
        {"status": 202, "json": {"data": {"command": command("TIMEOUT")}}},
        {"status": 202, "json": {"data": {"command": command("FAILED")}}},
        {"status": 202, "json": {"data": {"command": command("SENT")}}},
        {"status": 503, "json": {"code": "GATEWAY_UNAVAILABLE"}},
        {"status": 401, "json": {"code": "AUTH_EXPIRED"}},
        {"status": 409, "json": {"code": "DEVICE_BUSY"}},
        {"status": 403, "json": {"code": "AUTH_SCOPE_DENIED"}},
        {"status": 202, "text": "broken"},
    ],
)
async def test_command_is_never_repeated(
    hass: HomeAssistant,
    mock_api: AiohttpClientMocker,
    entry: MockConfigEntry,
    kwargs: dict,
) -> None:
    """Any failure raises an error after exactly one POST."""
    mock_api.post(COMMAND_URL, **kwargs)
    mock_api.get(f"{API_BASE_URL}/commands/cmd1", json={"data": command("SENT")})
    await _setup(hass, entry)
    with pytest.raises(HomeAssistantError):
        await _switch(hass, 1)
    assert len(command_posts(mock_api)) == 1
    assert _state(hass, "switch", "relay_1") == "off"


async def test_token_renewal_and_no_secrets_in_logs(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The token is reused, renewed when expired, and never logged."""
    caplog.set_level(logging.DEBUG)
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.get(DEVICES_URL, json=device_list())
    client = WlteClient(
        async_get_clientsession(hass),
        "id",
        "very-secret",
    )

    def token_calls() -> int:
        return sum(str(c[1]) == TOKEN_URL for c in aioclient_mock.mock_calls)

    await client.async_get_device(DEVICE_ID)
    await client.async_get_device(DEVICE_ID)
    assert token_calls() == 1
    client._token_expires_at = 0
    await client.async_get_device(DEVICE_ID)
    assert token_calls() == 2
    assert "very-secret" not in caplog.text
    assert "token-1" not in caplog.text


async def test_two_controllers(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """Controllers are separate entries; a command reaches only its own one."""
    other_id = "xyz987654321"
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.get(
        DEVICES_URL,
        json=device_list(name="Name from API", device_ids=(DEVICE_ID, other_id)),
    )
    aioclient_mock.post(
        COMMAND_URL, status=202, json={"data": {"command": command("SUCCESS")}}
    )
    other = MockConfigEntry(
        domain=DOMAIN,
        title="Second",
        unique_id=other_id,
        data={**entry.data, "device_id": other_id},
    )
    await _setup(hass, entry)
    await _setup(hass, other)

    registry = er.async_get(hass)
    for item in (entry, other):
        entities = er.async_entries_for_config_entry(registry, item.entry_id)
        assert len(entities) == 9
        device = dr.async_get(hass).async_get(entities[0].device_id)
        assert device
        assert device.name == "Name from API"

    await _switch(hass, 1)
    assert len(command_posts(aioclient_mock)) == 1
    assert _state(hass, "switch", "relay_1") == "on"
    other_relay = registry.async_get_entity_id("switch", DOMAIN, f"{other_id}_relay_1")
    assert hass.states.get(other_relay).state == "off"
