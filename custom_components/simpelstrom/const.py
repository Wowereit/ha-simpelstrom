"""Constants for the SimpelStrøm integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "simpelstrom"
NAME: Final = "SimpelStrøm"

API_URL: Final = "https://api.simpelstrom.dk/api/v1/pris"
CONF_API_KEY: Final = "api_key"
HEADER_RENEWED_TOKEN: Final = "X-Fornyet-Token"  # noqa: S105

# Rate limit is 120 requests per 900 seconds; poll conservatively every 15 minutes.
DEFAULT_SCAN_INTERVAL: Final = timedelta(minutes=15)
REQUEST_TIMEOUT_SECONDS: Final = 15

MAX_API_KEY_LENGTH: Final = 4096
MAX_RESPONSE_BYTES: Final = 512 * 1024
MAX_RETRY_AFTER_SECONDS: Final = 3600

CURRENCY_UNIT: Final = "kr/kWh"

CONF_LOW_PRICE_THRESHOLD: Final = "low_price_threshold"
CONF_HIGH_PRICE_THRESHOLD: Final = "high_price_threshold"
DEFAULT_LOW_PRICE_THRESHOLD: Final = 2.0
DEFAULT_HIGH_PRICE_THRESHOLD: Final = 3.0

PRICE_LEVEL_LOW: Final = "low"
PRICE_LEVEL_MID: Final = "mid"
PRICE_LEVEL_HIGH: Final = "high"
PRICE_LEVEL_OPTIONS: Final[list[str]] = [
    PRICE_LEVEL_LOW,
    PRICE_LEVEL_MID,
    PRICE_LEVEL_HIGH,
]
