"""
PDF parser for the Junglinster commune waste collection calendar.

The annual PDF (calendrier-des-collectes-de-dechets-YYYY.pdf) contains a
table-based layout with one row per collection event. This module handles:
  - Downloading the PDF from a configurable URL
  - Extracting date + waste-type pairs via pdfplumber
  - Normalising French-language collection type names
  - Producing (date, collection_type) tuples consumed by ics_builder
"""

from __future__ import annotations

import logging
import re
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import NamedTuple

import requests

_LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Canonical collection type names (used as VEVENT SUMMARY / sensor friendly ID)
# ---------------------------------------------------------------------------
COLLECTION_TYPES: dict[str, str] = {
    # Ordures ménagères / résidus
    "ordures": "Ordures ménagères",
    "residus": "Ordures ménagères",
    "résidus": "Ordures ménagères",
    "déchets résiduels": "Ordures ménagères",
    "dechets residuels": "Ordures ménagères",
    "ménagères": "Ordures ménagères",
    "menageres": "Ordures ménagères",
    # PMC (Plastiques, Métaux, Cartons à boisson)
    "pmc": "PMC",
    "sac bleu": "PMC",
    "plastiques": "PMC",
    # Papier / Carton
    "papier": "Papier/Carton",
    "carton": "Papier/Carton",
    "papier/carton": "Papier/Carton",
    "papiers": "Papier/Carton",
    "cartons": "Papier/Carton",
    # Verre
    "verre": "Verre",
    # Encombrants
    "encombrants": "Encombrants",
    "bulky": "Encombrants",
    # Bio / Organic
    "bio": "Biodéchets",
    "biodéchets": "Biodéchets",
    "biodeche": "Biodéchets",
    "organiques": "Biodéchets",
    # Déchets verts
    "verts": "Déchets verts",
    "déchets verts": "Déchets verts",
    "vegetation": "Déchets verts",
    # Textiles
    "textiles": "Textiles",
    # Déchetterie / Mobile
    "déchetterie": "Déchetterie mobile",
    "dechetterie": "Déchetterie mobile",
    "mobile": "Déchetterie mobile",
    "déchets spéciaux": "Déchets spéciaux",
    "speciaux": "Déchets spéciaux",
}

# Month name → number (French)
MONTHS_FR: dict[str, int] = {
    "janvier": 1,
    "février": 2,
    "fevrier": 2,
    "mars": 3,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "août": 8,
    "aout": 8,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "décembre": 12,
    "decembre": 12,
}

# ---------------------------------------------------------------------------
# Public data class
# ---------------------------------------------------------------------------


class CollectionEvent(NamedTuple):
    collection_date: date
    collection_type: str  # canonical name from COLLECTION_TYPES values


# ---------------------------------------------------------------------------
# PDF download
# ---------------------------------------------------------------------------


def download_pdf(url: str, timeout: int = 30) -> Path:
    """Download *url* to a temp file and return its Path."""
    _LOGGER.debug("Downloading calendar PDF from %s", url)
    resp = requests.get(url, timeout=timeout, headers={"User-Agent": "ha-dechets-junglinster/1.0"})
    resp.raise_for_status()

    suffix = ".pdf" if not url.lower().endswith(".pdf") else ""
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
    tmp.write(resp.content)
    tmp.flush()
    tmp.close()
    _LOGGER.debug("PDF saved to %s (%d bytes)", tmp.name, len(resp.content))
    return Path(tmp.name)


# ---------------------------------------------------------------------------
# Text extraction helpers
# ---------------------------------------------------------------------------


def _normalise(text: str) -> str:
    """Lower-case, strip accents to ASCII, collapse whitespace."""
    import unicodedata
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return re.sub(r"\s+", " ", "".join(c for c in nfkd if not unicodedata.combining(c))).strip()


def _resolve_type(raw: str) -> str | None:
    """Map a raw cell string to a canonical collection type, or None."""
    n = _normalise(raw)
    # Direct key match
    if n in COLLECTION_TYPES:
        return COLLECTION_TYPES[n]
    # Substring match (longest key wins to avoid false positives)
    best_key = ""
    best_val = None
    for k, v in COLLECTION_TYPES.items():
        if k in n and len(k) > len(best_key):
            best_key = k
            best_val = v
    return best_val


def _parse_date_cell(cell: str, year: int) -> date | None:
    """
    Parse a date cell that may look like:
      "lundi 05.01"  "05/01"  "05.01.2026"  "5 janvier"  "05-01-2026"
    Returns a date object or None on failure.
    """
    cell = cell.strip()
    # Full ISO or DD.MM.YYYY / DD/MM/YYYY / DD-MM-YYYY
    m = re.search(r"(\d{1,2})[.\-/](\d{1,2})(?:[.\-/](\d{2,4}))?", cell)
    if m:
        day = int(m.group(1))
        month = int(m.group(2))
        yr = int(m.group(3)) if m.group(3) else year
        if yr < 100:
            yr += 2000
        try:
            return date(yr, month, day)
        except ValueError:
            pass

    # "5 janvier" / "05 janvier 2026"
    m2 = re.search(r"(\d{1,2})\s+([a-zéûùàâêîôèä]+)\s*(\d{4})?", _normalise(cell))
    if m2:
        day = int(m2.group(1))
        month_name = m2.group(2)
        yr = int(m2.group(3)) if m2.group(3) else year
        month_num = MONTHS_FR.get(month_name)
        if month_num:
            try:
                return date(yr, month_num, day)
            except ValueError:
                pass
    return None


# ---------------------------------------------------------------------------
# Table-based extraction (primary strategy)
# ---------------------------------------------------------------------------


