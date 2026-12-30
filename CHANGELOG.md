# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.2] - 2026-12-30

### Fixed
- Extracted `maalepunkt` from nested `payload["maaler"]["maalepunkt"]` first (falling back to top-level `maalepunkt`, then `DOMAIN`) in `config_flow.py` (`_extract_maalepunkt` / `_build_unique_id`) so multiple meters receive distinct hashed `unique_id`s and reauthentication `wrong_account` checks work per meter while recursive sanitization continues stripping `maaler.maalepunkt` from `coordinator.data` and entity attributes.
- Updated current-hour sensors (`elpris_nu`, `spotpris_nu`, `nettarif_nu`, `elafgift_nu`, `prisniveau`, and `elpris_nu` breakdown attributes) to look up the matching current local hour in `timer` via `SimpelstromDataUpdateCoordinator.get_current_hour_entry()` (DST/PEP 495 safe via UTC-instant comparison, updating immediately on `:00:01` ticks with 0 extra HTTP requests), falling back to `nu` only when no matching hour exists in `timer`.

### Added
- Added pytest coverage in `tests/test_edge_cases.py` for nested `maaler.maalepunkt` priority/fallback, multi-meter setup/reauth, recursive sanitization of `maaler.maalepunkt`, and timer-backed `elpris_nu` lookup across DST spring/fall, `:00:01` ticks, midnight atomic pinning, and `nu` fallback.

## [0.2.1] - 2026-12-30

### Added
- Offline stdlib-only `pytest` edge-case test suite (`tests/conftest.py`, `tests/test_edge_cases.py`) covering invalid/non-ASCII `X-Fornyet-Token` handling and log redaction, reauth `wrong_account` mismatch and `DOMAIN` fallback, HTTP `302`/`204`, HTTP `429` clamped/invalid `Retry-After`, oversized response bodies, mixed corrupt `timer` / missing `api_key`, and `Europe/Copenhagen` DST spring/fall + midnight/`:00:00` atomic consistency + unload listener cleanup.
- Minimum Home Assistant version (`"homeassistant": "2024.12.0"`) in `hacs.json`.
- English and Danish `config.abort.wrong_account` translations for reauthentication account/meter mismatches.
- Hourly `:00:01` time-change listener (`async_track_time_change`) registered via `entry.async_on_unload` to refresh derived sensors at hour/midnight boundaries with zero extra HTTP requests.

### Changed
- Cached parsed hourly `(local_dt, price, item)` entries on `SimpelstromDataUpdateCoordinator` keyed by `(data_version, (tz_key, utcoffset), hour_start)` with re-entrant `pin_hour_start()` across listener refreshes and entity state writes, plus UTC-instant comparisons for DST fall-back repeated hours.
- Shared `parse_finite_float` helper across `coordinator.py`, `config_flow.py`, and `sensor.py`; wrapped >88-char lines and annotated `HEADER_RENEWED_TOKEN` with `# noqa: S105`.
- Updated `README.md` with the Home Assistant `2024.12.0` minimum requirement and reauthentication meter/account mismatch guidance.

### Security
- Enforced strict printable non-whitespace ASCII and max-length (`4096`) validation on API keys and `X-Fornyet-Token` headers; invalid renewed tokens are ignored with a redacted warning without overwriting the stored key, and unexpected config/reauth errors log only the exception class name (never headers or tokens).
- Verified reauthentication `unique_id` against the existing entry and abort with `wrong_account` on meter/account mismatch (preserving compatibility with legacy `DOMAIN`-fallback entries).
- Disabled HTTP redirects (`allow_redirects=False`), required HTTP `200` after `401`/`403`/`429`, clamped positive numeric `Retry-After` headers to `3600` seconds on `429`, enforced a `512 KiB` response byte cap, added recursion depth bounds and non-finite float scrubbing to sanitization, filtered corrupt `timer` entries / out-of-range hours at ingestion, and raised `ConfigEntryAuthFailed` instead of `KeyError` when `api_key` is missing or invalid.

## [0.2.0] - 2026-12-29

