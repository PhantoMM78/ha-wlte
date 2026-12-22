"""Asynchronous client for the WLTE OpenAPI."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from http import HTTPStatus
import logging
import time
from typing import Any
from urllib.parse import quote
import uuid

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import API_BASE_URL

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = 15
# A relay command may be held open until the controller confirms it.
COMMAND_TIMEOUT = 30
TOKEN_EXPIRY_MARGIN = 120
DEFAULT_TOKEN_LIFETIME = 3600
COMMAND_POLL_ATTEMPTS = 5
COMMAND_POLL_INTERVAL = 2.0
PAGE_SIZE = 100
MAX_PAGES = 20


class WlteError(Exception):
    """Base error of the WLTE client."""


class WlteConnectionError(WlteError):
    """The API could not be reached or did not answer in time."""


class WlteAuthError(WlteError):
    """The API client credentials were rejected."""


class WlteApiError(WlteError):
    """The API returned an error."""

    def __init__(self, status: int, code: str) -> None:
        """Initialize the error."""
        super().__init__(f"WLTE API error: HTTP {status}, code {code}")
        self.status = status
        self.code = code


class WlteScopeError(WlteApiError):
    """The API client lacks a required scope."""


class WlteRateLimitError(WlteApiError):
    """Too many requests."""

    def __init__(self, status: int, code: str, retry_after: float | None) -> None:
        """Initialize the error."""
        super().__init__(status, code)
        self.retry_after = retry_after


class WlteDeviceNotFoundError(WlteError):
    """The device is not available to this API client."""


class WlteCommandFailedError(WlteError):
    """The platform confirmed that a command was not completed."""


class WlteCommandUnknownError(WlteError):
    """A command may or may not have been executed."""


@dataclass(frozen=True, slots=True)
class WlteSensorReading:
    """One sensor reading."""

    value: float
    unit: str | None
    status: str | None


@dataclass(frozen=True, slots=True)
class WlteDevice:
    """State of a controller."""

    device_id: str
    name: str | None
    device_type: str | None
    online: bool
    relays: Mapping[int, bool]
    sensors: Mapping[tuple[str, int], WlteSensorReading]
    state_updated_at: datetime | None


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an RFC3339 timestamp, returning None when it is unusable."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def _items(container: Mapping[str, Any], key: str) -> list[dict[str, Any]]:
    """Return the list of objects stored under a key."""
    value = container.get(key)
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def parse_device(raw: Mapping[str, Any]) -> WlteDevice:
    """Convert a device object of the API."""
    peripherals = raw.get("peripherals")
    if not isinstance(peripherals, dict):
        peripherals = {}

    relays: dict[int, bool] = {}
    for item in _items(peripherals, "relays"):
        index, is_on = item.get("index"), item.get("on")
        if isinstance(index, int) and isinstance(is_on, bool):
            relays[index] = is_on

    sensors: dict[tuple[str, int], WlteSensorReading] = {}
    for item in _items(peripherals, "sensors"):
        index, kind, value = item.get("index"), item.get("type"), item.get("value")
        if (
            isinstance(index, int)
            and isinstance(kind, str)
            and isinstance(value, int | float)
            and not isinstance(value, bool)
        ):
            sensors[(kind, index)] = WlteSensorReading(
                value=value, unit=item.get("unit"), status=item.get("status")
            )

    return WlteDevice(
        device_id=str(raw.get("deviceId")),
        name=str(raw.get("name") or "").strip() or None,
        device_type=raw.get("deviceType"),
        online=raw.get("status") == "ONLINE",
        relays=relays,
        sensors=sensors,
        state_updated_at=parse_timestamp(raw.get("stateUpdatedAt")),
    )


class WlteClient:
    """Client for one WLTE API application."""

    def __init__(
        self, session: ClientSession, client_id: str, client_secret: str
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._client_id = client_id
        self._client_secret = client_secret
        self._token: str | None = None
        self._token_expires_at = 0.0
        self._token_lock = asyncio.Lock()

    async def _send(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str],
        json: dict[str, Any] | None = None,
        params: dict[str, int] | None = None,
        total_timeout: float = REQUEST_TIMEOUT,
    ) -> dict[str, Any]:
        """Send one HTTP request and return the decoded response envelope."""
        try:
            async with self._session.request(
                method,
                f"{API_BASE_URL}{path}",
                headers={"Accept": "application/json", **headers},
                json=json,
                params=params,
                timeout=ClientTimeout(total=total_timeout),
                allow_redirects=False,
            ) as response:
                status = response.status
                retry_after = response.headers.get("Retry-After")
                try:
                    body = await response.json(content_type=None)
                except ValueError:
                    body = None
        except TimeoutError as err:
            raise WlteConnectionError("Timeout while contacting the API") from err
        except ClientError as err:
            raise WlteConnectionError(
                f"Connection to the API failed: {type(err).__name__}"
            ) from err

        envelope: dict[str, Any] | None = body if isinstance(body, dict) else None
        succeeded = HTTPStatus.OK <= status < HTTPStatus.MULTIPLE_CHOICES
        if succeeded and envelope is not None:
            return envelope

        # Only the error code is kept: bodies and headers are never logged.
        code = "INVALID_RESPONSE"
        if envelope:
            code = str(envelope.get("code", "UNKNOWN"))
        if status == HTTPStatus.TOO_MANY_REQUESTS:
            try:
                delay = float(retry_after) if retry_after else None
            except ValueError:
                delay = None
            raise WlteRateLimitError(status, code, delay)
        if code == "AUTH_SCOPE_DENIED":
            raise WlteScopeError(status, code)
        if code == "APP_DISABLED":
            raise WlteAuthError("The API client is disabled")
        raise WlteApiError(status, code)

    async def _async_get_token(self) -> str:
        """Return a valid access token, requesting a new one when needed."""
        async with self._token_lock:
            if self._token and time.monotonic() < self._token_expires_at:
                return self._token

            try:
                body = await self._send(
                    "POST",
                    "/auth/token",
                    headers={},
                    json={
                        "clientId": self._client_id,
                        "clientSecret": self._client_secret,
                    },
                )
            except WlteRateLimitError:
                raise
            except WlteApiError as err:
                if err.status in (
                    HTTPStatus.BAD_REQUEST,
                    HTTPStatus.UNAUTHORIZED,
                    HTTPStatus.FORBIDDEN,
                ):
                    raise WlteAuthError("Invalid API client credentials") from err
                raise

            data = body.get("data")
            token = data.get("accessToken") if isinstance(data, dict) else None
            if not isinstance(data, dict) or not isinstance(token, str) or not token:
                raise WlteApiError(HTTPStatus.OK, "INVALID_RESPONSE")
            lifetime = data.get("expiresIn")
            if not isinstance(lifetime, int | float) or lifetime <= 0:
                lifetime = DEFAULT_TOKEN_LIFETIME
            self._token = token
            self._token_expires_at = time.monotonic() + max(
                lifetime - TOKEN_EXPIRY_MARGIN, lifetime / 2
            )
            return token

    async def _async_get(
        self, path: str, params: dict[str, int] | None = None
    ) -> dict[str, Any]:
        """Read data; a rejected token is renewed and the read repeated once."""
        token = await self._async_get_token()
        try:
            return await self._send(
                "GET",
                path,
                headers={"Authorization": f"Bearer {token}"},
                params=params,
            )
        except WlteApiError as err:
            if err.status != HTTPStatus.UNAUTHORIZED:
                raise
        _LOGGER.debug("Access token rejected, requesting a new one")
        self._invalidate(token)
        token = await self._async_get_token()
        return await self._send(
            "GET", path, headers={"Authorization": f"Bearer {token}"}, params=params
        )

    def _invalidate(self, token: str) -> None:
        """Forget a token unless it has already been replaced."""
        if self._token == token:
            self._token = None

    async def _async_iter_devices(self) -> AsyncIterator[dict[str, Any]]:
        """Yield the raw devices of every page of the device list."""
        for page in range(1, MAX_PAGES + 1):
            body = await self._async_get(
                "/devices", params={"page": page, "pageSize": PAGE_SIZE}
            )
            data = body.get("data")
            if not isinstance(data, dict) or not isinstance(data.get("devices"), list):
                raise WlteApiError(HTTPStatus.OK, "INVALID_RESPONSE")
            for raw in _items(data, "devices"):
                yield raw
            pagination = data.get("pagination")
            if not isinstance(pagination, dict) or not pagination.get("hasNext"):
                return

    async def async_get_devices(self) -> list[WlteDevice]:
        """Return all devices available to the API client."""
        return [
            parse_device(raw)
            async for raw in self._async_iter_devices()
            if isinstance(raw.get("deviceId"), str) and raw["deviceId"]
        ]

    async def async_get_device(self, device_id: str) -> WlteDevice:
        """Find a device in the device list."""
        async for raw in self._async_iter_devices():
            if raw.get("deviceId") == device_id:
                return parse_device(raw)
        raise WlteDeviceNotFoundError("Device not found in the device list")

    async def async_get_device_config(self, device_id: str) -> dict[str, Any]:
        """Read the configuration of a device."""
        body = await self._async_get(f"/devices/{quote(device_id, safe='')}/config")
        data = body.get("data")
        return data if isinstance(data, dict) else {}

    async def async_set_relay(
        self, device_id: str, index: int, turn_on: bool
    ) -> datetime | None:
        """Switch one relay and wait for the confirmation.

        The command is posted exactly once. Return the server time at which
        the confirmed command was created.
        """
        token = await self._async_get_token()
        try:
            body = await self._send(
                "POST",
                f"/devices/{quote(device_id, safe='')}/relays/commands",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Idempotency-Key": str(uuid.uuid4()),
                },
                json={
                    "relays": [{"index": index, "action": "ON" if turn_on else "OFF"}]
                },
                total_timeout=COMMAND_TIMEOUT,
            )
        except WlteConnectionError as err:
            raise WlteCommandUnknownError("No answer to the command") from err
        except WlteApiError as err:
            if err.status == HTTPStatus.UNAUTHORIZED:
                self._invalidate(token)
            # A server error or a garbled success does not tell whether the
            # command reached the controller.
            if err.status >= HTTPStatus.INTERNAL_SERVER_ERROR or (
                err.status < HTTPStatus.MULTIPLE_CHOICES
            ):
                raise WlteCommandUnknownError(str(err)) from err
            raise

        data = body.get("data")
        command = data.get("command") if isinstance(data, dict) else None
        if not isinstance(command, dict):
            raise WlteCommandUnknownError("The response has no command")

        if command.get("status") == "SENT":
            command = await self._async_wait_for_command(command.get("id"))

        status = command.get("status")
        if status == "SUCCESS":
            return parse_timestamp(command.get("createdAt"))
        if status == "FAILED":
            raise WlteCommandFailedError("The command failed")
        raise WlteCommandUnknownError(f"Command status: {status}")

    async def _async_wait_for_command(self, command_id: Any) -> dict[str, Any]:
        """Poll the result of an accepted command (never sends it again)."""
        if not isinstance(command_id, str) or not command_id:
            raise WlteCommandUnknownError("The command has no identifier")
        for _ in range(COMMAND_POLL_ATTEMPTS):
            await asyncio.sleep(COMMAND_POLL_INTERVAL)
            try:
                body = await self._async_get(f"/commands/{quote(command_id, safe='')}")
            except WlteError as err:
                raise WlteCommandUnknownError("Could not read the result") from err
            command = body.get("data")
            if not isinstance(command, dict):
                break
            if command.get("status") != "SENT":
                return command
        raise WlteCommandUnknownError("The command was not confirmed in time")
