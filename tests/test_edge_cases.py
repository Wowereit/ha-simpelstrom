"""Edge-case pytest suite for SimpelStrøm F1–F6 hardening."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import conftest
import pytest
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.simpelstrom import async_setup_entry, async_unload_entry
from custom_components.simpelstrom import coordinator as coord_mod
from custom_components.simpelstrom.config_flow import (
    SimpelstromConfigFlow,
    _build_unique_id,
)
from custom_components.simpelstrom.const import (
    CONF_API_KEY,
    DOMAIN,
    HEADER_RENEWED_TOKEN,
    MAX_API_KEY_LENGTH,
    MAX_RESPONSE_BYTES,
    MAX_RETRY_AFTER_SECONDS,
)
from custom_components.simpelstrom.coordinator import (
    SimpelstromAuthError,
    SimpelstromConnectionError,
    SimpelstromDataUpdateCoordinator,
    async_fetch_prices,
)
from custom_components.simpelstrom.sensor import (
    SENSOR_DESCRIPTIONS,
    SimpelstromSensor,
)

VALID_PAYLOAD: dict[str, Any] = {
    "maalepunkt": "123456789012345678",
    "nu": {"totalInklMoms": 1.5, "spot": 0.8, "nettarif": 0.4, "elafgift": 0.3},
    "timer": [
        {
            "start": "2026-06-15T10:00:00Z",
            "totalInklMoms": 1.5,
            "spot": 0.8,
            "nettarif": 0.4,
            "elafgift": 0.3,
        }
    ],
}


def _collect_keys(obj: Any, prefix: str = "") -> set[str]:
    keys: set[str] = set()
    if isinstance(obj, dict):
        for key, value in obj.items():
            full = f"{prefix}.{key}" if prefix else key
            keys.add(full)
            keys.update(_collect_keys(value, full))
    return keys


def _has_sensitive_key(obj: Any) -> bool:
    fragments = (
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
    if isinstance(obj, dict):
        for key, value in obj.items():
            normalized = (
                str(key).lower().replace("_", "").replace("-", "").replace(" ", "")
            )
            if any(fragment in normalized for fragment in fragments):
                return True
            if _has_sensitive_key(value):
                return True
    elif isinstance(obj, (list, tuple)):
        return any(_has_sensitive_key(item) for item in obj)
    return False


# 1. Invalid/non-ASCII X-Fornyet-Token preserves stored key and redacts logs
@pytest.mark.parametrize(
    "bad_token",
    [
        "",
        "   ",
        "bad\r\nInjected-Header: evil",
        "\nbad-leading-newline",
        "bad key with spaces",
        "nøgle-non-ascii-123",
        "x" * (MAX_API_KEY_LENGTH + 1),
    ],
)
def test_invalid_renewed_token_preserves_key_and_redacts_logs(
    bad_token: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Invalid X-Fornyet-Token must never overwrite the key or leak in logs."""
    original_key = "valid-alpha-key-12345"
    body = json.dumps(VALID_PAYLOAD).encode("utf-8")
    session = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=body, headers={HEADER_RENEWED_TOKEN: bad_token})]
    )
    conftest.ACTIVE_SESSION = session
    hass = conftest.FakeHass()
    entry = conftest.FakeConfigEntry(data={CONF_API_KEY: original_key})
    coordinator = SimpelstromDataUpdateCoordinator(hass, entry)

    with caplog.at_level(logging.DEBUG):
        data = asyncio.run(coordinator._async_update_data())

    assert "nu" in data
    assert entry.data[CONF_API_KEY] == original_key
    assert hass.config_entries.updates == []
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert HEADER_RENEWED_TOKEN in warnings[0].getMessage()
    full_log = caplog.text
    assert original_key not in full_log
    if bad_token.strip():
        assert bad_token not in full_log


