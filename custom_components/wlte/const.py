"""Constants for the WLTE integration."""

from typing import Final

DOMAIN: Final = "wlte"

CONF_CLIENT_ID: Final = "client_id"
CONF_CLIENT_SECRET: Final = "client_secret"
CONF_DEVICE_ID: Final = "device_id"

MANUFACTURER: Final = "SVNWI"

API_BASE_URL: Final = "https://openapi.svnwi.com/wlte/v1"

# The device list is state cached by the platform, so reading it does not
# wake the controller (unlike GET /devices/{deviceId}).
CONF_UPDATE_INTERVAL: Final = "update_interval"
# Seconds.
DEFAULT_UPDATE_INTERVAL: Final = 30
MIN_UPDATE_INTERVAL: Final = 30
MAX_UPDATE_INTERVAL: Final = 600

RELAY_COUNT: Final = 4
SENSOR_INDEXES: Final = (1, 2)
