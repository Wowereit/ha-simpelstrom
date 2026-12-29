# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
