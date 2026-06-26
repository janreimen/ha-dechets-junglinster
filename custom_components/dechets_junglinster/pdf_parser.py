"""
PDF parser for the Junglinster commune waste collection calendar.

Table structure per month (from pdfplumber):
  Row 0:  [MONTH_NAME, None, None, None]
  Row N:  [day_int_str, weekday_abbr, col2, col3]

All matching is done on ASCII-normalised strings to survive encoding
differences between pdfplumber versions and platforms.
"""

from __future__ import annotations

import logging
import re
import tempfile
import unicodedata
from datetime import date
from pathlib import Path
from typing import NamedTuple

import requests

_LOGGER = logging.getLogger(__name__)

MONTHS_FR: dict[str, int] = {
    "JANVIER": 1, "FEVRIER": 2, "FEVRIER": 2, "MARS": 3,
    "AVRIL": 4, "MAI": 5, "JUIN": 6,
    "JUILLET": 7, "AOUT": 8, "SEPTEMBRE": 9,
    "OCTOBRE": 10, "NOVEMBRE": 11, "DECEMBRE": 12,
}


class CollectionEvent(NamedTuple):
    collection_date: date
    collection_type: str


def _ascii(text: str) -> str:
    """Strip accents, lower-case — encoding-proof comparison."""
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.lower())
        if not unicodedata.combining(c)
    )


def _resolve_cells(col2, col3) -> list[str]:
    """
    Map raw pdfplumber cell values to canonical collection type names.
    Handles the split-cell case where one value is broken across two columns.
    """
    c2 = (col2 or "").strip()
    c3 = (col3 or "").strip()

    if not c2 and not c3:
        return []

    a2 = _ascii(c2)
    a3 = _ascii(c3)

    # Split-cell: "Poubelle bi" + "o Valorlux" (pdfplumber breaks mid-word)
    if "poubelle bi" in a2 and a3.startswith("o "):
        return ["Biodechets", "Valorlux"]
    # Fallback combined check
    combined = a2 + a3
    if "poubelle bio" in combined and "valorlux" in combined:
        return ["Biodechets", "Valorlux"]

    results: list[str] = []
    for av in [a2, a3]:
        if not av:
            continue
        if av == "poubelle bio":
            results.append("Biodechets")
        elif av == "poubelle":
            results.append("Ordures menageres")
        elif av == "valorlux":
            results.append("Valorlux")
        elif av == "papier":
            results.append("Papier")
        elif av == "verre":
            results.append("Verre")
        elif "vieux" in av or "vetements" in av:
            results.append("Vieux vetements")
        else:
            _LOGGER.warning("Unknown cell value: %r (ascii: %r)", c2 if av == a2 else c3, av)
            results.append(c2 if av == a2 else c3)

    return results


def _parse_month_table(table: list[list], year: int) -> list[CollectionEvent]:
    """Parse one month table. Row 0 is the month header."""
    if not table:
        return []

    month_num: int | None = None
    for cell in table[0]:
        if cell:
            key = _ascii(str(cell).strip())
            # Match against ASCII-normalised month names
            for mname, mnum in MONTHS_FR.items():
                if _ascii(mname) == key:
                    month_num = mnum
                    break
        if month_num:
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
