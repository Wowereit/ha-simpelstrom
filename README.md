# SimpelStrøm for Home Assistant

<img src="assets/logo.png" alt="SimpelStrøm logo" width="96" />

> **Disclaimer:** This is an **unofficial** Home Assistant custom integration for [SimpelStrøm](https://simpelstrom.dk) and is not affiliated with, endorsed by, or supported by SimpelStrøm.

Fetch hourly electricity prices from `api.simpelstrom.dk` including spot price, supplier markup, grid tariff, electricity tax, and VAT, using only your API key in the Home Assistant UI.

> **Note:** This integration only fetches electricity prices (`/api/v1/pris`). For Energy Dashboard grid consumption (`kWh`), pair it with **Eloverblik** or a local meter integration.

---

## Security & API Key Storage

* **UI-only storage:** Your API key is stored in Home Assistant's `ConfigEntry` (`.storage`), never in `configuration.yaml` or repository files.
* **Never share secrets:** Do not post your API key or metering point ID (`maalepunkt`) in issues, screenshots, or commits.
* **Automatic token rotation:** If the API returns an `X-Fornyet-Token` header, the integration updates the stored `ConfigEntry` automatically without logging the token value. Invalid `X-Fornyet-Token` headers are safely ignored without overwriting the stored key.
* **Reauthentication account check:** During reauthentication, the integration verifies the hashed `maalepunkt` (`unique_id`) and aborts with `wrong_account` if the entered key belongs to a different meter/account (preserving compatibility with legacy `simpelstrom`-fallback entries).
* **Recursive sanitization:** Before data is stored in the coordinator or exposed as entity attributes, nested mappings and lists are recursively scrubbed of sensitive keys (including `maalepunkt`, `målepunkt`, `metering_point`, `meter_id`, `token`, `api_key`, `authorization`, `bearer`, `secret`, and `password`). The raw `maalepunkt` value is only ever SHA-256 hashed in memory during initial setup to generate a privacy-preserving `unique_id`.

---

## How to Get Your API Key in the SimpelStrøm App

1. Open **Målere** in the SimpelStrøm app.
2. Expand **Tekniske oplysninger og flytning**.
3. Tap **Få API-nøgle** and copy the key (any accidental leading `Bearer ` prefix is stripped automatically when pasting into Home Assistant).

---

## Installation

> **Requirement:** Requires Home Assistant `2024.12.0` or newer.

### Via HACS (recommended)
1. Open **HACS** in Home Assistant.
2. Go to **Integrations** -> menu (**...**) -> **Custom repositories**.
3. Add `https://github.com/Wowereit/ha-simpelstrom` with category **Integration**.
4. Search for **SimpelStrøm**, download it, and restart Home Assistant.

### Manual installation
1. Copy `custom_components/simpelstrom` into `/config/custom_components/simpelstrom` on your Home Assistant instance.
2. Restart Home Assistant.

---

## Setup, Options & Energy Dashboard

1. Go to **Settings -> Devices & services -> + Add integration** and select **SimpelStrøm**.
2. Paste your API key and submit.
3. The integration polls `/api/v1/pris` every **15 minutes** (respecting the `120` requests per `900` seconds API limit). Next-day hourly prices typically appear after **~13:00** (local Danish time).
4. *(Optional)* Configure price level thresholds via **Settings -> Devices & services -> SimpelStrøm -> Configure**:
   - **Low price threshold** (default: `2.0` kr/kWh)
   - **High price threshold** (default: `3.0` kr/kWh)
   - Updating thresholds notifies sensor entities immediately with **0 extra HTTP requests** (no integration reload).
   - Updates to `entry.data` alone (such as silent `X-Fornyet-Token` rotation) are ignored by the options listener.
5. In **Settings -> Dashboards -> Energy**, select your `kWh` grid consumption entity and use `sensor.simpelstrom_elpris_nu` for current price tracking (with Home Assistant currency set to `DKK`).

---

## Sensors

All 11 sensors use `has_entity_name = True` with clean ASCII `suggested_object_id`s derived from a single 15-minute coordinator poll. Daily and tomorrow boundaries are evaluated in Home Assistant's local timezone (normalizing parsed timestamps with `start` prioritized over `tid`, including `tidspunkt`, `fra`, `timestamp`, `time`, `datetime`, and `dato` + `time`/`hour` fallbacks, so UTC midnight rollovers map cleanly to local tomorrow).

| Entity ID | Description | Unit | Attributes |
| --- | --- | --- | --- |
| `sensor.simpelstrom_elpris_nu` | Current total price incl. VAT (`state_class: measurement`) | `kr/kWh` | Sanitized `nu` breakdown (`spot`, `nettarif`, `elafgift`, etc.) |
| `sensor.simpelstrom_spotpris_nu` | Current spot price | `kr/kWh` | — |
| `sensor.simpelstrom_nettarif_nu` | Current grid tariff | `kr/kWh` | — |
| `sensor.simpelstrom_elafgift_nu` | Current electricity tax | `kr/kWh` | — |
| `sensor.simpelstrom_billigste_tidspunkt` | Cheapest upcoming hour (`device_class: timestamp`) | — | `pris`, `enhed`, `tidspunkt` (ISO), `tid` (`HH:MM`), plus optional `spot`, `nettarif`, `elafgift` |
| `sensor.simpelstrom_elpris_timer` | Number of available hours (`state_class: measurement`) | — | `timer` (recursively sanitized list) |
| `sensor.simpelstrom_laveste_pris_i_dag` | Lowest remaining price today (earliest-hour tie-break, `measurement`) | `kr/kWh` | `tidspunkt` (ISO), `tid` (`HH:MM`), plus optional `spot`, `nettarif`, `elafgift` |
| `sensor.simpelstrom_hoejeste_pris_i_dag` | Highest remaining price today (earliest-hour tie-break, `measurement`) | `kr/kWh` | `tidspunkt` (ISO), `tid` (`HH:MM`), plus optional `spot`, `nettarif`, `elafgift` |
| `sensor.simpelstrom_laveste_pris_i_morgen` | Lowest price tomorrow (`unknown` until published, `measurement`) | `kr/kWh` | `tidspunkt` (ISO), `tid` (`HH:MM`), plus optional `spot`, `nettarif`, `elafgift` |
| `sensor.simpelstrom_hoejeste_pris_i_morgen` | Highest price tomorrow (`unknown` until published, `measurement`) | `kr/kWh` | `tidspunkt` (ISO), `tid` (`HH:MM`), plus optional `spot`, `nettarif`, `elafgift` |
| `sensor.simpelstrom_prisniveau` | Price level enum (`low`, `mid`, `high`; `unknown` if price missing or `low >= high`) | — | `lav_graense`, `hoej_graense`, `enhed`, and `pris` when available |

---

## License

MIT License
