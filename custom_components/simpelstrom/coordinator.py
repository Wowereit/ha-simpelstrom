"""DataUpdateCoordinator and API client helpers for SimpelStrøm."""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Final, TypeAlias

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    API_URL,
    CONF_API_KEY,
    DEFAULT_SCAN_INTERVAL,
    HEADER_RENEWED_TOKEN,
    MAX_API_KEY_LENGTH,
    MAX_RESPONSE_BYTES,
    MAX_RETRY_AFTER_SECONDS,
    NAME,
    REQUEST_TIMEOUT_SECONDS,
)

_LOGGER = logging.getLogger(__name__)

HourlyEntry: TypeAlias = tuple[datetime, float, dict[str, Any]]
_HourlyCacheKey: TypeAlias = tuple[int, tuple[str | None, timedelta | None], datetime]

_MAX_SANITIZE_DEPTH: Final = 16
_READ_CHUNK_BYTES: Final = 65536
_TIMESTAMP_KEYS: Final[tuple[str, ...]] = (
    "start",
    "tid",
    "tidspunkt",
    "fra",
    "timestamp",
    "time",
    "datetime",
)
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

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        """Initialize connection error with an optional clamped Retry-After delay."""
        super().__init__(message)
        self.retry_after = retry_after


def parse_finite_float(value: Any) -> float | None:
    """Safely coerce a numeric value to a finite float."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def current_local_hour_start() -> datetime:
    """Return the start of the current hour in Home Assistant's local timezone."""
    now_local = dt_util.as_local(dt_util.now())
    return now_local.replace(minute=0, second=0, microsecond=0)


def extract_hour_datetime(item: Mapping[str, Any]) -> datetime | None:
    """Parse an hour timestamp into a timezone-aware local datetime."""
    parsed: datetime | None = None

    for key in _TIMESTAMP_KEYS:
        raw = item.get(key)
        if isinstance(raw, str) and raw.strip():
            candidate = dt_util.parse_datetime(raw.strip())
            if candidate is not None:
                parsed = candidate
                break

    if parsed is None and (dato := item.get("dato")) is not None:
        dato_str = str(dato).strip()
        raw_hour = item.get("time")
        if raw_hour is None:
            raw_hour = item.get("hour")
        if dato_str and raw_hour is not None:
            hour_str = _parse_hour_component(raw_hour)
            if hour_str:
                parsed = dt_util.parse_datetime(f"{dato_str}T{hour_str}")

    if parsed is None:
        return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.get_default_time_zone())
    return dt_util.as_local(parsed)


def _parse_hour_component(raw_hour: Any) -> str:
    """Validate and format a fallback hour field as HH:00:00 or raw HH:MM[:SS]."""
    if isinstance(raw_hour, bool):
        return ""
    if isinstance(raw_hour, int):
        return f"{raw_hour:02d}:00:00" if 0 <= raw_hour <= 23 else ""
    if isinstance(raw_hour, float):
        if math.isfinite(raw_hour) and raw_hour.is_integer():
            hour = int(raw_hour)
            return f"{hour:02d}:00:00" if 0 <= hour <= 23 else ""
        return ""
    text = str(raw_hour).strip()
    if text.isascii() and text.isdigit():
        hour = int(text)
        return f"{hour:02d}:00:00" if 0 <= hour <= 23 else ""
    if ":" in text:
        return text
    return ""


def _is_sensitive_key(key: Any) -> bool:
    """Return True if a normalized key name contains a sensitive fragment."""
    normalized = (
        str(key).lower().replace("_", "").replace("-", "").replace(" ", "")
    )
    return any(fragment in normalized for fragment in _SENSITIVE_KEY_FRAGMENTS)


