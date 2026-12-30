"""Stdlib-only Home Assistant / aiohttp stubs for offline pytest verification."""

from __future__ import annotations

import sys
import types
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from enum import StrEnum
from pathlib import Path
from typing import Any, Generic, Self, TypeVar
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class CIHeaders(dict[str, str]):
    """Minimal case-insensitive headers mapping matching aiohttp behavior."""

    def __init__(self, data: Mapping[str, str] | None = None) -> None:
        super().__init__()
        if data:
            for key, value in data.items():
                super().__setitem__(key.lower(), value)

    def get(self, key: str, default: Any = None) -> Any:
        return super().get(key.lower(), default)


class FakeStreamReader:
    """Async chunked response stream reader."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks
        self.chunks_yielded = 0

    async def iter_chunked(self, _chunk_size: int) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            self.chunks_yielded += 1
            yield chunk


class FakeResponse:
    """Minimal async context-manager HTTP response stub."""

    def __init__(
        self,
        status: int = 200,
        *,
        body: bytes = b"",
        chunks: list[bytes] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self.status = status
        self.headers = CIHeaders(headers)
        self.content = FakeStreamReader(chunks if chunks is not None else [body])

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None


class FakeClientSession:
    """Minimal aiohttp.ClientSession recording calls and responses."""

    def __init__(self, responses: list[FakeResponse | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: Any = None,
        allow_redirects: bool = True,
    ) -> FakeResponse:
        self.calls.append(
            {
                "url": url,
                "headers": dict(headers or {}),
                "timeout": timeout,
                "allow_redirects": allow_redirects,
            }
        )
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeClock:
    """Mutable clock and timezone backing the stubbed homeassistant.util.dt."""

    def __init__(self) -> None:
        self.tz: ZoneInfo = ZoneInfo("Europe/Copenhagen")
        self.current: datetime = datetime(2026, 6, 15, 12, 0, 0, tzinfo=self.tz)
        self.on_now: Callable[[], None] | None = None

    def set_now(self, dt: datetime) -> None:
        self.current = dt

    def set_tz(self, tz_name: str) -> None:
        self.tz = ZoneInfo(tz_name)

    def now(self) -> datetime:
        result = self.current
        if self.on_now is not None:
            callback = self.on_now
            self.on_now = None
            callback()
        return result


CLOCK = FakeClock()
ACTIVE_SESSION: FakeClientSession | None = None


class FakeConfigEntries:
    """Stubbed hass.config_entries manager."""

    def __init__(self) -> None:
        self.updates: list[dict[str, Any]] = []
        self.forwarded: list[Any] = []
        self.unloaded: list[Any] = []

    def async_update_entry(
        self,
        entry: FakeConfigEntry,
        *,
        data: dict[str, Any] | None = None,
        options: dict[str, Any] | None = None,
    ) -> None:
        if data is not None:
            entry.data = dict(data)
        if options is not None:
            entry.options = dict(options)
        self.updates.append({"entry": entry, "data": data, "options": options})
        for listener in list(entry._update_listeners):
            entry._pending_listeners.append(listener)

    async def async_forward_entry_setups(
        self,
        entry: FakeConfigEntry,
        platforms: list[Any],
    ) -> None:
        self.forwarded.append((entry, list(platforms)))

    async def async_unload_platforms(
        self,
        entry: FakeConfigEntry,
        platforms: list[Any],
    ) -> bool:
        self.unloaded.append((entry, list(platforms)))
        return True


class FakeConfigEntry:
    """Stubbed Home Assistant ConfigEntry."""

    def __init__(
        self,
        *,
        entry_id: str = "entry_1",
        unique_id: str | None = None,
        data: dict[str, Any] | None = None,
        options: dict[str, Any] | None = None,
    ) -> None:
        self.entry_id = entry_id
        self.unique_id = unique_id
        self.data: dict[str, Any] = dict(data or {})
        self.options: dict[str, Any] = dict(options or {})
        self.runtime_data: Any = None
        self._update_listeners: list[Callable[..., Any]] = []
        self._on_unload_callbacks: list[Callable[[], Any]] = []
        self._pending_listeners: list[Callable[..., Any]] = []

    def add_update_listener(
        self,
        listener: Callable[..., Any],
    ) -> Callable[[], None]:
        self._update_listeners.append(listener)

        def _unsub() -> None:
            if listener in self._update_listeners:
                self._update_listeners.remove(listener)

        return _unsub

    def async_on_unload(self, func: Callable[[], Any]) -> None:
        self._on_unload_callbacks.append(func)

    def unload(self) -> None:
        while self._on_unload_callbacks:
            cb = self._on_unload_callbacks.pop()
            cb()


class FakeHass:
    """Stubbed HomeAssistant instance tracking time listeners."""

    def __init__(self) -> None:
        self.config_entries = FakeConfigEntries()
        self.time_listeners: list[dict[str, Any]] = []


def _install_stubs() -> None:
    """Register minimal stub modules into sys.modules."""
    if "homeassistant" in sys.modules:
        return

    # aiohttp stub
    aiohttp_mod = types.ModuleType("aiohttp")

    class ClientError(Exception):
        pass

    class ContentTypeError(ClientError):
        pass

    class ClientTimeout:
        def __init__(self, *, total: float | None = None) -> None:
            self.total = total

    aiohttp_mod.ClientError = ClientError  # type: ignore[attr-defined]
    aiohttp_mod.ContentTypeError = ContentTypeError  # type: ignore[attr-defined]
    aiohttp_mod.ClientTimeout = ClientTimeout  # type: ignore[attr-defined]
    aiohttp_mod.ClientSession = FakeClientSession  # type: ignore[attr-defined]
    aiohttp_mod.ClientResponse = FakeResponse  # type: ignore[attr-defined]
    sys.modules["aiohttp"] = aiohttp_mod

    # voluptuous stub
    vol_mod = types.ModuleType("voluptuous")

    class Schema:
        def __init__(self, schema: Any) -> None:
            self.schema = schema

    class Required:
        def __init__(self, key: str, default: Any = None) -> None:
            self.key = key
            self.default = default

    vol_mod.Schema = Schema  # type: ignore[attr-defined]
    vol_mod.Required = Required  # type: ignore[attr-defined]
    sys.modules["voluptuous"] = vol_mod

    # homeassistant root package
    ha_mod = types.ModuleType("homeassistant")
    sys.modules["homeassistant"] = ha_mod

    # homeassistant.data_entry_flow
    def_mod = types.ModuleType("homeassistant.data_entry_flow")

    class AbortFlow(Exception):
        def __init__(
            self,
            reason: str,
            description_placeholders: dict[str, str] | None = None,
        ) -> None:
            super().__init__(reason)
            self.reason = reason
            self.description_placeholders = description_placeholders

    def_mod.AbortFlow = AbortFlow  # type: ignore[attr-defined]
    sys.modules["homeassistant.data_entry_flow"] = def_mod

    # homeassistant.const
    const_mod = types.ModuleType("homeassistant.const")

    class Platform(StrEnum):
        SENSOR = "sensor"

    const_mod.Platform = Platform  # type: ignore[attr-defined]
    sys.modules["homeassistant.const"] = const_mod

    # homeassistant.core
    core_mod = types.ModuleType("homeassistant.core")

    def callback(func: Callable[..., Any]) -> Callable[..., Any]:
        return func

    core_mod.HomeAssistant = FakeHass  # type: ignore[attr-defined]
    core_mod.callback = callback  # type: ignore[attr-defined]
    sys.modules["homeassistant.core"] = core_mod

    # homeassistant.exceptions
    exc_mod = types.ModuleType("homeassistant.exceptions")

    class ConfigEntryAuthFailed(Exception):
        pass

    exc_mod.ConfigEntryAuthFailed = ConfigEntryAuthFailed  # type: ignore[attr-defined]
    sys.modules["homeassistant.exceptions"] = exc_mod

    # homeassistant.config_entries
    ce_mod = types.ModuleType("homeassistant.config_entries")
    _T = TypeVar("_T")

    class ConfigEntry(Generic[_T]):
        pass

    class ConfigFlow:
        def __init_subclass__(cls, domain: str | None = None, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls.domain = domain

        def __init__(self) -> None:
            self.hass = FakeHass()
            self.unique_id: str | None = None
            self.context: dict[str, Any] = {}
            self._reauth_entry: FakeConfigEntry | None = None
            self._existing_entries: list[FakeConfigEntry] = []

        async def async_set_unique_id(
            self,
            unique_id: str | None,
            *,
            raise_on_progress: bool = True,
        ) -> None:
            _ = raise_on_progress
            self.unique_id = unique_id

        def _abort_if_unique_id_configured(self) -> None:
            for entry in self._existing_entries:
                if entry.unique_id == self.unique_id:
                    raise AbortFlow("already_configured")

        def _abort_if_unique_id_mismatch(self, *, reason: str = "wrong_account") -> None:
            entry = self._get_reauth_entry()
            if entry.unique_id != self.unique_id:
                raise AbortFlow(reason)

        def _get_reauth_entry(self) -> FakeConfigEntry:
            if self._reauth_entry is None:
                raise RuntimeError("No reauth entry attached")
            return self._reauth_entry

        def async_create_entry(
            self,
            *,
            title: str,
            data: dict[str, Any],
        ) -> dict[str, Any]:
            return {"type": "create_entry", "title": title, "data": data}

        def async_show_form(
            self,
            *,
            step_id: str,
            data_schema: Any = None,
            errors: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "form",
                "step_id": step_id,
                "data_schema": data_schema,
                "errors": errors or {},
            }

        def async_update_reload_and_abort(
            self,
            entry: FakeConfigEntry,
            *,
            data_updates: dict[str, Any] | None = None,
            reason: str = "reauth_successful",
        ) -> dict[str, Any]:
            if data_updates:
                entry.data = {**entry.data, **data_updates}
            return {"type": "abort", "reason": reason, "entry": entry}

    class OptionsFlow:
        def __init__(self) -> None:
            self.config_entry: FakeConfigEntry | None = None

        def async_create_entry(
            self,
            *,
            title: str,
            data: dict[str, Any],
        ) -> dict[str, Any]:
            return {"type": "create_entry", "title": title, "data": data}

        def async_show_form(
            self,
            *,
            step_id: str,
            data_schema: Any = None,
            errors: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "form",
                "step_id": step_id,
                "data_schema": data_schema,
                "errors": errors or {},
            }

    ce_mod.ConfigEntry = ConfigEntry  # type: ignore[attr-defined]
    ce_mod.ConfigFlow = ConfigFlow  # type: ignore[attr-defined]
    ce_mod.ConfigFlowResult = dict[str, Any]  # type: ignore[attr-defined]
    ce_mod.OptionsFlow = OptionsFlow  # type: ignore[attr-defined]
    sys.modules["homeassistant.config_entries"] = ce_mod

    # homeassistant.helpers
    helpers_mod = types.ModuleType("homeassistant.helpers")
    sys.modules["homeassistant.helpers"] = helpers_mod

    # homeassistant.helpers.aiohttp_client
    ac_mod = types.ModuleType("homeassistant.helpers.aiohttp_client")

    def async_get_clientsession(_hass: FakeHass) -> FakeClientSession:
        if ACTIVE_SESSION is None:
            raise RuntimeError("ACTIVE_SESSION not configured in test")
        return ACTIVE_SESSION

    ac_mod.async_get_clientsession = async_get_clientsession  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.aiohttp_client"] = ac_mod

    # homeassistant.helpers.device_registry
    dr_mod = types.ModuleType("homeassistant.helpers.device_registry")

    class DeviceEntryType(StrEnum):
        SERVICE = "service"

    @dataclass
    class DeviceInfo:
        identifiers: set[tuple[str, str]] = field(default_factory=set)
        name: str | None = None
        manufacturer: str | None = None
        entry_type: DeviceEntryType | None = None
        configuration_url: str | None = None

    dr_mod.DeviceEntryType = DeviceEntryType  # type: ignore[attr-defined]
    dr_mod.DeviceInfo = DeviceInfo  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.device_registry"] = dr_mod

    # homeassistant.helpers.entity_platform
    ep_mod = types.ModuleType("homeassistant.helpers.entity_platform")
    ep_mod.AddEntitiesCallback = Callable[..., None]  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.entity_platform"] = ep_mod

    # homeassistant.helpers.event
    ev_mod = types.ModuleType("homeassistant.helpers.event")

    def async_track_time_change(
        hass: FakeHass,
        action: Callable[[datetime], Any],
        *,
        hour: Any = None,
        minute: Any = None,
        second: Any = None,
    ) -> Callable[[], None]:
        record = {
            "action": action,
            "hour": hour,
            "minute": minute,
            "second": second,
        }
        hass.time_listeners.append(record)

        def _unsub() -> None:
            if record in hass.time_listeners:
                hass.time_listeners.remove(record)

        return _unsub

    ev_mod.async_track_time_change = async_track_time_change  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.event"] = ev_mod

    # homeassistant.helpers.selector
    sel_mod = types.ModuleType("homeassistant.helpers.selector")

    class NumberSelectorMode(StrEnum):
        BOX = "box"

    class TextSelectorType(StrEnum):
        PASSWORD = "password"

    @dataclass
    class NumberSelectorConfig:
        min: float | None = None
        max: float | None = None
        step: float | None = None
        mode: NumberSelectorMode = NumberSelectorMode.BOX
        unit_of_measurement: str | None = None

    class NumberSelector:
        def __init__(self, config: NumberSelectorConfig) -> None:
            self.config = config

    @dataclass
    class TextSelectorConfig:
        type: TextSelectorType = TextSelectorType.PASSWORD

    class TextSelector:
        def __init__(self, config: TextSelectorConfig) -> None:
            self.config = config

    sel_mod.NumberSelector = NumberSelector  # type: ignore[attr-defined]
    sel_mod.NumberSelectorConfig = NumberSelectorConfig  # type: ignore[attr-defined]
    sel_mod.NumberSelectorMode = NumberSelectorMode  # type: ignore[attr-defined]
    sel_mod.TextSelector = TextSelector  # type: ignore[attr-defined]
    sel_mod.TextSelectorConfig = TextSelectorConfig  # type: ignore[attr-defined]
    sel_mod.TextSelectorType = TextSelectorType  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.selector"] = sel_mod

    # homeassistant.helpers.typing
    typ_mod = types.ModuleType("homeassistant.helpers.typing")
    typ_mod.StateType = str | int | float | None  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.typing"] = typ_mod

    # homeassistant.helpers.update_coordinator
    uc_mod = types.ModuleType("homeassistant.helpers.update_coordinator")

    class UpdateFailed(Exception):
        def __init__(
            self,
            message: str,
            *,
            retry_after: float | None = None,
        ) -> None:
            super().__init__(message)
            self.retry_after = retry_after

    class DataUpdateCoordinator(Generic[_T]):
        def __init__(
            self,
            hass: FakeHass,
            logger: Any,
            *,
            config_entry: Any = None,
            name: str,
            update_interval: Any = None,
        ) -> None:
            self.hass = hass
            self.logger = logger
            self.config_entry = config_entry
            self.name = name
            self.update_interval = update_interval
            self.data: Any = None
            self._listeners: list[Callable[[], None]] = []

        def async_add_listener(
            self,
            update_callback: Callable[[], None],
        ) -> Callable[[], None]:
            self._listeners.append(update_callback)

            def _unsub() -> None:
                if update_callback in self._listeners:
                    self._listeners.remove(update_callback)

            return _unsub

        def async_update_listeners(self) -> None:
            for listener in list(self._listeners):
                listener()

        def async_set_updated_data(self, data: Any) -> None:
            self.data = data
            self.async_update_listeners()

        async def _async_update_data(self) -> Any:
            raise NotImplementedError

        async def async_config_entry_first_refresh(self) -> None:
            self.data = await self._async_update_data()

    class CoordinatorEntity(Generic[_T]):
        def __init__(self, coordinator: _T) -> None:
            self.coordinator = coordinator
            self.written_states: list[tuple[Any, dict[str, Any] | None]] = []
            if hasattr(coordinator, "async_add_listener"):
                coordinator.async_add_listener(self._handle_coordinator_update)

        def _handle_coordinator_update(self) -> None:
            self.async_write_ha_state()  # type: ignore[attr-defined]

    uc_mod.UpdateFailed = UpdateFailed  # type: ignore[attr-defined]
    uc_mod.DataUpdateCoordinator = DataUpdateCoordinator  # type: ignore[attr-defined]
    uc_mod.CoordinatorEntity = CoordinatorEntity  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.update_coordinator"] = uc_mod

    # homeassistant.components.sensor
    comp_mod = types.ModuleType("homeassistant.components")
    sys.modules["homeassistant.components"] = comp_mod

    sensor_mod = types.ModuleType("homeassistant.components.sensor")

    class SensorDeviceClass(StrEnum):
        TIMESTAMP = "timestamp"
        ENUM = "enum"

    class SensorStateClass(StrEnum):
        MEASUREMENT = "measurement"

    @dataclass(frozen=True, kw_only=True)
    class SensorEntityDescription:
        key: str
        translation_key: str | None = None
        native_unit_of_measurement: str | None = None
        state_class: SensorStateClass | None = None
        device_class: SensorDeviceClass | None = None
        suggested_display_precision: int | None = None
        options: list[str] | None = None
        icon: str | None = None

    class SensorEntity:
        native_value: Any
        extra_state_attributes: dict[str, Any] | None
        written_states: list[tuple[Any, dict[str, Any] | None]]

        def async_write_ha_state(self) -> None:
            val = self.native_value
            attrs = self.extra_state_attributes
            self.written_states.append((val, attrs))

    sensor_mod.SensorDeviceClass = SensorDeviceClass  # type: ignore[attr-defined]
    sensor_mod.SensorStateClass = SensorStateClass  # type: ignore[attr-defined]
    sensor_mod.SensorEntityDescription = SensorEntityDescription  # type: ignore[attr-defined]
    sensor_mod.SensorEntity = SensorEntity  # type: ignore[attr-defined]
    sys.modules["homeassistant.components.sensor"] = sensor_mod

    # homeassistant.util.dt
    util_mod = types.ModuleType("homeassistant.util")
    sys.modules["homeassistant.util"] = util_mod

    dt_mod = types.ModuleType("homeassistant.util.dt")

    def parse_datetime(dt_str: str) -> datetime | None:
        normalized = dt_str.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(normalized)
        except ValueError:
            return None

    def get_default_time_zone() -> tzinfo:
        return CLOCK.tz

    def as_local(dt_obj: datetime) -> datetime:
        if dt_obj.tzinfo is None:
            return dt_obj.replace(tzinfo=CLOCK.tz)
        return dt_obj.astimezone(CLOCK.tz)

    def now() -> datetime:
        return CLOCK.now()

    dt_mod.parse_datetime = parse_datetime  # type: ignore[attr-defined]
    dt_mod.get_default_time_zone = get_default_time_zone  # type: ignore[attr-defined]
    dt_mod.as_local = as_local  # type: ignore[attr-defined]
    dt_mod.now = now  # type: ignore[attr-defined]
    util_mod.dt = dt_mod  # type: ignore[attr-defined]
    sys.modules["homeassistant.util.dt"] = dt_mod


_install_stubs()
