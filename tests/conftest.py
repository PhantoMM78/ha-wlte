"""Fixtures. The API is always mocked: no test can reach a real relay."""

from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.wlte import api
from custom_components.wlte.const import API_BASE_URL, DOMAIN

DEVICE_ID = "abc123456789"
DATA = {"client_id": "id", "client_secret": "secret", "device_id": DEVICE_ID}
TOKEN_URL = f"{API_BASE_URL}/auth/token"
DEVICES_URL = f"{API_BASE_URL}/devices"
COMMAND_URL = f"{API_BASE_URL}/devices/{DEVICE_ID}/relays/commands"
TOKEN = {"code": "SUCCESS", "data": {"accessToken": "token-1", "expiresIn": 3600}}


def device_list(online: bool = True) -> dict[str, Any]:
    """Return a device list response as documented."""
    return {
        "code": "SUCCESS",
        "data": {
            "devices": [
                {
                    "deviceId": DEVICE_ID,
                    "name": "Controller",
                    "deviceType": "SM4_T_TH",
                    "status": "ONLINE" if online else "OFFLINE",
                    "stateUpdatedAt": "2026-01-01T10:00:00.000Z",
                    "peripherals": {
                        "relays": [{"index": i, "on": i == 3} for i in range(1, 5)],
                        "sensors": [
                            {"index": i, "type": k, "value": v, "status": "ONLINE"}
                            for i, k, v in (
                                (1, "TEMP", 21.5),
                                (1, "HUMI", 40),
                                (2, "TEMP", -3.2),
                                (2, "HUMI", 80),
                            )
                        ],
                    },
                }
            ],
            "pagination": {"hasNext": False},
        },
    }


def command(status: str) -> dict[str, Any]:
    """Return a command object."""
    return {"id": "cmd1", "status": status, "createdAt": "2026-01-01T10:05:00Z"}


def command_posts(mock: AiohttpClientMocker) -> list:
    """Return the relay commands that were sent."""
    return [call for call in mock.mock_calls if str(call[1]) == COMMAND_URL]


@pytest.fixture(autouse=True)
def auto_enable(enable_custom_integrations: None) -> None:
    """Load the integration under test."""


@pytest.fixture(autouse=True)
def no_poll_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not sleep while polling a command."""
    monkeypatch.setattr(api, "COMMAND_POLL_INTERVAL", 0)


@pytest.fixture
def entry() -> MockConfigEntry:
    """Return a config entry."""
    return MockConfigEntry(domain=DOMAIN, title="Дача", unique_id=DEVICE_ID, data=DATA)


@pytest.fixture
def mock_api(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """Mock authentication and the device list."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.get(DEVICES_URL, json=device_list())
    return aioclient_mock