def _extract_from_tables(pdf_path: Path, year: int) -> list[CollectionEvent]:
    """Use pdfplumber table extraction."""
    try:
        import pdfplumber
    except ImportError as e:
        _LOGGER.error("pdfplumber not installed: %s", e)
        return []

    events: list[CollectionEvent] = []

    with pdfplumber.open(str(pdf_path)) as pdf:
        for page_num, page in enumerate(pdf.pages, 1):
            tables = page.extract_tables()
            if not tables:
                continue
            _LOGGER.debug("Page %d: found %d table(s)", page_num, len(tables))

            for table in tables:
                events.extend(_parse_table(table, year))

    return events


def _parse_table(table: list[list[str | None]], year: int) -> list[CollectionEvent]:
    """
    Parse a single pdfplumber table.

    Two layouts are handled:
      Layout A – header row with type names, date column first:
        | Date        | Ordures | PMC | Papier | Verre |
        | lundi 05.01 |    x    |     |   x    |       |

      Layout B – two-column list:
        | Date        | Type de collecte |
        | lundi 05.01 | Ordures ménagères |

      Layout C – multi-column with dates spread across header:
        (detected by date-like values in header row)
    """
    if not table or not table[0]:
        return []

    events: list[CollectionEvent] = []
    header = [str(c or "").strip() for c in table[0]]

    # Identify date column (first column whose header looks like a date or "date")
    date_col_idx = None
    type_col_indices: list[tuple[int, str]] = []  # (col_index, canonical_type)

    # Check if header row itself contains collection types (Layout A)
    for i, h in enumerate(header):
        h_lower = _normalise(h)
        if "date" in h_lower or re.search(r"\d{1,2}[.\-/]\d{1,2}", h):
            if date_col_idx is None:
                date_col_idx = i
        elif h.strip():
            ctype = _resolve_type(h)
            if ctype:
                type_col_indices.append((i, ctype))

    # Layout A: date col + type cols in header
    if date_col_idx is not None and type_col_indices:
        for row in table[1:]:
            if not row or date_col_idx >= len(row):
                continue
            date_cell = str(row[date_col_idx] or "")
            d = _parse_date_cell(date_cell, year)
            if not d:
                continue
            for col_i, ctype in type_col_indices:
                if col_i < len(row):
                    cell_val = str(row[col_i] or "").strip()
                    if cell_val and cell_val not in ("-", "–", "—", ""):
                        events.append(CollectionEvent(d, ctype))
        return events

    # Layout B: 2-col or multi-col list (date | type)
    # Heuristic: first col has dates, second col has type names
    if len(header) >= 2:
        for row in table:  # include header rows that may already have data
            if not row:
                continue
            date_cell = str(row[0] or "")
            d = _parse_date_cell(date_cell, year)
            if not d:
                continue
            for cell in row[1:]:
                ctype = _resolve_type(str(cell or ""))
                if ctype:
                    events.append(CollectionEvent(d, ctype))
                    break  # take first match per row

    return events


# ---------------------------------------------------------------------------
# Text-fallback extraction (when tables are absent / garbled)
# ---------------------------------------------------------------------------


def _extract_from_text(pdf_path: Path, year: int) -> list[CollectionEvent]:
    """
    Regex-based fallback on raw text.
    Looks for lines like:  "05.01  Ordures ménagères"
    or sections headed by a month name with dated rows below.
    """
    try:
        import pdfplumber
    except ImportError:
        return []

    events: list[CollectionEvent] = []
    current_month: int | None = None

    with pdfplumber.open(str(pdf_path)) as pdf:
        full_text = "\n".join(
            page.extract_text() or "" for page in pdf.pages
        )

    for line in full_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue

        # Detect month headers: "Janvier", "FÉVRIER", etc.
        norm = _normalise(stripped)
        for mname, mnum in MONTHS_FR.items():
            if norm == mname or norm.startswith(mname + " "):
                current_month = mnum
                break

        # Try to parse a date + type from this line
        d = _parse_date_cell(stripped, year)
        if d is None and current_month:
            # Try partial date: "05 Ordures ménagères" → fill in month
            m = re.match(r"(\d{1,2})\s+(.+)", stripped)
            if m:
                try:
                    d = date(year, current_month, int(m.group(1)))
                except ValueError:
                    d = None

        if d:
            # Try to extract type from same line
            ctype = _resolve_type(stripped)
            if ctype:
                events.append(CollectionEvent(d, ctype))

    return events


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def parse_calendar_pdf(pdf_path: Path, year: int | None = None) -> list[CollectionEvent]:
    """
    Parse the Junglinster waste calendar PDF and return a list of CollectionEvents.

    :param pdf_path: Path to the downloaded PDF file.
    :param year:     Calendar year (inferred from filename if not provided).
    """
    if year is None:
        # Try to infer year from filename, e.g. "calendrier-des-collectes-2026.pdf"
        m = re.search(r"(20\d{2})", pdf_path.name)
        year = int(m.group(1)) if m else datetime.now().year

    _LOGGER.info("Parsing calendar PDF %s for year %d", pdf_path, year)

    events = _extract_from_tables(pdf_path, year)

    if not events:
        _LOGGER.warning("Table extraction found no events; falling back to text extraction")
        events = _extract_from_text(pdf_path, year)

    # Deduplicate
    seen: set[tuple[date, str]] = set()
    unique: list[CollectionEvent] = []
    for ev in sorted(events, key=lambda e: (e.collection_date, e.collection_type)):
        key = (ev.collection_date, ev.collection_type)
        if key not in seen:
            seen.add(key)
            unique.append(ev)

    _LOGGER.info("Parsed %d unique collection events", len(unique))
    return unique
