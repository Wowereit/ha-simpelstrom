"""Sensor platform for the SimpelStrøm integration."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import SimpelstromConfigEntry
from .const import CURRENCY_UNIT, DOMAIN, NAME
from .coordinator import SimpelstromDataUpdateCoordinator

_SENSITIVE_KEYS: Final[frozenset[str]] = frozenset(
    {"maalepunkt", "token", "api_key", "apikey", "authorization"}
)
_TIMESTAMP_KEYS: Final[tuple[str, ...]] = (
    "tidspunkt",
    "fra",
    "start",
    "timestamp",
    "time",
    "datetime",
)


def _to_float(value: Any) -> float | None:
    """Safely coerce a numeric value to a finite float."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _sanitize_mapping(mapping: Mapping[str, Any]) -> dict[str, Any]:
    """Return a shallow copy excluding sensitive fields such as meter IDs."""
    return {
        str(key): value
        for key, value in mapping.items()
        if str(key).lower() not in _SENSITIVE_KEYS
    }


def _get_nu_value(data: dict[str, Any], field: str) -> float | None:
    """Extract a numeric value from the 'nu' section of the API payload."""
    nu = data.get("nu")
    if not isinstance(nu, Mapping):
        return None
    return _to_float(nu.get(field))


def _extract_hour_datetime(item: Mapping[str, Any]) -> datetime | None:
    """Parse an hour timestamp from common keys into a timezone-aware datetime."""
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
        raw_hour = item.get("time") if item.get("time") is not None else item.get("hour")
        if dato_str and raw_hour is not None:
            if isinstance(raw_hour, bool):
                hour_str = ""
            elif isinstance(raw_hour, (int, float)):
                hour_str = f"{int(raw_hour):02d}:00:00"
            else:
                text = str(raw_hour).strip()
                if text.isdigit():
                    hour_str = f"{int(text):02d}:00:00"
                elif ":" in text:
                    hour_str = text
                else:
                    hour_str = ""
            if hour_str:
                parsed = dt_util.parse_datetime(f"{dato_str}T{hour_str}")

    if parsed is None:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
    return parsed


def _find_cheapest_upcoming_hour(
    data: dict[str, Any],
) -> tuple[datetime | None, float | None, dict[str, Any] | None]:
    """Return (timestamp, price, sanitized_item) for the cheapest upcoming hour."""
    timer = data.get("timer")
    if not isinstance(timer, list):
        return None, None, None

    candidates: list[tuple[datetime, float, dict[str, Any]]] = []
    for item in timer:
        if not isinstance(item, Mapping):
            continue
        price = _to_float(item.get("totalInklMoms"))
        hour_dt = _extract_hour_datetime(item)
        if price is not None and hour_dt is not None:
            candidates.append((hour_dt, price, _sanitize_mapping(item)))

    if not candidates:
        return None, None, None

    now = dt_util.now()
    upcoming = [entry for entry in candidates if entry[0] + timedelta(hours=1) > now]
    pool = upcoming if upcoming else candidates
    hour_dt, price, sanitized = min(pool, key=lambda entry: (entry[1], entry[0]))
    return hour_dt, price, sanitized


def _current_price_attrs(data: dict[str, Any]) -> dict[str, Any] | None:
    """Expose sanitized price breakdown attributes from 'nu'."""
    nu = data.get("nu")
    if not isinstance(nu, Mapping):
        return None
    return _sanitize_mapping(nu)


def _cheapest_hour_attrs(data: dict[str, Any]) -> dict[str, Any] | None:
    """Expose price and breakdown attributes for the cheapest upcoming hour."""
    hour_dt, price, item = _find_cheapest_upcoming_hour(data)
    if price is None:
        return None

    attrs: dict[str, Any] = {
        "pris": price,
        "enhed": CURRENCY_UNIT,
    }
    if hour_dt is not None:
        attrs["tidspunkt"] = hour_dt.isoformat()
    if item is not None:
        for field in ("spot", "nettarif", "elafgift"):
            component = _to_float(item.get(field))
            if component is not None:
                attrs[field] = component
    return attrs


