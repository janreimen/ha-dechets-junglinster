# ha-dechets-junglinster

Home Assistant custom integration that downloads the annual Junglinster commune
waste collection PDF calendar, parses it, and provisions an `.ics` file
compatible with [`homeassistant-ical-sensor`](https://github.com/tylercrumpton/homeassistant-ical-sensor).

---

## Features

- Parses the official Junglinster PDF calendar (table- and text-based layouts)
- Generates a standards-compliant `.ics` file (RFC 5545, all-day events)
- PDF URL is a **config parameter** — update it each year without touching code
- Automatic periodic refresh (configurable interval, default 24 h)
- `dechets_junglinster.refresh` service for manual re-parse
- HA config flow (GUI setup via **Settings → Integrations**)
- Standalone CLI tool for debugging outside HA

---

## Installation

### Via HACS (recommended)

1. Add this repo as a **Custom Repository** in HACS (type: Integration).
2. Install **Déchets Junglinster**.
3. Restart Home Assistant.

### Manual

```bash
cp -r custom_components/dechets_junglinster \
      /config/custom_components/dechets_junglinster
```

Restart Home Assistant.

---

## Configuration

1. **Settings → Integrations → Add Integration → Déchets Junglinster**
2. Enter the PDF URL (pre-filled with 2026 default):
   ```
   https://www.junglinster.lu/media/79fc5d2f-cf05-466d-93c8-41cbfb10234b/calendrier-des-collectes-de-dechets-2026.pdf
   ```
3. Set refresh interval (hours). Default: 24.

On first setup (and every refresh interval), the integration:
- Downloads the PDF
- Parses all collection events
- Writes `/config/www/dechets_junglinster.ics`

### Updating the URL each year

Go to **Settings → Integrations → Déchets Junglinster → Configure** and paste
the new year's URL. The new calendar is fetched immediately.

---

## ical_sensor setup

Install [`homeassistant-ical-sensor`](https://github.com/tylercrumpton/homeassistant-ical-sensor)
(available via HACS), then add to `configuration.yaml`:

```yaml
# configuration.yaml
ical_sensor:
  - name: "Déchets Junglinster"
    url: "http://localhost:8123/local/dechets_junglinster.ics"
    days: 7         # look-ahead window in days
    # prefix: "dechets_"   # optional sensor name prefix
```

This creates sensors like `sensor.ical_dechets_junglinster_*` with attributes:
- `summary`: collection type name (e.g. `Ordures ménagères`)
- `start`: date
- `end`: date

### Lovelace card example

```yaml
type: entities
title: Collecte des déchets
entities:
  - entity: sensor.ical_dechets_junglinster_0
    name: Prochaine collecte
  - entity: sensor.ical_dechets_junglinster_1
  - entity: sensor.ical_dechets_junglinster_2
```

---

## Collection types

| Type              | Couleur  | Description                         |
|-------------------|----------|-------------------------------------|
| Ordures ménagères | Gris     | Résidus / poubelle grise            |
| PMC               | Bleu     | Plastiques, Métaux, Cartons boisson |
| Papier/Carton     | Orange   | Papiers et cartons                  |
| Verre             | Vert     | Verre ménager                       |
| Encombrants       | Violet   | Gros encombrants                    |
| Biodéchets        | Vert cl. | Déchets organiques                  |
| Déchets verts     | Vert fon.| Tonte, élagage                      |
| Déchetterie mobile| Orange f.| Collecte mobile                     |
| Textiles          | Rose     | Vêtements et textiles               |

---

## Standalone CLI (debugging)

Useful to validate parsing on `rasp4DMZ` or any machine with Python 3.10+.

```bash
# Install deps
pip install pdfplumber requests

# Parse and preview
python parse_calendar.py --url "https://www.junglinster.lu/.../calendrier-2026.pdf"

# Debug: dump raw page text + table structure
python parse_calendar.py --url "..." --debug

# Parse local file and write ICS
python parse_calendar.py --file calendrier.pdf --output /config/www/dechets_junglinster.ics

# ARM64 / aarch64 (rasp4DMZ) — pdfplumber wheels are available for arm64
pip install --break-system-packages pdfplumber requests
```

---

## Architecture

```
custom_components/dechets_junglinster/
├── __init__.py        # HA setup, DataUpdateCoordinator, service registration
├── config_flow.py     # GUI config + options flow
├── const.py           # Domain, config keys, defaults
├── pdf_parser.py      # PDF download + pdfplumber table/text extraction
├── ics_builder.py     # CollectionEvent → RFC 5545 .ics string
├── manifest.json      # HA integration manifest
└── translations/
    ├── en.json
    └── fr.json

parse_calendar.py      # Standalone CLI for testing
```

### PDF parsing strategy

1. **Table extraction** (`pdfplumber.extract_tables`): handles the standard
   Junglinster layout (header row = collection types, date column first).
   Two sub-layouts supported:
   - **Layout A**: `| Date | Ordures | PMC | Papier | ... |` with `x` marks
   - **Layout B**: `| Date | Type de collecte |` two-column list

2. **Text fallback**: if no tables are found (e.g. scanned pages), regex-based
   extraction from raw text, anchored to French month headers.

### Updating for a new PDF layout

If the 2027+ PDF uses a different structure, run:
```bash
python parse_calendar.py --debug --url "https://..." 2>&1 | less
```
The raw page text and table dumps will show exactly what pdfplumber sees.
Adjust `_parse_table()` in `pdf_parser.py` accordingly.

---

## Requirements

- Home Assistant 2023.6+
- Python packages (auto-installed via `requirements` in `manifest.json`):
  - `pdfplumber >= 0.10.0`
  - `icalendar >= 5.0.0`
  - `requests >= 2.31.0`
- [`homeassistant-ical-sensor`](https://github.com/tylercrumpton/homeassistant-ical-sensor)
  installed separately

---

## Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `No events found` | Layout changed | Run `--debug`, check `_parse_table()` |
| `PDF unreachable` | New URL | Update via Options flow |
| Duplicate events | Parser double-counting | Report issue with `--debug` output |
| `pdfplumber` import error | Missing dep | `pip install pdfplumber` in HA venv |
| ical_sensor shows nothing | ICS not written | Check `/config/www/dechets_junglinster.ics` exists |

---

## License

MIT
