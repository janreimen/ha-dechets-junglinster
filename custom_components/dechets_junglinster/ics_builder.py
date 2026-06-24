"""
ICS calendar builder for ha-dechets-junglinster.

Converts a list of CollectionEvent objects into a valid iCalendar (.ics) string
compatible with the ical_sensor (homeassistant-ical-sensor) integration.

VEVENT structure per event:
  DTSTART;VALUE=DATE: YYYYMMDD  (all-day event)
  DTEND;VALUE=DATE:   YYYYMMDD+1
  SUMMARY:            <collection_type>  e.g. "Ordures ménagères"
  DESCRIPTION:        same as SUMMARY
  CATEGORIES:         <collection_type>
  UID:                junglinster-<type_slug>-YYYYMMDD@dechets-junglinster.local
"""

from __future__ import annotations

import hashlib
import logging
from datetime import date, timedelta
from typing import Sequence

from .pdf_parser import CollectionEvent

_LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Colour mapping (CATEGORIES → X-APPLE-CALENDAR-COLOR / X-LABEL)
# These are informational; actual rendering depends on the calendar client.
# ---------------------------------------------------------------------------
TYPE_COLORS: dict[str, str] = {
    "Ordures ménagères": "#6D6D6D",  # grey
    "PMC": "#2196F3",                 # blue
    "Papier/Carton": "#FF9800",       # orange
    "Verre": "#4CAF50",               # green
    "Encombrants": "#9C27B0",         # purple
    "Biodéchets": "#8BC34A",          # light green
    "Déchets verts": "#388E3C",       # dark green
    "Textiles": "#E91E63",            # pink
    "Déchetterie mobile": "#FF5722",  # deep orange
    "Déchets spéciaux": "#F44336",    # red
}

PRODID = "-//ha-dechets-junglinster//Collecte Junglinster//FR"
CALNAME = "Collecte des déchets – Junglinster"
CALDESC = "Calendrier généré automatiquement depuis le PDF de la commune de Junglinster"


def _slug(text: str) -> str:
    """URL/UID-safe slug."""
    import unicodedata, re
    nfkd = unicodedata.normalize("NFKD", text.lower())
    ascii_str = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", ascii_str).strip("-")


def _escape(text: str) -> str:
    """iCal text escaping (RFC 5545 §3.3.11)."""
    return text.replace("\\", "\\\\").replace(";", r"\;").replace(",", r"\,").replace("\n", r"\n")


def _fold(line: str) -> str:
    """
    RFC 5545 line folding: max 75 octets per line, continuation lines start
    with a single SPACE.
    """
    result = []
    # Work in bytes to respect UTF-8 multi-byte characters
    encoded = line.encode("utf-8")
    while len(encoded) > 75:
        # Find safe split point (don't split multi-byte sequences)
        split = 75
        while split > 0 and (encoded[split] & 0xC0) == 0x80:
            split -= 1
        result.append(encoded[:split].decode("utf-8"))
        encoded = b" " + encoded[split:]
    result.append(encoded.decode("utf-8"))
    return "\r\n".join(result)


# ---------------------------------------------------------------------------
# Public function
# ---------------------------------------------------------------------------


def build_ics(
    events: Sequence[CollectionEvent],
    timezone: str = "Europe/Luxembourg",
) -> str:
    """
    Convert a sequence of CollectionEvent objects into an iCalendar string.

    :param events:   Collection events from pdf_parser.parse_calendar_pdf()
    :param timezone: TZID for the calendar (default: Europe/Luxembourg)
    :returns:        UTF-8 iCalendar string ready to write to disk / serve via HTTP
    """
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        f"PRODID:{PRODID}",
        "VERSION:2.0",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_escape(CALNAME)}",
        f"X-WR-CALDESC:{_escape(CALDESC)}",
        f"X-WR-TIMEZONE:{timezone}",
    ]

    for ev in events:
        d_start: date = ev.collection_date
        d_end: date = d_start + timedelta(days=1)  # exclusive end for all-day

        uid_raw = f"junglinster-{_slug(ev.collection_type)}-{d_start.strftime('%Y%m%d')}@dechets-junglinster.local"
        uid = uid_raw  # already unique enough; no hash needed

        color = TYPE_COLORS.get(ev.collection_type, "#607D8B")

        lines += [
            "BEGIN:VEVENT",
            _fold(f"UID:{_escape(uid)}"),
            f"DTSTART;VALUE=DATE:{d_start.strftime('%Y%m%d')}",
            f"DTEND;VALUE=DATE:{d_end.strftime('%Y%m%d')}",
            _fold(f"SUMMARY:{_escape(ev.collection_type)}"),
            _fold(f"DESCRIPTION:{_escape(ev.collection_type)}"),
            _fold(f"CATEGORIES:{_escape(ev.collection_type)}"),
            f"X-APPLE-CALENDAR-COLOR:{color}",
            _fold(f"X-LABEL:{_escape(ev.collection_type)}"),
            "TRANSP:TRANSPARENT",
            "STATUS:CONFIRMED",
            "END:VEVENT",
        ]

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def write_ics(
    events: Sequence[CollectionEvent],
    output_path: str,
    timezone: str = "Europe/Luxembourg",
) -> None:
    """Write the ICS calendar to *output_path*."""
    content = build_ics(events, timezone)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(content)
    _LOGGER.info("ICS written to %s (%d events)", output_path, len(events))