### Added
- Five derived sensor entities reusing the single 15-minute `DataUpdateCoordinator` poll (0 extra HTTP calls):
  - `sensor.simpelstrom_laveste_pris_i_dag` (lowest remaining `totalInklMoms` today with earliest-hour tie-break)
  - `sensor.simpelstrom_hoejeste_pris_i_dag` (highest remaining `totalInklMoms` today with earliest-hour tie-break)
  - `sensor.simpelstrom_laveste_pris_i_morgen` (lowest `totalInklMoms` tomorrow, `unknown` until published)
  - `sensor.simpelstrom_hoejeste_pris_i_morgen` (highest `totalInklMoms` tomorrow, `unknown` until published)
  - `sensor.simpelstrom_prisniveau` (`enum`: `low`, `mid`, `high`, returning `unknown` if price is missing or `low >= high`)
- `SimpelstromOptionsFlow` (`OptionsFlow` without reload) for configuring low/high price thresholds (`2.0` / `3.0` kr/kWh defaults, `0.0`–`20.0`, step `0.05`) with `low < high` validation that preserves entered values on error.
- Update listener (`_async_options_updated`) notifying entity listeners immediately when options change without extra HTTP requests or reacting to `entry.data`-only `X-Fornyet-Token` rotations.
- English and Danish translations for `options.step.init`, `options.error.invalid_thresholds`, the five new sensor names, and `prisniveau.state` (`low`/`mid`/`high`).

### Changed
- Updated timestamp parsing in `sensor.py` to prioritize `start` and support `tid` (`("start", "tid", "tidspunkt", "fra", "timestamp", "time", "datetime")`), replaced deprecated `dt_util.DEFAULT_TIME_ZONE` with `dt_util.get_default_time_zone()`, and normalized all hour/day comparisons to Home Assistant's local timezone via `dt_util.as_local`.
- Added `tid` (`HH:MM`) attribute alongside `tidspunkt` on `sensor.simpelstrom_billigste_tidspunkt`.
- Updated `SimpelstromSensorEntityDescription` callbacks to receive `(data, options)` from `entry.options`.
- Updated `README.md` with all 11 sensors, `OptionsFlow` threshold instructions, local timezone handling, and recursive sanitization details.

### Security
- Replaced shallow attribute filtering with recursive `sanitize_value` / `sanitize_mapping` in `coordinator.py` to strip nested keys matching `maalepunkt`, `målepunkt`, `meteringpoint`, `meterid`, `token`, `apikey`, `authorization`, `bearer`, `secret`, or `password`.
- Kept `async_fetch_prices` returning raw `(payload, renewed_token)` strictly for SHA-256 `unique_id` hashing in `config_flow.py`, while `coordinator.data` stores only the sanitized payload.

## [0.1.1] - 2026-12-28

### Changed
- Revised `README.md` for improved clarity and structure (added unofficial integration disclaimer, refined API key security notes, installation steps, and Energy Dashboard guidance).
- Published official GitHub Releases so HACS and Home Assistant Marketplace track semantic versions instead of commit hashes.

## [0.1.0] - 2026-12-28

### Added
- Initial HACS- and Home Assistant Marketplace-compatible `simpelstrom` custom integration.
- UI-only config flow (`ConfigEntry`) with masked API key input, automatic stripping of accidental leading `Bearer ` prefixes, live API validation, and duplicate prevention via hashed `maalepunkt` unique ID.
- Reauthentication flow triggered automatically via `ConfigEntryAuthFailed` on HTTP `401`/`403` responses.
- `DataUpdateCoordinator` using Home Assistant's shared `aiohttp` session with a 15-minute polling interval respecting the `120` requests / `900` seconds API rate limit.
- Silent automatic token rotation via the `X-Fornyet-Token` response header, persisted back to the `ConfigEntry` without logging token values.
- Six sensor entities with `has_entity_name = True` and clean ASCII entity IDs:
  - `sensor.simpelstrom_elpris_nu` (Energy Dashboard compatible `kr/kWh` measurement)
  - `sensor.simpelstrom_spotpris_nu`
  - `sensor.simpelstrom_nettarif_nu`
  - `sensor.simpelstrom_elafgift_nu`
  - `sensor.simpelstrom_billigste_tidspunkt` (timestamp of cheapest upcoming hour with price attributes)
  - `sensor.simpelstrom_elpris_timer` (count of hours with full sanitized `timer` array attribute)
- English (`translations/en.json`) and Danish (`translations/da.json`) translations.
- MIT license, `.gitignore`, `hacs.json`, and English `README.md` with Energy Dashboard + Eloverblik setup instructions.