def test_invalid_user_api_key_and_redacted_exception_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Invalid user keys fail before HTTP; unexpected errors log type name only."""
    bad_user_key = "secret-user-key\r\nX-Evil: 1"
    session = conftest.FakeClientSession([])
    conftest.ACTIVE_SESSION = session

    with pytest.raises(SimpelstromAuthError):
        asyncio.run(async_fetch_prices(session, bad_user_key))
    assert session.calls == []

    flow = SimpelstromConfigFlow()
    flow.hass = conftest.FakeHass()
    result = asyncio.run(flow.async_step_user({CONF_API_KEY: "nøgle-æøå"}))
    assert result["type"] == "form"
    assert result["errors"]["base"] == "invalid_auth"
    assert session.calls == []

    # Unexpected exception in config flow logs only exception class name.
    secret_marker = "sk-secret-do-not-log-98765"

    async def _boom(_raw_key: str) -> tuple[dict[str, Any], str]:
        raise RuntimeError(f"Authorization: Bearer {secret_marker}")

    flow._async_validate_api_key = _boom  # type: ignore[method-assign]
    with caplog.at_level(logging.ERROR):
        user_err = asyncio.run(flow.async_step_user({CONF_API_KEY: secret_marker}))
        flow._reauth_entry = conftest.FakeConfigEntry(
            unique_id=_build_unique_id(VALID_PAYLOAD),
            data={CONF_API_KEY: "old-key"},
        )
        reauth_err = asyncio.run(
            flow.async_step_reauth_confirm({CONF_API_KEY: secret_marker})
        )

    assert user_err["errors"]["base"] == "unknown"
    assert reauth_err["errors"]["base"] == "unknown"
    assert "RuntimeError" in caplog.text
    assert secret_marker not in caplog.text
    assert "Bearer" not in caplog.text


# 2. Reauth meter/account mismatch (wrong_account) + legacy DOMAIN fallback + i18n
def test_reauth_meter_mismatch_and_domain_fallback() -> None:
    """Reauth rejects mismatched meters, allows matching and DOMAIN-fallback."""
    meter_a_payload = {**VALID_PAYLOAD, "maalepunkt": "111111111111111111"}
    meter_b_payload = {**VALID_PAYLOAD, "maalepunkt": "222222222222222222"}
    meter_a_uid = _build_unique_id(meter_a_payload)

    # Mismatch aborts with wrong_account and preserves existing key.
    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=json.dumps(meter_b_payload).encode("utf-8"))]
    )
    entry_a = conftest.FakeConfigEntry(
        unique_id=meter_a_uid,
        data={CONF_API_KEY: "old-meter-a-key"},
    )
    flow = SimpelstromConfigFlow()
    flow.hass = conftest.FakeHass()
    flow._reauth_entry = entry_a

    with pytest.raises(AbortFlow) as exc_info:
        asyncio.run(flow.async_step_reauth_confirm({CONF_API_KEY: "new-meter-b-key"}))
    assert exc_info.value.reason == "wrong_account"
    assert entry_a.data[CONF_API_KEY] == "old-meter-a-key"

    # Matching meter succeeds and updates stored key.
    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=json.dumps(meter_a_payload).encode("utf-8"))]
    )
    res_match = asyncio.run(
        flow.async_step_reauth_confirm({CONF_API_KEY: "new-meter-a-key"})
    )
    assert res_match["type"] == "abort"
    assert res_match["reason"] == "reauth_successful"
    assert entry_a.data[CONF_API_KEY] == "new-meter-a-key"

    # Legacy DOMAIN-fallback entry succeeds without mismatch abort.
    legacy_entry = conftest.FakeConfigEntry(
        unique_id=DOMAIN,
        data={CONF_API_KEY: "old-legacy-key"},
    )
    flow._reauth_entry = legacy_entry
    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=json.dumps(meter_b_payload).encode("utf-8"))]
    )
    res_legacy = asyncio.run(
        flow.async_step_reauth_confirm({CONF_API_KEY: "new-legacy-key"})
    )
    assert res_legacy["type"] == "abort"
    assert res_legacy["reason"] == "reauth_successful"
    assert legacy_entry.data[CONF_API_KEY] == "new-legacy-key"

    # Verify EN/DA wrong_account translations and recursive key parity.
    trans_dir = Path("custom_components/simpelstrom/translations")
    en = json.loads((trans_dir / "en.json").read_text(encoding="utf-8"))
    da = json.loads((trans_dir / "da.json").read_text(encoding="utf-8"))
    assert en["config"]["abort"]["wrong_account"]
    assert da["config"]["abort"]["wrong_account"]
    assert _collect_keys(en) == _collect_keys(da)


# 3. HTTP 302 and 204 rejected with allow_redirects=False
@pytest.mark.parametrize("status", [302, 204])
def test_http_302_and_204_rejected_without_redirects(status: int) -> None:
    """Non-200 statuses such as 302 and 204 fail and disable redirects."""
    headers = {"Location": "https://evil.example/steal"} if status == 302 else {}
    session = conftest.FakeClientSession(
        [conftest.FakeResponse(status, body=b"", headers=headers)]
    )
    with pytest.raises(SimpelstromConnectionError, match=str(status)):
        asyncio.run(async_fetch_prices(session, "valid-alpha-key-12345"))
    assert session.calls[0]["allow_redirects"] is False

    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(status, body=b"", headers=headers)]
    )
    hass = conftest.FakeHass()
    entry = conftest.FakeConfigEntry(data={CONF_API_KEY: "valid-alpha-key-12345"})
    coordinator = SimpelstromDataUpdateCoordinator(hass, entry)
    with pytest.raises(UpdateFailed, match=str(status)):
        asyncio.run(coordinator._async_update_data())
    assert conftest.ACTIVE_SESSION.calls[0]["allow_redirects"] is False


# 4. HTTP 429 Retry-After clamping and invalid handling
@pytest.mark.parametrize(
    ("header_value", "expected"),
    [
        ("999999", float(MAX_RETRY_AFTER_SECONDS)),
        ("120", 120.0),
        ("invalid", None),
        ("0", None),
        ("-5", None),
        (None, None),
    ],
)
def test_http_429_retry_after_clamping(
    header_value: str | None,
    expected: float | None,
) -> None:
    """HTTP 429 parses positive numeric Retry-After and clamps to explicit max."""
    headers = {"Retry-After": header_value} if header_value is not None else {}
    session = conftest.FakeClientSession([conftest.FakeResponse(429, headers=headers)])
    with pytest.raises(SimpelstromConnectionError) as fetch_exc:
        asyncio.run(async_fetch_prices(session, "valid-alpha-key-12345"))
    assert fetch_exc.value.retry_after == expected

    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(429, headers=headers)]
    )
    hass = conftest.FakeHass()
    entry = conftest.FakeConfigEntry(data={CONF_API_KEY: "valid-alpha-key-12345"})
    coordinator = SimpelstromDataUpdateCoordinator(hass, entry)
    with pytest.raises(UpdateFailed) as coord_exc:
        asyncio.run(coordinator._async_update_data())
    assert coord_exc.value.retry_after == expected


# 5. Oversized response body (streamed and Content-Length)
def test_oversized_response_body_rejected() -> None:
    """Responses exceeding MAX_RESPONSE_BYTES fail via Content-Length or stream."""
    chunk = b"a" * (MAX_RESPONSE_BYTES // 2 + 16)
    stream_resp = conftest.FakeResponse(200, chunks=[chunk, chunk, chunk])
    session = conftest.FakeClientSession([stream_resp])
    with pytest.raises(SimpelstromConnectionError, match="maximum allowed size"):
        asyncio.run(async_fetch_prices(session, "valid-alpha-key-12345"))
    # Stopped reading as soon as cap was exceeded (did not read 3rd chunk).
    assert stream_resp.content.chunks_yielded == 2

    header_resp = conftest.FakeResponse(
        200,
        body=b"{}",
        headers={"Content-Length": str(MAX_RESPONSE_BYTES + 1)},
    )
    conftest.ACTIVE_SESSION = conftest.FakeClientSession([header_resp])
    hass = conftest.FakeHass()
    entry = conftest.FakeConfigEntry(data={CONF_API_KEY: "valid-alpha-key-12345"})
    coordinator = SimpelstromDataUpdateCoordinator(hass, entry)
    with pytest.raises(UpdateFailed, match="maximum allowed size"):
        asyncio.run(coordinator._async_update_data())
    assert header_resp.content.chunks_yielded == 0


# 6. Mixed corrupt timer entries + missing CONF_API_KEY
def test_mixed_corrupt_timer_and_missing_api_key() -> None:
    """Corrupt timer items are filtered at ingestion; missing key raises auth error."""
    conftest.CLOCK.set_tz("Europe/Copenhagen")
    conftest.CLOCK.set_now(
        datetime(2026, 6, 15, 10, 0, tzinfo=ZoneInfo("Europe/Copenhagen"))
    )
    corrupt_payload: dict[str, Any] = {
        "maalepunkt": "123456789012345678",
        "nu": {
            "totalInklMoms": -0.25,
            "spot": float("nan"),
            "authorization": "Bearer hidden",
        },
        "timer": [
            "not-a-dict",
            None,
            123,
            {"start": "2026-06-15T10:00:00+02:00", "totalInklMoms": float("nan")},
            {"start": "2026-06-15T11:00:00+02:00", "totalInklMoms": float("inf")},
            {"start": "2026-06-15T12:00:00+02:00", "totalInklMoms": "inf"},
            {"dato": "2026-06-15", "time": True, "totalInklMoms": 1.0},
            {"dato": "2026-06-15", "time": -1, "totalInklMoms": 1.0},
            {"dato": "2026-06-15", "time": 24, "totalInklMoms": 1.0},
            {"dato": "2026-06-15", "time": float("nan"), "totalInklMoms": 1.0},
            {"dato": "2026-06-15", "time": 1.5, "totalInklMoms": 1.0},
            {"dato": "2026-06-15", "time": "²", "totalInklMoms": 1.0},
            {
                "start": "2026-06-15T10:00:00+02:00",
                "totalInklMoms": -0.25,
                "spot": float("nan"),
                "nested": {"målepunkt": "999", "api_key": "x", "ok": 1},
            },
            {
                "tid": "2026-06-15T11:00:00+02:00",
                "totalInklMoms": 2.1,
                "token": "secret",
            },
        ],
    }
    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=json.dumps(corrupt_payload).encode("utf-8"))]
    )
    hass = conftest.FakeHass()
    entry = conftest.FakeConfigEntry(data={CONF_API_KEY: "valid-alpha-key-12345"})
    coordinator = SimpelstromDataUpdateCoordinator(hass, entry)

    data = asyncio.run(coordinator._async_update_data())
    coordinator.data = data

    assert len(data["timer"]) == 2
    assert data["timer"][0]["totalInklMoms"] == -0.25
    assert data["timer"][0]["spot"] is None
    assert data["nu"]["spot"] is None
    assert not _has_sensitive_key(data)

    timer_desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "elpris_timer")
    timer_sensor = SimpelstromSensor(coordinator, entry, timer_desc)
    assert timer_sensor.native_value == 2
    timer_attrs = timer_sensor.extra_state_attributes
    assert timer_attrs is not None
    assert len(timer_attrs["timer"]) == 2
    assert not _has_sensitive_key(timer_attrs)

    # Missing or non-string CONF_API_KEY raises ConfigEntryAuthFailed, not KeyError.
    for bad_data in ({}, {CONF_API_KEY: 12345}):
        bad_session = conftest.FakeClientSession([])
        conftest.ACTIVE_SESSION = bad_session
        bad_entry = conftest.FakeConfigEntry(data=bad_data)
        bad_coord = SimpelstromDataUpdateCoordinator(hass, bad_entry)
        with pytest.raises(ConfigEntryAuthFailed):
            asyncio.run(bad_coord._async_update_data())
        assert bad_session.calls == []


# 7. DST spring/fall + midnight/:00:00 atomic consistency + cache reuse + unload cleanup
def test_dst_cache_atomic_boundaries_and_unload_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify DST-safe caching, atomic boundary reads, and unload listener cleanup."""
    cph = ZoneInfo("Europe/Copenhagen")
    conftest.CLOCK.set_tz("Europe/Copenhagen")

    parse_calls = 0
    real_parse = coord_mod._parse_hourly_entries

    def _counting_parse(data: Any) -> list[coord_mod.HourlyEntry]:
        nonlocal parse_calls
        parse_calls += 1
        return real_parse(data)

    monkeypatch.setattr(coord_mod, "_parse_hourly_entries", _counting_parse)

    # DST spring-forward: 2026-03-29 (01:00+01:00 -> 03:00+02:00)
    spring_payload = {
        "nu": {"totalInklMoms": 1.2},
        "timer": [
            {"start": "2026-03-29T00:00:00Z", "totalInklMoms": 0.5},  # 01:00+01:00
            {"start": "2026-03-29T01:00:00Z", "totalInklMoms": 1.2},  # 03:00+02:00
            {"start": "2026-03-29T02:00:00Z", "totalInklMoms": 2.4},  # 04:00+02:00
        ],
    }
    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=json.dumps(spring_payload).encode("utf-8"))]
    )
    hass = conftest.FakeHass()
    entry = conftest.FakeConfigEntry(data={CONF_API_KEY: "valid-alpha-key-12345"})
    conftest.CLOCK.set_now(datetime(2026, 3, 29, 0, 30, tzinfo=UTC).astimezone(cph))

    assert asyncio.run(async_setup_entry(hass, entry)) is True
    coordinator = entry.runtime_data
    sensors = {
        desc.key: SimpelstromSensor(coordinator, entry, desc)
        for desc in SENSOR_DESCRIPTIONS
    }

    # Single parse across all 11 sensors reading value and attrs.
    parse_calls = 0
    with coordinator.pin_hour_start():
        for sensor in sensors.values():
            _ = sensor.native_value
            _ = sensor.extra_state_attributes
    assert parse_calls == 1
    assert sensors["laveste_pris_i_dag"].native_value == 0.5

    # Advance across spring-forward jump to 03:05+02:00; offset change invalidates cache.
    conftest.CLOCK.set_now(datetime(2026, 3, 29, 1, 5, tzinfo=UTC).astimezone(cph))
    assert sensors["laveste_pris_i_dag"].native_value == 1.2
    assert parse_calls == 2

    # DST fall-back: 2026-10-25 repeated 02:00 hour (fold=0 +02:00 vs fold=1 +01:00).
    fall_payload = {
        "nu": {"totalInklMoms": 1.0},
        "timer": [
            {"start": "2026-10-25T00:00:00Z", "totalInklMoms": 5.0},  # 02:00+02:00 fold=0
            {"start": "2026-10-25T01:00:00Z", "totalInklMoms": 1.0},  # 02:00+01:00 fold=1
        ],
    }
    coordinator.async_set_updated_data(fall_payload)

    # During first 02:00 (fold=0), both 5.0 and 1.0 are upcoming.
    conftest.CLOCK.set_now(datetime(2026, 10, 25, 0, 15, tzinfo=UTC).astimezone(cph))
    assert sensors["hoejeste_pris_i_dag"].native_value == 5.0
    assert sensors["laveste_pris_i_dag"].native_value == 1.0

    # During second 02:00 (fold=1), 02:00+02:00 has passed; offset key invalidates cache.
    conftest.CLOCK.set_now(datetime(2026, 10, 25, 1, 15, tzinfo=UTC).astimezone(cph))
    assert sensors["hoejeste_pris_i_dag"].native_value == 1.0
    assert sensors["laveste_pris_i_dag"].native_value == 1.0

    # Atomic consistency across midnight 23:59:59 -> 00:00:01 inside async_write_ha_state.
    midnight_payload = {
        "nu": {"totalInklMoms": 2.0},
        "timer": [
            {"start": "2026-06-15T23:00:00+02:00", "totalInklMoms": 4.0},
            {"start": "2026-06-16T00:00:00+02:00", "totalInklMoms": 1.0},
        ],
    }
    coordinator.async_set_updated_data(midnight_payload)
    conftest.CLOCK.set_now(datetime(2026, 6, 15, 23, 59, 59, tzinfo=cph))
    conftest.CLOCK.on_now = lambda: conftest.CLOCK.set_now(
        datetime(2026, 6, 16, 0, 0, 1, tzinfo=cph)
    )
    low_today = sensors["laveste_pris_i_dag"]
    low_today.written_states.clear()
    low_today.async_write_ha_state()
    val, attrs = low_today.written_states[-1]
    assert val == 4.0
    assert attrs is not None
    assert attrs["tid"] == "23:00"

    # Hourly tick listener registered at :00:01 refreshes with 0 HTTP requests.
    assert len(hass.time_listeners) == 1
    tick = hass.time_listeners[0]
    assert tick["minute"] == 0
    assert tick["second"] == 1
    assert len(entry._update_listeners) == 1
    calls_before_tick = len(conftest.ACTIVE_SESSION.calls)
    conftest.CLOCK.set_now(datetime(2026, 6, 16, 0, 0, 1, tzinfo=cph))
    low_today.written_states.clear()
    tick["action"](conftest.CLOCK.current)
    assert len(conftest.ACTIVE_SESSION.calls) == calls_before_tick
    assert low_today.written_states[-1][0] == 1.0
    assert low_today.written_states[-1][1]["tid"] == "00:00"

    # Unload cleans up both hourly tick listener and options update listener.
    assert asyncio.run(async_unload_entry(hass, entry)) is True
    entry.unload()
    assert hass.time_listeners == []
    assert entry._update_listeners == []


