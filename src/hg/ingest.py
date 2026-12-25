"""Sources the Stage 0 script does not read: photos or scans (OCR) and field packets."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".tif", ".tiff")


def ocr(image: Path, languages: str = "nep+eng") -> str:
    """Text of an image via the local Tesseract binary. Nothing leaves the computer."""
    binary = shutil.which("tesseract")
    if not binary:
        raise RuntimeError("Tesseract is not installed. Install it with the 'nep' language data, "
                           "or type the text into a .txt file and ingest that.")
    result = subprocess.run([binary, str(image), "stdout", "-l", languages], capture_output=True, timeout=300)
    if result.returncode != 0:
        raise RuntimeError(f"Tesseract failed: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout.decode("utf-8", "replace")


def _chunks(texts: List[tuple], **extra: Any) -> Dict[str, Any]:
    items = []
    for name, text, tier in texts:
        for n, para in enumerate((p.strip() for p in text.replace("\r\n", "\n").split("\n\n")), 1):
            if para:
                items.append({"chunk_id": f"chunk-{len(items) + 1:03d}", "text": para,
                              "evidence_span": {"source_file": name, "paragraph_span": [n, n]},
                              "sensitivity": tier, "license": None, **extra})
    return {"items": items}


def prepare(source: Path) -> Dict[str, Any]:
    """Preprocessed JSON for an image, or for a field packet folder:
    *.txt transcripts or notes, photos (OCR is not run on them), consent.json."""
    source = Path(source)
    if source.is_dir():
        texts = sorted(source.glob("*.txt"))
        if not texts:
            raise ValueError("A field packet needs at least one .txt transcript or note")
        # Field material is an oral history until its consent record says it may be published.
        return _chunks([(t.name, t.read_text(encoding="utf-8"), "guthi-internal"
                         if "internal" in t.stem else "public") for t in texts], oral_history=True)
    if source.suffix.lower() in IMAGE_SUFFIXES:
        return _chunks([(source.name, ocr(source), "public")], ocr=True)
    raise ValueError(f"Not an image or field packet folder: {source}")


def ingest(source: Path, run_dir: Path = None) -> Path:
    from run_workspace import RunWorkspace, atomic_write_json

    source = Path(source)
    data = prepare(source)
    origin = sorted(source.glob("*.txt"))[0] if source.is_dir() else source
    ws = RunWorkspace.init(origin, run_dir=run_dir)
    atomic_write_json(ws.artifact_path(0), data)
    consent = source / "consent.json"
    if source.is_dir() and consent.is_file():
        atomic_write_json(ws.run_dir / "consent.json", json.loads(consent.read_text(encoding="utf-8")))
    return ws.run_dir
