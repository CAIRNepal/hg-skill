#!/usr/bin/env python3
"""Plain-text and TEI-XML ingestion for Stage 0.

Both formats are reduced to paragraphs, then chunked with the same
paragraph-span evidence model used for PDFs (no page numbers: text has none).
"""
import codecs
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from ingest_pdf import chunk_pages_with_provenance

TEI_NS = "http://www.tei-c.org/ns/1.0"
_BLOCK_TAGS = {"p", "head", "l", "ab", "item", "cell", "quote", "label", "trailer", "byline", "salute", "signed", "dateline", "closer", "opener", "argument"}
_SKIP_TAGS = {"note", "teiHeader", "fw", "pb", "lb_skip"}


def _read_text(p: Path) -> str:
    """UTF-16 only with a BOM (BOM-less UTF-16 "decodes" almost any even-length bytes); else UTF-8, then cp1252/latin-1."""
    data = p.read_bytes()
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return data.decode("utf-16")
        except UnicodeError:
            pass
    try:
        return data.decode("utf-8-sig")
    except UnicodeError:
        pass
    try:
        return data.decode("cp1252")
    except UnicodeError:
        return data.decode("latin-1")


def _chunks_from_paragraphs(paragraphs: List[str], source_file: str, max_words: int, fmt: str) -> List[Dict[str, Any]]:
    chunks = chunk_pages_with_provenance(
        [{"page_number": 1, "text": "\n\n".join(paragraphs)}],
        max_words=max_words, source_file=source_file,
    )
    for ch in chunks:
        for k in ("start_page", "end_page", "page_range"):
            ch.pop(k, None)
        for k in ("page_number", "start_page", "end_page", "page_range"):
            ch["evidence_span"].pop(k, None)
        ch["evidence_span"]["format"] = fmt
    return chunks


def ingest_txt(file_path: Path, max_words_per_chunk: int = 800) -> Dict[str, Any]:
    p = Path(file_path)
    text = _read_text(p).replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = [re.sub(r"[ \t]+", " ", s).strip() for s in re.split(r"\n\s*\n", text)]
    paragraphs = [s for s in paragraphs if s]
    return {
        "source_file": p.name,
        "format": "txt",
        "chunks": _chunks_from_paragraphs(paragraphs, p.name, max_words_per_chunk, "txt"),
    }


def _local(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _inline_text(el: ET.Element) -> str:
    parts = [el.text or ""]
    for child in el:
        if _local(child.tag) not in _SKIP_TAGS:
            parts.append(_inline_text(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _loose(text: Any, out: List[str]) -> None:
    s = " ".join((text or "").split())
    if s:
        out.append(s)


def _collect(el: ET.Element, out: List[str]) -> None:
    _loose(el.text, out)
    for child in el:
        name = _local(child.tag)
        if name not in _SKIP_TAGS:
            if name in _BLOCK_TAGS:
                _loose(_inline_text(child), out)
            else:
                _collect(child, out)
        _loose(child.tail, out)


def _top_level_texts(el: ET.Element) -> List[ET.Element]:
    """<text> elements not nested in another <text> (nested ones are reached by _collect)."""
    found: List[ET.Element] = []
    for child in el:
        if _local(child.tag) == "text":
            found.append(child)
        else:
            found.extend(_top_level_texts(child))
    return found


def ingest_tei(file_path: Path, max_words_per_chunk: int = 800) -> Dict[str, Any]:
    p = Path(file_path)
    try:
        root = ET.fromstring(p.read_bytes())
    except ET.ParseError as e:
        raise ValueError(f"Malformed TEI-XML in '{p.name}': {e}") from e
    if _local(root.tag) not in ("TEI", "teiCorpus"):
        raise ValueError(
            f"'{p.name}' is XML but not TEI (root element <{_local(root.tag)}>); expected <TEI> root."
        )
    paragraphs: List[str] = []
    texts = _top_level_texts(root)
    for t in texts or [root]:
        _collect(t, paragraphs)
    if not paragraphs:
        raise ValueError(f"TEI file '{p.name}' contains no body text.")
    return {
        "source_file": p.name,
        "format": "tei-xml",
        "chunks": _chunks_from_paragraphs(paragraphs, p.name, max_words_per_chunk, "tei-xml"),
    }