def test_nested_maaler_maalepunkt_unique_id_reauth_and_sanitization() -> None:
    """Nested maaler.maalepunkt drives distinct unique_ids and stays scrubbed."""
    nested_a = {
        **VALID_PAYLOAD,
        "maaler": {"maalepunkt": "111111111111111111", "netselskab": "Radius"},
    }
    nested_b = {
        **VALID_PAYLOAD,
        "maaler": {"maalepunkt": "222222222222222222", "netselskab": "Cerius"},
    }
    nested_a.pop("maalepunkt")
    nested_b.pop("maalepunkt")

    uid_a = _build_unique_id(nested_a)
    uid_b = _build_unique_id(nested_b)
    assert uid_a != DOMAIN
    assert uid_b != DOMAIN
    assert uid_a != uid_b

    # Nested maaler.maalepunkt takes priority over top-level maalepunkt.
    both_payload = {
        **VALID_PAYLOAD,
        "maalepunkt": "999999999999999999",
        "maaler": {"maalepunkt": "111111111111111111"},
    }
    assert _build_unique_id(both_payload) == uid_a

    # Falls back to top-level when maaler is absent or maalepunkt is blank/invalid.
    for blank_maaler in (
        {},
        {"maalepunkt": None},
        {"maalepunkt": ""},
        {"maalepunkt": "   "},
        {"maalepunkt": True},
        {"maalepunkt": {"nested": "ignored"}},
    ):
        fallback_payload = {
            **VALID_PAYLOAD,
            "maalepunkt": "333333333333333333",
            "maaler": blank_maaler,
        }
        assert _build_unique_id(fallback_payload) == _build_unique_id(
            {**VALID_PAYLOAD, "maalepunkt": "333333333333333333"}
        )

    assert _build_unique_id({"nu": {"totalInklMoms": 1.0}}) == DOMAIN

    # Multi-meter user setup succeeds for both meters; duplicate Meter A aborts.
    flow = SimpelstromConfigFlow()
    flow.hass = conftest.FakeHass()

    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=json.dumps(nested_a).encode("utf-8"))]
    )
    res_a = asyncio.run(flow.async_step_user({CONF_API_KEY: "meter-a-key-12345"}))
    assert res_a["type"] == "create_entry"
    assert flow.unique_id == uid_a
    entry_a = conftest.FakeConfigEntry(unique_id=uid_a, data=res_a["data"])
    flow._existing_entries.append(entry_a)

    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=json.dumps(nested_b).encode("utf-8"))]
    )
    res_b = asyncio.run(flow.async_step_user({CONF_API_KEY: "meter-b-key-12345"}))
    assert res_b["type"] == "create_entry"
    assert flow.unique_id == uid_b

    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=json.dumps(nested_a).encode("utf-8"))]
    )
    with pytest.raises(AbortFlow) as dup_exc:
        asyncio.run(flow.async_step_user({CONF_API_KEY: "meter-a-dup-key"}))
    assert dup_exc.value.reason == "already_configured"

    # Reauth with nested maaler.maalepunkt rejects mismatch and accepts match.
    flow._reauth_entry = entry_a
    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=json.dumps(nested_b).encode("utf-8"))]
    )
    with pytest.raises(AbortFlow) as mismatch_exc:
        asyncio.run(flow.async_step_reauth_confirm({CONF_API_KEY: "meter-b-key-999"}))
    assert mismatch_exc.value.reason == "wrong_account"
    assert entry_a.data[CONF_API_KEY] == "meter-a-key-12345"

    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=json.dumps(nested_a).encode("utf-8"))]
    )
    res_reauth = asyncio.run(
        flow.async_step_reauth_confirm({CONF_API_KEY: "meter-a-key-new"})
    )
    assert res_reauth["type"] == "abort"
    assert res_reauth["reason"] == "reauth_successful"
    assert entry_a.data[CONF_API_KEY] == "meter-a-key-new"

    # Ingestion strips maaler.maalepunkt while preserving non-sensitive maaler metadata.
    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=json.dumps(nested_a).encode("utf-8"))]
    )
    hass = conftest.FakeHass()
    coordinator = SimpelstromDataUpdateCoordinator(hass, entry_a)
    data = asyncio.run(coordinator._async_update_data())
    coordinator.data = data
    assert data["maaler"] == {"netselskab": "Radius"}
    assert not _has_sensitive_key(data)
    for desc in SENSOR_DESCRIPTIONS:
        sensor = SimpelstromSensor(coordinator, entry_a, desc)
        assert not _has_sensitive_key(sensor.extra_state_attributes)