def sanitize_value(value: Any, *, _depth: int = 0) -> Any:
    """Recursively strip sensitive keys and non-finite floats."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, Mapping):
        if _depth >= _MAX_SANITIZE_DEPTH:
            return {}
        return sanitize_mapping(value, _depth=_depth)
    if isinstance(value, list):
        if _depth >= _MAX_SANITIZE_DEPTH:
            return []
        return [sanitize_value(item, _depth=_depth + 1) for item in value]
    if isinstance(value, tuple):
        if _depth >= _MAX_SANITIZE_DEPTH:
            return ()
        return tuple(sanitize_value(item, _depth=_depth + 1) for item in value)
    return value


def sanitize_mapping(
    mapping: Mapping[str, Any],
    *,
    _depth: int = 0,
) -> dict[str, Any]:
    """Return a sanitized deep copy excluding sensitive keys at all levels."""
    if _depth >= _MAX_SANITIZE_DEPTH:
        return {}
    return {
        str(key): sanitize_value(value, _depth=_depth + 1)
        for key, value in mapping.items()
        if not _is_sensitive_key(key)
    }


def _normalize_ingested_payload(data: Mapping[str, Any]) -> dict[str, Any]:
    """Sanitize and filter ingested API payload fields."""
    sanitized = sanitize_mapping(data)

    if "nu" in sanitized and not isinstance(sanitized["nu"], Mapping):
        sanitized.pop("nu")

    if "timer" in sanitized:
        raw_timer = sanitized["timer"]
        if isinstance(raw_timer, list):
            sanitized["timer"] = [
                item
                for item in raw_timer
                if isinstance(item, Mapping)
                and parse_finite_float(item.get("totalInklMoms")) is not None
                and extract_hour_datetime(item) is not None
            ]
        else:
            sanitized.pop("timer")

    return sanitized


def _parse_hourly_entries(data: Mapping[str, Any]) -> list[HourlyEntry]:
    """Return valid (local_dt, price, sanitized_item) tuples from 'timer'."""
    timer = data.get("timer")
    if not isinstance(timer, list):
        return []

    entries: list[HourlyEntry] = []
    for item in timer:
        if not isinstance(item, Mapping):
            continue
        price = parse_finite_float(item.get("totalInklMoms"))
        hour_dt = extract_hour_datetime(item)
        if price is not None and hour_dt is not None:
            entries.append((hour_dt, price, sanitize_mapping(item)))
    return entries


def normalize_api_key(raw_key: str) -> str:
    """Strip ASCII spaces and any accidental leading 'Bearer ' prefix."""
    key = raw_key.strip(" ")
    if key.lower().startswith("bearer "):
        key = key[7:].strip(" ")
    return key


def is_valid_api_key(api_key: str) -> bool:
    """Return True if key is printable non-whitespace ASCII within length bounds."""
    return (
        bool(api_key)
        and len(api_key) <= MAX_API_KEY_LENGTH
        and all(0x21 <= ord(ch) <= 0x7E for ch in api_key)
    )


def _parse_retry_after(raw_value: str | None) -> float | None:
    """Parse a positive numeric Retry-After header and clamp it to a safe max."""
    if raw_value is None:
        return None
    stripped = raw_value.strip()
    if not (stripped.isascii() and stripped.isdigit()):
        return None
    seconds = int(stripped)
    if seconds <= 0:
        return None
    return float(min(seconds, MAX_RETRY_AFTER_SECONDS))


async def _read_bounded_body(
    response: aiohttp.ClientResponse,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> bytes:
    """Read an HTTP response body enforcing a strict maximum byte size."""
    content_length = response.headers.get("Content-Length")
    if content_length is not None:
        length_text = content_length.strip()
        if (
            length_text.isascii()
            and length_text.isdigit()
            and int(length_text) > max_bytes
        ):
            raise SimpelstromConnectionError(
                "SimpelStrøm API response exceeded maximum allowed size"
            )

    chunks = bytearray()
    async for chunk in response.content.iter_chunked(_READ_CHUNK_BYTES):
        chunks.extend(chunk)
        if len(chunks) > max_bytes:
            raise SimpelstromConnectionError(
                "SimpelStrøm API response exceeded maximum allowed size"
            )
    return bytes(chunks)


async def async_fetch_prices(
    session: aiohttp.ClientSession,
    api_key: str,
) -> tuple[dict[str, Any], str | None]:
    """Fetch electricity prices from SimpelStrøm and return (payload, renewed_token).

    Never logs tokens, request headers, or raw API payloads.
    """
    normalized_key = normalize_api_key(api_key)
    if not is_valid_api_key(normalized_key):
        raise SimpelstromAuthError("Invalid SimpelStrøm API key format")

    headers = {
        "Authorization": f"Bearer {normalized_key}",
        "Accept": "application/json",
    }
    timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)

    try:
        async with session.get(
            API_URL,
            headers=headers,
            timeout=timeout,
            allow_redirects=False,
        ) as response:
            if response.status in (401, 403):
                raise SimpelstromAuthError(
                    "Authentication failed with SimpelStrøm API"
                )
            if response.status == 429:
                raise SimpelstromConnectionError(
                    "SimpelStrøm API rate limit exceeded",
                    retry_after=_parse_retry_after(
                        response.headers.get("Retry-After")
                    ),
                )
            if response.status != 200:
                raise SimpelstromConnectionError(
                    f"SimpelStrøm API returned HTTP {response.status}"
                )

            renewed_raw = response.headers.get(HEADER_RENEWED_TOKEN)
            renewed_token: str | None = None
            if renewed_raw is not None:
                candidate = normalize_api_key(renewed_raw)
                if is_valid_api_key(candidate):
                    renewed_token = candidate
                else:
                    _LOGGER.warning(
                        "Ignoring invalid %s response header",
                        HEADER_RENEWED_TOKEN,
                    )

            raw_body = await _read_bounded_body(response)
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as err:
                raise SimpelstromConnectionError(
                    "Invalid JSON response from SimpelStrøm API"
                ) from err
    except (TimeoutError, aiohttp.ClientError) as err:
        raise SimpelstromConnectionError(
            "Error communicating with SimpelStrøm API"
        ) from err

    if not isinstance(payload, dict) or (
        "nu" not in payload and "timer" not in payload
    ):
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
        self.data_version: int = 0
        self._active_hour_start: datetime | None = None
        self._hourly_cache_key: _HourlyCacheKey | None = None
        self._hourly_cache_data: dict[str, Any] | None = None
        self._hourly_cache_entries: tuple[HourlyEntry, ...] = ()

    def get_current_hour_start(self) -> datetime:
        """Return the pinned hour start during refresh or the live local hour."""
        if self._active_hour_start is not None:
            return self._active_hour_start
        return current_local_hour_start()

    @contextmanager
    def pin_hour_start(self) -> Iterator[datetime]:
        """Pin the local hour boundary across a multi-property state read."""
        if self._active_hour_start is not None:
            yield self._active_hour_start
            return
        hour_start = current_local_hour_start()
        self._active_hour_start = hour_start
        try:
            yield hour_start
        finally:
            self._active_hour_start = None

    @callback
    def async_update_listeners(self) -> None:
        """Notify all listeners using a single consistent hour boundary."""
        with self.pin_hour_start():
            super().async_update_listeners()

    def async_set_updated_data(self, data: dict[str, Any]) -> None:
        """Manually update coordinator data and invalidate the hourly cache."""
        self.data_version += 1
        super().async_set_updated_data(data)

    def get_hourly_entries(
        self,
        hour_start: datetime | None = None,
    ) -> tuple[datetime, tuple[HourlyEntry, ...]]:
        """Return cached (hour_start, parsed hourly entries) keyed by data and zone."""
        resolved_hour = (
            hour_start if hour_start is not None else self.get_current_hour_start()
        )
        data = self.data
        if data is None:
            return resolved_hour, ()

        tz_key = getattr(resolved_hour.tzinfo, "key", None) or resolved_hour.tzname()
        cache_key: _HourlyCacheKey = (
            self.data_version,
            (tz_key, resolved_hour.utcoffset()),
            resolved_hour,
        )
        if (
            self._hourly_cache_key == cache_key
            and self._hourly_cache_data is data
        ):
            return resolved_hour, self._hourly_cache_entries

        entries = tuple(_parse_hourly_entries(data))
        self._hourly_cache_key = cache_key
        self._hourly_cache_data = data
        self._hourly_cache_entries = entries
        return resolved_hour, entries

    def get_current_hour_entry(self) -> HourlyEntry | None:
        """Return the hourly entry matching the current local hour, if present."""
        hour_start, candidates = self.get_hourly_entries()
        if not candidates:
            return None

        # Compare UTC instants so PEP 495 DST fall-back repeated hours stay distinct.
        current_hour_ts = hour_start.timestamp()
        for entry in candidates:
            entry_hour_ts = (
                entry[0].replace(minute=0, second=0, microsecond=0).timestamp()
            )
            if entry_hour_ts == current_hour_ts:
                return entry
        return None

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch latest prices, rotate renewed tokens silently, and sanitize data."""
        raw_api_key = self.config_entry.data.get(CONF_API_KEY)
        if not isinstance(raw_api_key, str):
            raise ConfigEntryAuthFailed("SimpelStrøm API key is missing")

        api_key = normalize_api_key(raw_api_key)
        if not is_valid_api_key(api_key):
            raise ConfigEntryAuthFailed("SimpelStrøm API key is invalid")

        session = async_get_clientsession(self.hass)
        try:
            data, renewed_token = await async_fetch_prices(session, api_key)
        except SimpelstromAuthError as err:
            raise ConfigEntryAuthFailed(
                "SimpelStrøm API authentication failed"
            ) from err
        except SimpelstromConnectionError as err:
            if err.retry_after is not None:
                raise UpdateFailed(str(err), retry_after=err.retry_after) from err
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

        self.data_version += 1
        return _normalize_ingested_payload(data)
