# SimpelStrøm for Home Assistant

> **Disclaimer:** This is an **unofficial** Home Assistant custom integration for [SimpelStrøm](https://simpelstrom.dk) and is not affiliated with, endorsed by, or supported by SimpelStrøm.

Fetch hourly electricity prices from `api.simpelstrom.dk` including spot price, supplier markup, grid tariff, electricity tax, and VAT, using only your API key in the Home Assistant UI.

> **Note:** This integration only fetches electricity prices (`/api/v1/pris`). For Energy Dashboard grid consumption (`kWh`), pair it with **Eloverblik** or a local meter integration.

---

## Security & API Key Storage

* **UI-only storage:** Your API key is stored in Home Assistant's `ConfigEntry` (`.storage`), never in `configuration.yaml` or repository files.
* **Never share secrets:** Do not post your API key or metering point ID (`maalepunkt`) in issues, screenshots, or commits.
* **Automatic token rotation:** If the API returns an `X-Fornyet-Token` header, the integration updates the stored `ConfigEntry` automatically without logging the token value.

---

## How to Get Your API Key in the SimpelStrøm App

1. Open **Målere** in the SimpelStrøm app.
2. Expand **Tekniske oplysninger og flytning**.
3. Tap **Få API-nøgle** and copy the key (do not include `Bearer ` when pasting into Home Assistant).

---

## Installation

### Via HACS (recommended)
1. Open **HACS** in Home Assistant.
2. Go to **Integrations** -> menu (**...**) -> **Custom repositories**.
3. Add `https://github.com/Wowereit/ha-simpelstrom` with category **Integration**.
4. Search for **SimpelStrøm**, download it, and restart Home Assistant.

### Manual installation
1. Copy `custom_components/simpelstrom` into `/config/custom_components/simpelstrom` on your Home Assistant instance.
2. Restart Home Assistant.

---

## Setup & Energy Dashboard

1. Go to **Settings -> Devices & services -> + Add integration** and select **SimpelStrøm**.
2. Paste your API key and submit.
3. Next-day hourly prices typically appear after **~13:00**.
4. In **Settings -> Dashboards -> Energy**, select your `kWh` grid consumption entity and use `sensor.simpelstrom_elpris_nu` for current price tracking (with Home Assistant currency set to `DKK`).

---

## Sensors

| Entity ID | Description | Unit |
| --- | --- | --- |
| `sensor.simpelstrom_elpris_nu` | Current total price incl. VAT (`state_class: measurement`) | `kr/kWh` |
| `sensor.simpelstrom_spotpris_nu` | Current spot price | `kr/kWh` |
| `sensor.simpelstrom_nettarif_nu` | Current grid tariff | `kr/kWh` |
| `sensor.simpelstrom_elafgift_nu` | Current electricity tax | `kr/kWh` |
| `sensor.simpelstrom_billigste_tidspunkt` | Cheapest upcoming hour (`timestamp` + price attributes) | — |
| `sensor.simpelstrom_elpris_timer` | Number of available hours (`timer` list in attributes) | — |

---

## License

MIT License
