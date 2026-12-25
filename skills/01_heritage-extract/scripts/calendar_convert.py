#!/usr/bin/env python3
"""Deterministic conversion of South Asian era dates to conservative Gregorian bounds.

The extraction agent must never do calendar arithmetic itself. It copies the date as written
into the record and calls this tool for `date_earliest` / `date_latest` of a TimeSpan.

Why an interval and not a year: a year of an Indic era does not start on 1 January, so one
year in the source calendar overlaps two Common Era years. The bounds returned here are wide
enough to contain the source year under every new-year reckoning in use for that era, and they
are given as proleptic-Gregorian xsd:dateTime values (CIDOC-CRM P82a / P82b).

  Era                      CE year of start   New year falls                 Bounds returned
  Nepal Sambat (NS)        N + 879            Kartik Shukla 1 (Oct-Nov)      (N+879)-10-01 .. (N+880)-11-30
  Vikram/Bikram Sambat     N - 57             Chaitra/Baisakh (Mar-Apr), or  (N-57)-03-01 .. (N-56)-11-30
     (VS / BS)                                Kartik in Kartikadi reckoning
  Shaka Samvat (SS / ŚS)   N + 78             Chaitra (Mar-Apr)              (N+78)-03-01 .. (N+79)-04-30
  Common Era (CE / AD)     N                  1 January                      N-01-01 .. N-12-31
  BCE / BC                 1 - N (astronomical, XSD 1.1: year 0000 = 1 BCE)

Each window also absorbs the Julian/Gregorian drift (at most ~10 days before 1700) for dates
recorded before the Gregorian reform. "c." / "circa" marks the result `Circa`, keeps the stated
year's bounds and never widens them by an invented margin: widen in the record only from evidence.
"Nth century" gives `Century` bounds in the stated era (CE when no era is written, the English
convention). A bare year with no era is refused: in Nepali sources an unmarked year is often VS.

Usage:
  calendar_convert.py "NS 822"            -> JSON with date_earliest, date_latest, ...
  calendar_convert.py "वि.सं. २०४५"
  calendar_convert.py "17th century CE"
Exit code 0 = converted, 1 = not understood (record the text only; leave bounds empty).
"""
import argparse
import json
import re
import sys
import unicodedata
from typing import Dict, Optional

DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# (pattern, era key). Patterns run on NFC text, case-insensitive; dots and spaces are optional.
ERA_PATTERNS = [
    (r"n\.?\s*s\.?|nepal\s+samb?at|nepal\s+sambat|नेपाल\s*सम्?ब?व?त्?|ने\.?\s*सं\.?", "NS"),
    (r"v\.?\s*s\.?|b\.?\s*s\.?|vikram\s+samvat|bikram\s+sambat|vikrama?\s+samvat|वि\.?\s*सं\.?|विक्रम\s*सम्?वत्?", "VS"),
    (r"ś\.?\s*s\.?|s\.?\s*s\.?|[śs]aka(?:\s+samvat)?|shaka(?:\s+samvat)?|शाके|शक", "SS"),
    (r"b\.?\s*c\.?\s*e\.?|b\.?\s*c\.?", "BCE"),
    (r"c\.?\s*e\.?|a\.?\s*d\.?", "CE"),
]

# era -> (year offset of the CE year in which the era year starts, start month-day, end-year delta, end month-day)
ERA_WINDOWS = {
    "NS": (879, "10-01", 1, "11-30"),
    "VS": (-57, "03-01", 1, "11-30"),
    "SS": (78, "03-01", 1, "04-30"),
    "CE": (0, "01-01", 0, "12-31"),
}

CALENDAR_NAMES = {
    "NS": "Nepal Sambat", "VS": "Vikram Sambat", "SS": "Shaka Samvat", "CE": "Common Era", "BCE": "Common Era",
}

