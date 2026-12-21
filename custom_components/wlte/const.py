"""Constants for the WLTE integration."""

from datetime import timedelta
from typing import Final

DOMAIN: Final = "wlte"

CONF_CLIENT_ID: Final = "client_id"
CONF_CLIENT_SECRET: Final = "client_secret"
CONF_DEVICE_ID: Final = "device_id"

DEFAULT_NAME: Final = "Дача"
MANUFACTURER: Final = "SVNWI"

API_BASE_URL: Final = "https://openapi.svnwi.com/wlte/v1"

# The device list is state cached by the platform, so reading it does not
# wake the controller (unlike GET /devices/{deviceId}).
UPDATE_INTERVAL: Final = timedelta(seconds=30)

RELAY_COUNT: Final = 4
SENSOR_INDEXES: Final = (1, 2)
