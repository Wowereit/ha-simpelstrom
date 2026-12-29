"""DataUpdateCoordinator and API client helpers for SimpelStrøm."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Final

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    API_URL,
    CONF_API_KEY,
    DEFAULT_SCAN_INTERVAL,
    HEADER_RENEWED_TOKEN,
    NAME,
    REQUEST_TIMEOUT_SECONDS,
)

_LOGGER = logging.getLogger(__name__)

_SENSITIVE_KEY_FRAGMENTS: Final[tuple[str, ...]] = (
    "maalepunkt",
    "målepunkt",
    "meteringpoint",
    "meterid",
    "token",
    "apikey",
    "authorization",
    "bearer",
    "secret",
    "password",
)


class SimpelstromAuthError(Exception):
    """Raised when the SimpelStrøm API rejects authentication."""


class SimpelstromConnectionError(Exception):
    """Raised when communicating with the SimpelStrøm API fails."""


def _is_sensitive_key(key: Any) -> bool:
    """Return True if a normalized key name contains a sensitive fragment."""
    normalized = (
        str(key).lower().replace("_", "").replace("-", "").replace(" ", "")
    )
    return any(fragment in normalized for fragment in _SENSITIVE_KEY_FRAGMENTS)


def sanitize_value(value: Any) -> Any:
    """Recursively strip sensitive keys from nested mappings and sequences."""
    if isinstance(value, Mapping):
        return sanitize_mapping(value)
    if isinstance(value, list):
        return [sanitize_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(sanitize_value(item) for item in value)
    return value


def sanitize_mapping(mapping: Mapping[str, Any]) -> dict[str, Any]:
    """Return a sanitized deep copy excluding sensitive keys at all levels."""
    return {
        str(key): sanitize_value(value)
        for key, value in mapping.items()
        if not _is_sensitive_key(key)
    }


def normalize_api_key(raw_key: str) -> str:
    """Strip surrounding whitespace and any accidental leading 'Bearer ' prefix."""
    key = raw_key.strip()
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    return key


async def async_fetch_prices(
    session: aiohttp.ClientSession,
    api_key: str,
) -> tuple[dict[str, Any], str | None]:
    """Fetch electricity prices from SimpelStrøm and return (payload, renewed_token).

    Never logs tokens, request headers, or raw API payloads.
    """
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
    }
    timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)

    try:
        async with session.get(API_URL, headers=headers, timeout=timeout) as response:
            if response.status in (401, 403):
                raise SimpelstromAuthError(
                    "Authentication failed with SimpelStrøm API"
                )
            if response.status == 429:
                raise SimpelstromConnectionError(
                    "SimpelStrøm API rate limit exceeded"
                )
            if response.status >= 400:
                raise SimpelstromConnectionError(
                    f"SimpelStrøm API returned HTTP {response.status}"
                )

            renewed_raw = response.headers.get(HEADER_RENEWED_TOKEN)
            renewed_token: str | None = None
            if renewed_raw:
                normalized = normalize_api_key(renewed_raw)
                renewed_token = normalized or None

            try:
                payload = await response.json(content_type=None)
            except (ValueError, aiohttp.ContentTypeError) as err:
                raise SimpelstromConnectionError(
                    "Invalid JSON response from SimpelStrøm API"
                ) from err
    except (TimeoutError, aiohttp.ClientError) as err:
        raise SimpelstromConnectionError(
            "Error communicating with SimpelStrøm API"
        ) from err

    if not isinstance(payload, dict) or ("nu" not in payload and "timer" not in payload):
        raise SimpelstromConnectionError(
            "Unexpected response structure from SimpelStrøm API"
        )

    return payload, renewed_token


class SimpelstromDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator managing polling and silent token rotation for SimpelStrøm."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        """Initialize the SimpelStrøm coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=NAME,
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        self.last_options: dict[str, Any] = dict(config_entry.options)

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch latest prices, persist any renewed token silently, and sanitize data."""
        api_key = normalize_api_key(str(self.config_entry.data[CONF_API_KEY]))
        if not api_key:
            raise ConfigEntryAuthFailed("SimpelStrøm API key is empty")

        session = async_get_clientsession(self.hass)
        try:
            data, renewed_token = await async_fetch_prices(session, api_key)
        except SimpelstromAuthError as err:
            raise ConfigEntryAuthFailed(
                "SimpelStrøm API authentication failed"
            ) from err
        except SimpelstromConnectionError as err:
            raise UpdateFailed(str(err)) from err

        if renewed_token and renewed_token != api_key:
            _LOGGER.debug(
                "Received renewed SimpelStrøm API token via %s; updating config entry",
                HEADER_RENEWED_TOKEN,
            )
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**self.config_entry.data, CONF_API_KEY: renewed_token},
            )

        return sanitize_mapping(data)