APPROX = re.compile(r"^\s*(c\.|ca\.|circa|approx\.?|approximately|about|लगभग)\s*", re.IGNORECASE)
CENTURY = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)?\s+century\b\s*(.*)$", re.IGNORECASE)
YEAR_FIRST = re.compile(r"^(-?\d{1,4})\s*(.*)$")
ERA_FIRST = re.compile(r"^(.*?)\s*(\d{1,4})$")


def _iso(year: int, month_day: str, end: bool) -> str:
    sign = "-" if year < 0 else ""
    return f"{sign}{abs(year):04d}-{month_day}T{'23:59:59' if end else '00:00:00'}"


def _era(token: str) -> Optional[str]:
    t = token.strip().strip(",;:()")
    if not t:
        return None
    for pat, key in ERA_PATTERNS:
        if re.fullmatch(pat, t, re.IGNORECASE):
            return key
    return None


def era_year_bounds(era: str, year: int) -> Dict[str, str]:
    """Conservative proleptic-Gregorian bounds for one year of `era`."""
    if era == "BCE":
        astro = 1 - year
        return {"date_earliest": _iso(astro, "01-01", False), "date_latest": _iso(astro, "12-31", True)}
    offset, start_md, end_delta, end_md = ERA_WINDOWS[era]
    start_year = year + offset
    return {
        "date_earliest": _iso(start_year, start_md, False),
        "date_latest": _iso(start_year + end_delta, end_md, True),
    }


def convert(text: str) -> Optional[Dict[str, object]]:
    """Parse a date as written and return bounds, or None when it is not understood."""
    s = unicodedata.normalize("NFC", text or "").translate(DEVANAGARI_DIGITS).strip()
    approximate = bool(APPROX.match(s))
    s = APPROX.sub("", s).strip()

    m = CENTURY.match(s)
    if m:
        century, era = int(m.group(1)), _era(m.group(2)) or ("CE" if not m.group(2).strip() else None)
        if era is None or century < 1:
            return None
        first, last = (century - 1) * 100 + 1, century * 100
        if era == "BCE":
            first, last = last, first  # "3rd century BCE" = 300..201 BCE
        lo, hi = era_year_bounds(era, first), era_year_bounds(era, last)
        return {
            "text": text, "calendar": CALENDAR_NAMES[era], "era": era,
            "date_earliest": lo["date_earliest"], "date_latest": hi["date_latest"],
            "date_precision": "Century", "approximate": approximate,
        }

    era, year = None, None
    m = YEAR_FIRST.match(s)
    if m and (_era(m.group(2)) or not m.group(2).strip()):
        year, era = int(m.group(1)), _era(m.group(2)) or None
        if era is None:
            return None  # a bare number has no era: never assume CE
    else:
        m = ERA_FIRST.match(s)
        if m and _era(m.group(1)):
            era, year = _era(m.group(1)), int(m.group(2))
    if era is None or year is None or year <= 0 and era != "CE":
        return None
    bounds = era_year_bounds(era, year)
    return {
        "text": text, "calendar": CALENDAR_NAMES[era], "era": era, "year": year, **bounds,
        "date_precision": "Circa" if approximate else "Year", "approximate": approximate,
    }


def from_ce(year: int) -> Dict[str, str]:
    """The era years a Common Era year overlaps. Each era starts mid-year, so there are two."""
    return {
        "CE": str(year),
        "NS": f"{year - 880}-{year - 879}",
        "VS": f"{year + 56}-{year + 57}",
        "SS": f"{year - 79}-{year - 78}",
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Convert an era date as written to conservative Gregorian bounds.")
    ap.add_argument("date", help='Date as written, e.g. "NS 822", "VS 2045", "Saka 1600", "c. 1702 CE"')
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Devanagari input echoed back on Windows consoles
    out = convert(args.date)
    if out is None:
        print(json.dumps({"text": args.date, "error": "not understood; record the text and leave bounds empty"},
                         ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
