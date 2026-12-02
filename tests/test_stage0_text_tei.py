"""Stage 0 ingestion of plain text and TEI-XML (#63)."""
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
for d in (REPO_ROOT / "skills" / "01_heritage-extract" / "scripts", REPO_ROOT / "skills" / "common"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

from ingest_raw import process_raw_file, main as ingest_main

TEI = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <teiHeader><fileDesc><titleStmt><title>HEADER TITLE ONLY</title></titleStmt></fileDesc></teiHeader>
  <text><body>
    <div><head>Nyatapola</head>
    <p>The Nyatapola temple was built in <date>1702</date> by Bhupatindra Malla.</p>
    <p>It stands in Bhaktapur.<note>editorial note</note></p>
    <lg><l>Five roofs rise</l><l>above the square</l></lg></div>
  </body></text>
</TEI>
"""


def _check_items(res, fmt):
    assert res["metadata"]["format"] == fmt
    assert res["items"]
    for it in res["items"]:
        span = it["evidence_span"]
        assert span["source_file"]
        assert span["paragraph_span"][0] >= 1
        assert it["sensitivity"] == "public"
        assert "heritage_tags" in it


def test_txt_chunks_with_evidence_spans(tmp_path):
    f = tmp_path / "report.txt"
    f.write_text("First paragraph about Nyatapola.\n\nSecond paragraph.\n\nThird.", encoding="utf-8")
    res = process_raw_file(f, max_words_per_chunk=5)
    _check_items(res, "txt")
    assert len(res["items"]) >= 2
    assert res["items"][0]["evidence_span"]["paragraph_span"] == [1, 1]
    assert res["summary"]["evidence_spans_count"] == len(res["items"])


def test_tei_extracts_body_text_with_spans(tmp_path):
    f = tmp_path / "edition.xml"
    f.write_text(TEI, encoding="utf-8")
    res = process_raw_file(f)
    _check_items(res, "tei-xml")
    text = " ".join(it["text"] for it in res["items"])
    assert "Bhupatindra Malla" in text
    assert "Five roofs rise" in text
    assert "HEADER TITLE ONLY" not in text
    assert "<p>" not in text


def test_tei_extension_also_accepted(tmp_path):
    f = tmp_path / "edition.tei"
    f.write_text(TEI, encoding="utf-8")
    _check_items(process_raw_file(f), "tei-xml")


def test_malformed_xml_clear_error(tmp_path):
    f = tmp_path / "bad.xml"
    f.write_text("<TEI><p>unclosed", encoding="utf-8")
    with pytest.raises(ValueError, match="TEI"):
        process_raw_file(f)


def test_non_tei_xml_rejected(tmp_path):
    f = tmp_path / "other.xml"
    f.write_text("<root><a/></root>", encoding="utf-8")
    with pytest.raises(ValueError, match="TEI"):
        process_raw_file(f)


def test_unsupported_format_message_lists_supported(tmp_path):
    f = tmp_path / "x.docx"
    f.write_text("x")
    with pytest.raises(ValueError) as e:
        process_raw_file(f)
    msg = str(e.value)
    assert ".docx" in msg and ".txt" in msg and ".xml" in msg


def test_cli_txt_into_run_dir(tmp_path):
    f = tmp_path / "notes.txt"
    f.write_text("Nyatapola was built in 1702.", encoding="utf-8")
    run = tmp_path / "run"
    assert ingest_main_argv([str(f), "--run-dir", str(run)]) == 0
    assert (run / "00_preprocessed.json").exists()


def ingest_main_argv(argv):
    old = sys.argv
    sys.argv = ["ingest_raw.py"] + argv
    try:
        return ingest_main()
    finally:
        sys.argv = old


@pytest.mark.parametrize("name,body", [("notes.txt", "Nyatapola was built in 1702."), ("edition.xml", TEI),
                                       ("edition.tei", TEI)])
def test_hg_run_ingests_text_and_tei_sources(tmp_path, name, body):
    sys.path.insert(0, str(REPO_ROOT / "src"))
    from hg.cli import main as hg_main

    f = tmp_path / name
    f.write_text(body, encoding="utf-8")
    run = tmp_path / "run"
    hg_main(["run", str(f), "--run-dir", str(run), "--cache-dir", str(tmp_path / "nocache")])  # stops at Stage 1 (agent-authored)
    assert (run / "00_preprocessed.json").exists()


def _texts(res):
    return " | ".join(it["text"] for it in res["items"])


def test_txt_bomless_latin1_is_not_decoded_as_utf16(tmp_path):
    f = tmp_path / "latin.txt"
    f.write_bytes(b"caf\xe9 au lait")
    assert "caf\xe9 au lait" in _texts(process_raw_file(f))


def test_txt_utf16_with_bom_still_decodes(tmp_path):
    f = tmp_path / "u16.txt"
    f.write_bytes("Nyatapola café".encode("utf-16"))
    assert "Nyatapola café" in _texts(process_raw_file(f))


def test_tei_nested_text_paragraph_emitted_once(tmp_path):
    f = tmp_path / "nested.xml"
    f.write_text('<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><group><text><body><p>Hello</p></body></text>'
                 '</group></text></TEI>', encoding="utf-8")
    assert _texts(process_raw_file(f)).count("Hello") == 1


def test_tei_loose_text_and_tails_kept(tmp_path):
    f = tmp_path / "loose.xml"
    f.write_text('<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><body><div>Loose text<p>Para</p>Tail text'
                 '</div></body></text></TEI>', encoding="utf-8")
    t = _texts(process_raw_file(f))
    assert "Loose text" in t and "Para" in t and "Tail text" in t
