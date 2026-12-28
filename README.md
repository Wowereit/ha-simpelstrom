# SimpelStrøm for Home Assistant

A HACS- and Home Assistant Marketplace-compatible custom integration for **SimpelStrøm** (`simpelstrom.dk`). It fetches your personal all-in hourly Danish electricity prices — including spot price, grid tariff (`nettarif`), electricity tax (`elafgift`), and VAT (`moms`) — directly from the SimpelStrøm API.

## Sensors

All entities use clean ASCII entity IDs under the `SimpelStrøm` service device (`has_entity_name = True`).

| Entity ID | Source Field | Unit | State Class | Device Class | Description / Attributes |
| --- | --- | --- | --- | --- | --- |
| `sensor.simpelstrom_elpris_nu` | `nu.totalInklMoms` | `kr/kWh` | `measurement` | — | Current total electricity price incl. VAT (Energy Dashboard compatible). Extra attributes include the price breakdown from `nu` (e.g. `spot`, `nettarif`, `elafgift`). |
| `sensor.simpelstrom_spotpris_nu` | `nu.spot` | `kr/kWh` | `measurement` | — | Current spot price component. |
| `sensor.simpelstrom_nettarif_nu` | `nu.nettarif` | `kr/kWh` | `measurement` | — | Current grid tariff (`nettarif`) component. |
| `sensor.simpelstrom_elafgift_nu` | `nu.elafgift` | `kr/kWh` | `measurement` | — | Current electricity tax (`elafgift`) component. |
| `sensor.simpelstrom_billigste_tidspunkt` | `timer` (min upcoming `totalInklMoms`) | — | — | `timestamp` | Start time of the cheapest upcoming hour. Extra attributes: `pris`, `enhed`, `tidspunkt`, plus `spot`, `nettarif`, and `elafgift` when present. |
| `sensor.simpelstrom_elpris_timer` | `len(timer)` | — | `measurement` | — | Number of available hourly price entries. Full sanitized hourly array exposed in the `timer` attribute for charts and automations. |

## Getting Your API Key

In the SimpelStrøm app:

1. Open **Målere**.
2. Tap **Tekniske oplysninger og flytning**.
3. Tap **Få API-nøgle** and copy the key.

## Security & Privacy

- **UI-only storage**: Your API key is stored exclusively inside Home Assistant's encrypted `ConfigEntry` storage. Do **not** add tokens to `configuration.yaml`.
- **Keep credentials private**: Never share, log, or commit your API key, Bearer token, or meter ID (`maalepunkt`). Any sensitive fields are stripped before attributes are exposed in Home Assistant.
- **Automatic token rotation**: Every API response is inspected for the `X-Fornyet-Token` header. When a renewed token is issued, the integration silently persists it back into the `ConfigEntry` via `async_update_entry` without logging the token value in plain text.
- **Safe logging**: Request headers, Bearer tokens, and raw API payloads are never written to logs.

## Installation

### HACS / Home Assistant Marketplace (Recommended)

1. Open **Marketplace** (Home Assistant 2026.11+) or **HACS** (earlier versions).
2. Add a custom repository:
   - **Repository**: `https://github.com/Wowereit/ha-simpelstrom`
   - **Category**: `Integration`
3. Search for **SimpelStrøm**, download it, and restart Home Assistant.

### Manual Installation

1. Copy the `custom_components/simpelstrom/` folder into your Home Assistant `<config>/custom_components/simpelstrom/` directory.
2. Restart Home Assistant.

## Configuration

1. Go to **Settings → Devices & services → Add integration**.
2. Search for **SimpelStrøm**.
3. Paste your API key and submit.
   - If you accidentally include a leading `Bearer ` prefix when pasting, it is stripped automatically.
4. The integration validates your key against `https://api.simpelstrom.dk/api/v1/pris` before saving.

If your token ever expires or is revoked (`HTTP 401`/`403`), Home Assistant will prompt you to reauthenticate directly from **Settings → Devices & services** without deleting your history or entity settings.

## Data Updates & Next-Day Prices

- The integration polls `https://api.simpelstrom.dk/api/v1/pris` every **15 minutes**, staying well within the API rate limit of **120 requests per 900 seconds**.
- Next-day Danish electricity prices normally arrive around **13:00** (CET/CEST). Until they are published, `timer` reflects only the remaining hours currently available.

## Energy Dashboard Setup (Alongside Eloverblik)

You can pair SimpelStrøm prices with your **Eloverblik** consumption data in Home Assistant's Energy Dashboard:

1. Ensure your Home Assistant currency is set to **DKK** under **Settings → System → General**.
2. Go to **Settings → Dashboards → Energy**.
3. Under **Electricity grid → Grid consumption**, add or edit your Eloverblik consumption source (`kWh`).
4. For cost tracking, choose **Use an entity with current price** and select **`sensor.simpelstrom_elpris_nu`**.
5. Save your settings. Home Assistant will calculate electricity costs using the all-in `kr/kWh` price from SimpelStrøm.

> **Note**: `sensor.simpelstrom_elpris_nu` intentionally omits `device_class: monetary` so it can carry `state_class: measurement` and unit `kr/kWh` cleanly, which is required for Energy Dashboard compatibility.

## License

This project is licensed under the MIT License — see [LICENSE](LICENSE) for details.