#!/usr/bin/env python3
"""
Standalone CLI tool for ha-dechets-junglinster.

Usage:
    # Parse from URL (default 2026 PDF):
    python parse_calendar.py

    # Custom URL:
    python parse_calendar.py --url https://www.junglinster.lu/.../calendrier-2026.pdf

    # From local file:
    python parse_calendar.py --file ./calendrier.pdf

    # Write ICS:
    python parse_calendar.py --url ... --output /config/www/dechets_junglinster.ics

    # Debug: show per-page text extraction
    python parse_calendar.py --debug --url ...
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

DEFAULT_URL = (
    "https://www.junglinster.lu/media/"
    "79fc5d2f-cf05-466d-93c8-41cbfb10234b/"
    "calendrier-des-collectes-de-dechets-2026.pdf"
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Parse Junglinster waste calendar PDF → ICS"
    )
    src = parser.add_mutually_exclusive_group()
    src.add_argument("--url", default=DEFAULT_URL, help="URL of the PDF")
    src.add_argument("--file", type=Path, help="Local PDF file path")
    parser.add_argument("--output", type=Path, help="Write ICS to this file")
    parser.add_argument("--year", type=int, help="Override calendar year")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    level = logging.DEBUG if args.debug else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )

    # Import here so the script can also be run outside the HA venv
    # as long as pdfplumber + requests are installed.
    sys.path.insert(0, str(Path(__file__).parent))
    from custom_components.dechets_junglinster.pdf_parser import (
        download_pdf,
        parse_calendar_pdf,
    )
    from custom_components.dechets_junglinster.ics_builder import build_ics, write_ics

    # ── Obtain PDF path ──────────────────────────────────────────────────────
    if args.file:
        pdf_path = args.file
        if not pdf_path.exists():
            print(f"ERROR: file not found: {pdf_path}", file=sys.stderr)
            sys.exit(1)
    else:
        print(f"Downloading PDF from:\n  {args.url}", file=sys.stderr)
        pdf_path = download_pdf(args.url)
        print(f"Saved to: {pdf_path}", file=sys.stderr)

    # ── Debug: dump page text ────────────────────────────────────────────────
    if args.debug:
        try:
            import pdfplumber
            print("\n=== RAW TEXT EXTRACTION (all pages) ===", file=sys.stderr)
            with pdfplumber.open(str(pdf_path)) as pdf:
                for i, page in enumerate(pdf.pages, 1):
                    print(f"\n--- Page {i} ---", file=sys.stderr)
                    txt = page.extract_text() or "(no text)"
                    print(txt, file=sys.stderr)
                    tables = page.extract_tables()
                    if tables:
                        print(f"\n  [Tables found: {len(tables)}]", file=sys.stderr)
                        for j, table in enumerate(tables, 1):
                            print(f"  Table {j}:", file=sys.stderr)
                            for row in table:
                                print(f"    {row}", file=sys.stderr)
        except Exception as e:
            print(f"Debug extraction error: {e}", file=sys.stderr)

    # ── Parse ────────────────────────────────────────────────────────────────
    events = parse_calendar_pdf(pdf_path, year=args.year)

    if not events:
        print("ERROR: No collection events found. Check --debug output.", file=sys.stderr)
        sys.exit(2)

    # ── Summary ──────────────────────────────────────────────────────────────
    by_type: dict[str, int] = {}
    for ev in events:
        by_type[ev.collection_type] = by_type.get(ev.collection_type, 0) + 1

    print(f"\n✓ Found {len(events)} collection events:\n")
    for ctype, count in sorted(by_type.items()):
        print(f"  {ctype:<30} {count:>3} events")

    print(f"\nFirst 10 events:")
    for ev in events[:10]:
        print(f"  {ev.collection_date}  {ev.collection_type}")

    # ── Write ICS ───────────────────────────────────────────────────────────
    if args.output:
        write_ics(events, str(args.output))
        print(f"\n✓ ICS written to: {args.output}")
    else:
        # Print to stdout
        print("\n=== ICS OUTPUT ===")
        print(build_ics(events))


if __name__ == "__main__":
    main()