def _timer_count(data: dict[str, Any]) -> int | None:
    """Return count of hourly price entries."""
    timer = data.get("timer")
    if not isinstance(timer, list):
        return None
    return len(timer)


def _timer_attrs(data: dict[str, Any]) -> dict[str, Any] | None:
    """Expose the full sanitized 'timer' list as an extra state attribute."""
    timer = data.get("timer")
    if not isinstance(timer, list):
        return None
    return {
        "timer": [
            _sanitize_mapping(item) for item in timer if isinstance(item, Mapping)
        ]
    }


@dataclass(frozen=True, kw_only=True)
class SimpelstromSensorEntityDescription(SensorEntityDescription):
    """Describe a SimpelStrøm sensor entity."""

    value_fn: Callable[[dict[str, Any]], StateType | datetime]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any] | None] = lambda _: None


SENSOR_DESCRIPTIONS: Final[tuple[SimpelstromSensorEntityDescription, ...]] = (
    SimpelstromSensorEntityDescription(
        key="elpris_nu",
        translation_key="elpris_nu",
        # Omit device_class=MONETARY so state_class=MEASUREMENT with kr/kWh
        # stays valid for the Home Assistant Energy Dashboard.
        native_unit_of_measurement=CURRENCY_UNIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:flash",
        value_fn=lambda data: _get_nu_value(data, "totalInklMoms"),
        attrs_fn=_current_price_attrs,
    ),
    SimpelstromSensorEntityDescription(
        key="spotpris_nu",
        translation_key="spotpris_nu",
        native_unit_of_measurement=CURRENCY_UNIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:chart-line",
        value_fn=lambda data: _get_nu_value(data, "spot"),
    ),
    SimpelstromSensorEntityDescription(
        key="nettarif_nu",
        translation_key="nettarif_nu",
        native_unit_of_measurement=CURRENCY_UNIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:transmission-tower",
        value_fn=lambda data: _get_nu_value(data, "nettarif"),
    ),
    SimpelstromSensorEntityDescription(
        key="elafgift_nu",
        translation_key="elafgift_nu",
        native_unit_of_measurement=CURRENCY_UNIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:bank",
        value_fn=lambda data: _get_nu_value(data, "elafgift"),
    ),
    SimpelstromSensorEntityDescription(
        key="billigste_tidspunkt",
        translation_key="billigste_tidspunkt",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:clock-check-outline",
        value_fn=lambda data: _find_cheapest_upcoming_hour(data)[0],
        attrs_fn=_cheapest_hour_attrs,
    ),
    SimpelstromSensorEntityDescription(
        key="elpris_timer",
        translation_key="elpris_timer",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:table-clock",
        value_fn=_timer_count,
        attrs_fn=_timer_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SimpelstromConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up SimpelStrøm sensors from a config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        SimpelstromSensor(coordinator, entry, description)
        for description in SENSOR_DESCRIPTIONS
    )


class SimpelstromSensor(
    CoordinatorEntity[SimpelstromDataUpdateCoordinator],
    SensorEntity,
):
    """Representation of a SimpelStrøm sensor."""

    _attr_has_entity_name = True
    entity_description: SimpelstromSensorEntityDescription

    def __init__(
        self,
        coordinator: SimpelstromDataUpdateCoordinator,
        entry: SimpelstromConfigEntry,
        description: SimpelstromSensorEntityDescription,
    ) -> None:
        """Initialize the SimpelStrøm sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=NAME,
            manufacturer=NAME,
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://www.simpelstrom.dk",
        )

    @property
    def suggested_object_id(self) -> str:
        """Return a stable ASCII object ID regardless of Home Assistant UI language."""
        return self.entity_description.key

    @property
    def native_value(self) -> StateType | datetime:
        """Return the current sensor value."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return additional non-sensitive state attributes."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
