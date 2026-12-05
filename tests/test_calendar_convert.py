"""Deterministic era-date conversion (NS / VS / Shaka / CE / BCE) and bound-ordering checks."""
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "01_heritage-extract" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from calendar_convert import convert  # noqa: E402
from validate_extraction import semantic_errors  # noqa: E402


@pytest.mark.parametrize("text", ["NS 822", "N.S. 822", "822 NS", "Nepal Sambat 822", "ने.सं. ८२२"])
def test_nepal_sambat_spans_two_ce_years(text):
    r = convert(text)
    assert (r["era"], r["date_earliest"], r["date_latest"]) == (
        "NS", "1701-10-01T00:00:00", "1702-11-30T23:59:59")
    assert r["date_precision"] == "Year"


@pytest.mark.parametrize("text", ["VS 2045", "B.S. 2045", "वि.सं. २०४५"])
def test_vikram_sambat(text):
    r = convert(text)
    assert (r["date_earliest"], r["date_latest"]) == ("1988-03-01T00:00:00", "1989-11-30T23:59:59")


def test_shaka_ce_bce_and_centuries():
    assert convert("Saka 1600")["date_earliest"] == "1678-03-01T00:00:00"
    assert convert("शाके १६००")["date_latest"] == "1679-04-30T23:59:59"
    assert convert("AD 1702")["date_earliest"] == "1702-01-01T00:00:00"
    assert convert("300 BCE")["date_earliest"] == "-0299-01-01T00:00:00"   # XSD 1.1: 0000 = 1 BCE
    c = convert("17th century")
    assert (c["date_earliest"], c["date_latest"], c["date_precision"]) == (
        "1601-01-01T00:00:00", "1700-12-31T23:59:59", "Century")
    b = convert("3rd century BCE")
    assert (b["date_earliest"], b["date_latest"]) == ("-0299-01-01T00:00:00", "-0200-12-31T23:59:59")


def test_circa_is_flagged_never_widened():
    r = convert("c. 1702 CE")
    assert r["date_precision"] == "Circa" and r["approximate"] is True
    assert (r["date_earliest"], r["date_latest"]) == ("1702-01-01T00:00:00", "1702-12-31T23:59:59")


@pytest.mark.parametrize("text", ["1702", "in the reign of Bhupatindra Malla", "NS 0", ""])
def test_refuses_what_it_cannot_ground(text):
    assert convert(text) is None


def test_validator_rejects_inverted_or_non_iso_bounds():
    data = {"time_spans": [
        {"id": "heritageGraph:ts-ok", "date_earliest": "1701-10-01T00:00:00", "date_latest": "1702-11-30T23:59:59"},
        {"id": "heritageGraph:ts-bad", "date_earliest": "1703-01-01T00:00:00", "date_latest": "1702-01-01T00:00:00"},
        {"id": "heritageGraph:ts-bce", "date_earliest": "-0299-01-01T00:00:00", "date_latest": "-0200-12-31T23:59:59"},
        {"id": "heritageGraph:ts-text", "date_earliest": "NS 822", "date_latest": "1702"},
    ]}
    errs = semantic_errors(data, ["time_spans"])
    assert any("ts-bad" in e and "after" in e for e in errs)
    assert any("ts-text" in e and "calendar_convert" in e for e in errs)
    assert not any("ts-ok" in e or "ts-bce" in e for e in errs)
