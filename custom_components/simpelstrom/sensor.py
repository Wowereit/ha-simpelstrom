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
from .const import (
    CONF_HIGH_PRICE_THRESHOLD,
    CONF_LOW_PRICE_THRESHOLD,
    CURRENCY_UNIT,
    DEFAULT_HIGH_PRICE_THRESHOLD,
    DEFAULT_LOW_PRICE_THRESHOLD,
    DOMAIN,
    NAME,
    PRICE_LEVEL_HIGH,
    PRICE_LEVEL_LOW,
    PRICE_LEVEL_MID,
    PRICE_LEVEL_OPTIONS,
)
from .coordinator import SimpelstromDataUpdateCoordinator, sanitize_mapping

_TIMESTAMP_KEYS: Final[tuple[str, ...]] = (
    "start",
    "tid",
    "tidspunkt",
    "fra",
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


def _get_nu_value(data: dict[str, Any], field: str) -> float | None:
    """Extract a numeric value from the 'nu' section of the API payload."""
    nu = data.get("nu")
    if not isinstance(nu, Mapping):
        return None
    return _to_float(nu.get(field))


def _extract_hour_datetime(item: Mapping[str, Any]) -> datetime | None:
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
        parsed = parsed.replace(tzinfo=dt_util.get_default_time_zone())
    return dt_util.as_local(parsed)


def _iter_hourly_entries(
    data: dict[str, Any],
) -> list[tuple[datetime, float, dict[str, Any]]]:
    """Return valid (local_dt, price, sanitized_item) tuples from 'timer'."""
    timer = data.get("timer")
    if not isinstance(timer, list):
        return []

    entries: list[tuple[datetime, float, dict[str, Any]]] = []
    for item in timer:
        if not isinstance(item, Mapping):
            continue
        price = _to_float(item.get("totalInklMoms"))
        hour_dt = _extract_hour_datetime(item)
        if price is not None and hour_dt is not None:
            entries.append((hour_dt, price, sanitize_mapping(item)))
    return entries


def _current_local_hour_start() -> datetime:
    """Return the start of the current hour in Home Assistant's local timezone."""
    now_local = dt_util.as_local(dt_util.now())
    return now_local.replace(minute=0, second=0, microsecond=0)


def _find_cheapest_upcoming_hour(
    data: dict[str, Any],
) -> tuple[datetime | None, float | None, dict[str, Any] | None]:
    """Return (timestamp, price, sanitized_item) for the cheapest upcoming hour."""
    candidates = _iter_hourly_entries(data)
    if not candidates:
        return None, None, None

    current_hour_start = _current_local_hour_start()
    upcoming = [entry for entry in candidates if entry[0] >= current_hour_start]
    pool = upcoming if upcoming else candidates
    return min(pool, key=lambda entry: (entry[1], entry[0].timestamp()))


def _find_day_extreme(
    data: dict[str, Any],
    *,
    day_offset: int,
    highest: bool,
) -> tuple[datetime | None, float | None, dict[str, Any] | None]:
    """Return min or max hourly price entry for today (remaining) or tomorrow."""
    candidates = _iter_hourly_entries(data)
    if not candidates:
        return None, None, None

    current_hour_start = _current_local_hour_start()
    target_date = current_hour_start.date() + timedelta(days=day_offset)

    if day_offset == 0:
        pool = [
            entry
            for entry in candidates
            if entry[0].date() == target_date and entry[0] >= current_hour_start
        ]
    else:
        pool = [entry for entry in candidates if entry[0].date() == target_date]

    if not pool:
        return None, None, None

    if highest:
        return max(pool, key=lambda entry: (entry[1], -entry[0].timestamp()))
    return min(pool, key=lambda entry: (entry[1], entry[0].timestamp()))


def _extract_component_attrs(item: Mapping[str, Any] | None) -> dict[str, float]:
    """Extract numeric spot, nettarif, and elafgift components if present."""
    if item is None:
        return {}
    attrs: dict[str, float] = {}
    for field in ("spot", "nettarif", "elafgift"):
        component = _to_float(item.get(field))
        if component is not None:
            attrs[field] = component
    return attrs


def _current_price_attrs(
    data: dict[str, Any],
    _options: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Expose sanitized price breakdown attributes from 'nu'."""
    nu = data.get("nu")
    if not isinstance(nu, Mapping):
        return None
    return sanitize_mapping(nu)


def _cheapest_hour_attrs(
    data: dict[str, Any],
    _options: Mapping[str, Any],
) -> dict[str, Any] | None:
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
        attrs["tid"] = hour_dt.strftime("%H:%M")
    attrs.update(_extract_component_attrs(item))
    return attrs


def _day_extreme_attrs(
    data: dict[str, Any],
    *,
    day_offset: int,
    highest: bool,
) -> dict[str, Any] | None:
    """Expose timestamp and component attributes for a daily min/max sensor."""
    hour_dt, _price, item = _find_day_extreme(
        data,
        day_offset=day_offset,
        highest=highest,
    )
    if hour_dt is None:
        return None

    attrs: dict[str, Any] = {
        "tidspunkt": hour_dt.isoformat(),
        "tid": hour_dt.strftime("%H:%M"),
    }
    attrs.update(_extract_component_attrs(item))
    return attrs


def _get_thresholds(options: Mapping[str, Any]) -> tuple[float, float]:
    """Return configured (low, high) thresholds with defaults."""
    low = _to_float(options.get(CONF_LOW_PRICE_THRESHOLD))
    high = _to_float(options.get(CONF_HIGH_PRICE_THRESHOLD))
    return (
        low if low is not None else DEFAULT_LOW_PRICE_THRESHOLD,
        high if high is not None else DEFAULT_HIGH_PRICE_THRESHOLD,
    )


def _price_level_value(
    data: dict[str, Any],
    options: Mapping[str, Any],
) -> str | None:
    """Classify the current total price as low, mid, or high."""
    price = _get_nu_value(data, "totalInklMoms")
    low, high = _get_thresholds(options)
    if price is None or low >= high:
        return None
    if price < low:
        return PRICE_LEVEL_LOW
    if price < high:
        return PRICE_LEVEL_MID
    return PRICE_LEVEL_HIGH


def _price_level_attrs(
    data: dict[str, Any],
    options: Mapping[str, Any],
) -> dict[str, Any]:
    """Expose configured thresholds and current price for prisniveau."""
    low, high = _get_thresholds(options)
    attrs: dict[str, Any] = {
        "lav_graense": low,
        "hoej_graense": high,
        "enhed": CURRENCY_UNIT,
    }
    price = _get_nu_value(data, "totalInklMoms")
    if price is not None:
        attrs["pris"] = price
    return attrs


def _timer_count(data: dict[str, Any], _options: Mapping[str, Any]) -> int | None:
    """Return count of hourly price entries."""
    timer = data.get("timer")
    if not isinstance(timer, list):
        return None
    return len(timer)


def _timer_attrs(
    data: dict[str, Any],
    _options: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Expose the full recursively sanitized 'timer' list as an attribute."""
    timer = data.get("timer")
    if not isinstance(timer, list):
        return None
    return {
        "timer": [
            sanitize_mapping(item) for item in timer if isinstance(item, Mapping)
        ]
    }


@dataclass(frozen=True, kw_only=True)
class SimpelstromSensorEntityDescription(SensorEntityDescription):
    """Describe a SimpelStrøm sensor entity."""

    value_fn: Callable[[dict[str, Any], Mapping[str, Any]], StateType | datetime]
    attrs_fn: Callable[[dict[str, Any], Mapping[str, Any]], dict[str, Any] | None] = (
        lambda _data, _options: None
    )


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
        value_fn=lambda data, _options: _get_nu_value(data, "totalInklMoms"),
        attrs_fn=_current_price_attrs,
    ),
    SimpelstromSensorEntityDescription(
        key="spotpris_nu",
        translation_key="spotpris_nu",
        native_unit_of_measurement=CURRENCY_UNIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:chart-line",
        value_fn=lambda data, _options: _get_nu_value(data, "spot"),
    ),
    SimpelstromSensorEntityDescription(
        key="nettarif_nu",
        translation_key="nettarif_nu",
        native_unit_of_measurement=CURRENCY_UNIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:transmission-tower",
        value_fn=lambda data, _options: _get_nu_value(data, "nettarif"),
    ),
    SimpelstromSensorEntityDescription(
        key="elafgift_nu",
        translation_key="elafgift_nu",
        native_unit_of_measurement=CURRENCY_UNIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:bank",
        value_fn=lambda data, _options: _get_nu_value(data, "elafgift"),
    ),
    SimpelstromSensorEntityDescription(
        key="billigste_tidspunkt",
        translation_key="billigste_tidspunkt",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:clock-check-outline",
        value_fn=lambda data, _options: _find_cheapest_upcoming_hour(data)[0],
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
    SimpelstromSensorEntityDescription(
        key="laveste_pris_i_dag",
        translation_key="laveste_pris_i_dag",
        native_unit_of_measurement=CURRENCY_UNIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:arrow-down-bold-circle-outline",
        value_fn=lambda data, _options: _find_day_extreme(
            data, day_offset=0, highest=False
        )[1],
        attrs_fn=lambda data, _options: _day_extreme_attrs(
            data, day_offset=0, highest=False
        ),
    ),
    SimpelstromSensorEntityDescription(
        key="hoejeste_pris_i_dag",
        translation_key="hoejeste_pris_i_dag",
        native_unit_of_measurement=CURRENCY_UNIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:arrow-up-bold-circle-outline",
        value_fn=lambda data, _options: _find_day_extreme(
            data, day_offset=0, highest=True
        )[1],
        attrs_fn=lambda data, _options: _day_extreme_attrs(
            data, day_offset=0, highest=True
        ),
    ),
    SimpelstromSensorEntityDescription(
        key="laveste_pris_i_morgen",
        translation_key="laveste_pris_i_morgen",
        native_unit_of_measurement=CURRENCY_UNIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:arrow-down-circle-outline",
        value_fn=lambda data, _options: _find_day_extreme(
            data, day_offset=1, highest=False
        )[1],
        attrs_fn=lambda data, _options: _day_extreme_attrs(
            data, day_offset=1, highest=False
        ),
    ),
    SimpelstromSensorEntityDescription(
        key="hoejeste_pris_i_morgen",
        translation_key="hoejeste_pris_i_morgen",
        native_unit_of_measurement=CURRENCY_UNIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:arrow-up-circle-outline",
        value_fn=lambda data, _options: _find_day_extreme(
            data, day_offset=1, highest=True
        )[1],
        attrs_fn=lambda data, _options: _day_extreme_attrs(
            data, day_offset=1, highest=True
        ),
    ),
    SimpelstromSensorEntityDescription(
        key="prisniveau",
        translation_key="prisniveau",
        device_class=SensorDeviceClass.ENUM,
        options=PRICE_LEVEL_OPTIONS,
        icon="mdi:gauge",
        value_fn=_price_level_value,
        attrs_fn=_price_level_attrs,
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
        self._entry = entry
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
        return self.entity_description.value_fn(
            self.coordinator.data,
            self._entry.options,
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return additional non-sensitive state attributes."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.attrs_fn(
            self.coordinator.data,
            self._entry.options,
        )
