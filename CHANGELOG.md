# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
