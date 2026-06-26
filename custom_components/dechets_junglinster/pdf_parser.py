"""
PDF parser for the Junglinster commune waste collection calendar.

Table structure per month (from pdfplumber):
  Row 0:  [MONTH_NAME, None, None, None]
  Row N:  [day_int_str, weekday_abbr, col2, col3]

Known col2/col3 combinations:
  'Poubelle',    None/''       → Ordures ménagères
  'Poubelle bio',None/''       → Biodéchets
  'Valorlux',    None/''       → Valorlux
  'Papier',      'Verre'       → Papier  +  Verre  (two events)
  'Poubelle bi', 'o Valorlux'  → split cell → Biodéchets  +  Valorlux
  'Vieux vêtements', None/''   → Vieux vêtements
  '',            None/''       → no collection
"""

from __future__ import annotations

import logging
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import NamedTuple

import requests

_LOGGER = logging.getLogger(__name__)

MONTHS_FR: dict[str, int] = {
    "JANVIER": 1, "FEVRIER": 2, "FÉVRIER": 2, "MARS": 3,
    "AVRIL": 4, "MAI": 5, "JUIN": 6,
    "JUILLET": 7, "AOÛT": 8, "AOUT": 8, "SEPTEMBRE": 9,
    "OCTOBRE": 10, "NOVEMBRE": 11, "DECEMBRE": 12, "DÉCEMBRE": 12,
}


class CollectionEvent(NamedTuple):
    collection_date: date
    collection_type: str


def _resolve_cells(col2: str | None, col3: str | None) -> list[str]:
    """
    Return canonical collection type name(s) for a table row's value cells.
    Must handle the split-cell case before trying individual cell matching.
    """
    c2 = (col2 or "").strip()
    c3 = (col3 or "").strip()

    if not c2 and not c3:
        return []

    # --- Split-cell detection: pdfplumber broke one logical cell into two ---
    # "Poubelle bi" + "o Valorlux"  →  "Poubelle bio" + "Valorlux"
    combined = c2 + c3  # no space — the split is mid-word
    combined_lower = combined.lower()
    if "poubellbio" in combined_lower.replace(" ", "") or \
       ("poubelle bi" in c2.lower() and c3.lower().startswith("o ")):
        return ["Biodéchets", "Valorlux"]

    # --- Normal single-cell values ---
    results: list[str] = []
    for val in [c2, c3]:
        v = val.lower()
        if not v:
            continue
        if v == "poubelle bio":
            results.append("Biodéchets")
        elif v == "poubelle":
            results.append("Ordures ménagères")
        elif v == "valorlux":
            results.append("Valorlux")
        elif v == "papier":
            results.append("Papier")
        elif v == "verre":
            results.append("Verre")
        elif "vieux" in v or "vêtements" in v or "vetements" in v:
            results.append("Vieux vêtements")
        else:
            _LOGGER.warning("Unknown collection type: %r", val)
            results.append(val)

    return results


def _parse_month_table(table: list[list], year: int) -> list[CollectionEvent]:
    """Parse one month table. Row 0 is the month header."""
    if not table:
        return []

    # Identify month from header row
    month_num: int | None = None
    for cell in table[0]:
        if cell:
            key = str(cell).strip().upper()
            if key in MONTHS_FR:
                month_num = MONTHS_FR[key]
                break

    if month_num is None:
        _LOGGER.warning("No month header found in: %s", table[0])
        return []

    events: list[CollectionEvent] = []
    for row in table[1:]:
        if not row:
            continue
        day_str = str(row[0] or "").strip()
        if not day_str.isdigit():
            continue
        day = int(day_str)
        col2 = row[2] if len(row) > 2 else ""
        col3 = row[3] if len(row) > 3 else ""

        for ctype in _resolve_cells(col2, col3):
            try:
                events.append(CollectionEvent(date(year, month_num, day), ctype))
            except ValueError:
                _LOGGER.warning("Invalid date %d-%02d-%02d", year, month_num, day)

    return events


def download_pdf(url: str, timeout: int = 30) -> Path:
    _LOGGER.debug("Downloading PDF from %s", url)
    resp = requests.get(url, timeout=timeout, headers={"User-Agent": "ha-dechets-junglinster/1.0"})
    resp.raise_for_status()
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
    tmp.write(resp.content)
    tmp.flush()
    tmp.close()
    return Path(tmp.name)


def parse_calendar_pdf(pdf_path: Path, year: int | None = None) -> list[CollectionEvent]:
    import pdfplumber

    if year is None:
        m = re.search(r"(20\d{2})", pdf_path.name)
        year = int(m.group(1)) if m else 2026

    _LOGGER.info("Parsing %s for year %d", pdf_path, year)
    events: list[CollectionEvent] = []

    with pdfplumber.open(str(pdf_path)) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables():
                events.extend(_parse_month_table(table, year))

    seen: set[tuple] = set()
    unique: list[CollectionEvent] = []
    for ev in sorted(events, key=lambda e: (e.collection_date, e.collection_type)):
        key = (ev.collection_date, ev.collection_type)
        if key not in seen:
            seen.add(key)
            unique.append(ev)

    _LOGGER.info("Parsed %d unique events", len(unique))
    return unique

