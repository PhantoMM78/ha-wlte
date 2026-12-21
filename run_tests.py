"""Run pytest with Home Assistant imported first.

The test plugin is built for an older core than the targeted 2026.12:
- core aliases httpx to httpx2 on import, which has to happen before any pytest
  plugin imports httpx;
- the plugin imports a logger helper that core no longer has.
"""

import sys

import homeassistant  # noqa: F401
from homeassistant.components import logger
import pytest

if not hasattr(logger, "_clear_logger_overwrites"):
    logger._clear_logger_overwrites = lambda *args: None  # type: ignore[attr-defined]

sys.exit(pytest.main(sys.argv[1:]))