def test_elpris_nu_timer_lookup_dst_tick_and_nu_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Elpris nu reads the matching local hour in timer and falls back to nu."""
    cph = ZoneInfo("Europe/Copenhagen")
    conftest.CLOCK.set_tz("Europe/Copenhagen")

    parse_calls = 0
    real_parse = coord_mod._parse_hourly_entries

    def _counting_parse(data: Any) -> list[coord_mod.HourlyEntry]:
        nonlocal parse_calls
        parse_calls += 1
        return real_parse(data)

    monkeypatch.setattr(coord_mod, "_parse_hourly_entries", _counting_parse)

    # DST spring-forward: stale `nu` (9.9) must be overridden by matching timer hour.
    spring_payload = {
        "nu": {"totalInklMoms": 9.9, "spot": 8.0, "nettarif": 1.0, "elafgift": 0.9},
        "timer": [
            {
                "start": "2026-03-29T00:00:00Z",  # 01:00+01:00
                "totalInklMoms": 1.1,
                "spot": 0.5,
                "nettarif": 0.3,
                "elafgift": 0.3,
            },
            {
                "start": "2026-03-29T01:00:00Z",  # 03:00+02:00
                "totalInklMoms": 3.4,
                "spot": 2.4,
                "nettarif": 0.6,
                "elafgift": 0.4,
            },
        ],
    }
    conftest.ACTIVE_SESSION = conftest.FakeClientSession(
        [conftest.FakeResponse(200, body=json.dumps(spring_payload).encode("utf-8"))]
    )
    hass = conftest.FakeHass()
    entry = conftest.FakeConfigEntry(data={CONF_API_KEY: "valid-alpha-key-12345"})
    conftest.CLOCK.set_now(datetime(2026, 3, 29, 0, 45, tzinfo=UTC).astimezone(cph))

    assert asyncio.run(async_setup_entry(hass, entry)) is True
    coordinator = entry.runtime_data
    sensors = {
        desc.key: SimpelstromSensor(coordinator, entry, desc)
        for desc in SENSOR_DESCRIPTIONS
    }

    # All 11 sensors share a single parse call when pinned.
    parse_calls = 0
    with coordinator.pin_hour_start():
        for sensor in sensors.values():
            _ = sensor.native_value
            _ = sensor.extra_state_attributes
    assert parse_calls == 1
    assert sensors["elpris_nu"].native_value == 1.1
    assert sensors["spotpris_nu"].native_value == 0.5
    assert sensors["nettarif_nu"].native_value == 0.3
    assert sensors["elafgift_nu"].native_value == 0.3
    assert sensors["prisniveau"].native_value == "low"
    assert sensors["elpris_nu"].extra_state_attributes["totalInklMoms"] == 1.1

    # Advance across spring-forward to 03:00:01+02:00 via hourly tick (0 HTTP calls).
    tick = hass.time_listeners[0]
    calls_before_tick = len(conftest.ACTIVE_SESSION.calls)
    conftest.CLOCK.set_now(datetime(2026, 3, 29, 1, 0, 1, tzinfo=UTC).astimezone(cph))
    sensors["elpris_nu"].written_states.clear()
    tick["action"](conftest.CLOCK.current)
    assert len(conftest.ACTIVE_SESSION.calls) == calls_before_tick
    assert sensors["elpris_nu"].written_states[-1][0] == 3.4
    assert sensors["elpris_nu"].written_states[-1][1]["spot"] == 2.4
    assert sensors["prisniveau"].native_value == "high"

    # DST fall-back: repeated 02:00 hour (fold=0 +02:00 vs fold=1 +01:00).
    fall_payload = {
        "nu": {"totalInklMoms": 9.9, "spot": 8.0},
        "timer": [
            {"start": "2026-10-25T00:00:00Z", "totalInklMoms": 5.0, "spot": 4.0},
            {"start": "2026-10-25T01:00:00Z", "totalInklMoms": 1.0, "spot": 0.5},
        ],
    }
    coordinator.async_set_updated_data(fall_payload)

    conftest.CLOCK.set_now(datetime(2026, 10, 25, 0, 15, tzinfo=UTC).astimezone(cph))
    assert sensors["elpris_nu"].native_value == 5.0
    assert sensors["spotpris_nu"].native_value == 4.0
    assert sensors["prisniveau"].native_value == "high"

    conftest.CLOCK.set_now(datetime(2026, 10, 25, 1, 15, tzinfo=UTC).astimezone(cph))
    assert sensors["elpris_nu"].native_value == 1.0
    assert sensors["spotpris_nu"].native_value == 0.5
    assert sensors["prisniveau"].native_value == "low"

    # Atomic pin prevents mismatch when clock crosses midnight mid-write.
    midnight_payload = {
        "nu": {"totalInklMoms": 9.9},
        "timer": [
            {"start": "2026-06-15T23:00:00+02:00", "totalInklMoms": 4.0, "spot": 3.0},
            {"start": "2026-06-16T00:00:00+02:00", "totalInklMoms": 1.5, "spot": 0.8},
        ],
    }
    coordinator.async_set_updated_data(midnight_payload)
    conftest.CLOCK.set_now(datetime(2026, 6, 15, 23, 59, 59, tzinfo=cph))
    conftest.CLOCK.on_now = lambda: conftest.CLOCK.set_now(
        datetime(2026, 6, 16, 0, 0, 1, tzinfo=cph)
    )
    sensors["elpris_nu"].written_states.clear()
    sensors["elpris_nu"].async_write_ha_state()
    val, attrs = sensors["elpris_nu"].written_states[-1]
    assert val == 4.0
    assert attrs is not None
    assert attrs["spot"] == 3.0

    # Fallback to `nu` when no matching hour exists in `timer` or timer is empty.
    for fallback_timer in (
        [{"start": "2026-06-16T05:00:00+02:00", "totalInklMoms": 7.7}],
        [],
    ):
        coordinator.async_set_updated_data(
            {
                "nu": {
                    "totalInklMoms": 2.5,
                    "spot": 1.4,
                    "nettarif": 0.6,
                    "elafgift": 0.5,
                },
                "timer": fallback_timer,
            }
        )
        conftest.CLOCK.set_now(datetime(2026, 6, 16, 0, 10, tzinfo=cph))
        assert sensors["elpris_nu"].native_value == 2.5
        assert sensors["spotpris_nu"].native_value == 1.4
        assert sensors["nettarif_nu"].native_value == 0.6
        assert sensors["elafgift_nu"].native_value == 0.5
        assert sensors["prisniveau"].native_value == "mid"
        assert sensors["elpris_nu"].extra_state_attributes == {
            "totalInklMoms": 2.5,
            "spot": 1.4,
            "nettarif": 0.6,
            "elafgift": 0.5,
        }

    assert asyncio.run(async_unload_entry(hass, entry)) is True
    entry.unload()

