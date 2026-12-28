"""Constants for the SimpelStrøm integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "simpelstrom"
NAME: Final = "SimpelStrøm"

API_URL: Final = "https://api.simpelstrom.dk/api/v1/pris"
CONF_API_KEY: Final = "api_key"
HEADER_RENEWED_TOKEN: Final = "X-Fornyet-Token"

# Rate limit is 120 requests per 900 seconds; poll conservatively every 15 minutes.
DEFAULT_SCAN_INTERVAL: Final = timedelta(minutes=15)
REQUEST_TIMEOUT_SECONDS: Final = 15

CURRENCY_UNIT: Final = "kr/kWh"
