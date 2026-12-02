"""Rerun detects stale artifacts (#51): input/output hashes drive reruns."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
for d in (REPO_ROOT / "src", REPO_ROOT / "skills" / "common",
          REPO_ROOT / "skills" / "03_heritage-rdf-mapper" / "scripts"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

from hg.cli import main as cli_main
from run_workspace import RunWorkspace

sys.path.insert(0, str(REPO_ROOT / "skills" / "01_heritage-extract" / "scripts"))
from record_extraction_provenance import main as record_main

HG = "https://cair-nepal.org/heritagegraph/"


def _container(*names):
    return {
        "id": "heritageGraph:batch-stale",
        "places": [{"id": "heritageGraph:place-p", "name": "Patan"}],
        "guthis": [{"id": "heritageGraph:guthi-g", "name": "G Guthi"}],
        "structures": [{
            "id": f"heritageGraph:struct-{n.lower()}", "name": f"{n} Mandir",
            "existence_status": "Extant",
            "has_current_location": "heritageGraph:place-p",
            "managed_by_guthi": ["heritageGraph:guthi-g"],
        } for n in names],
    }


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


@pytest.fixture
def mirror(tmp_path):
    snap = tmp_path / "mirror.nt"
    snap.write_text(
        f'<{HG}struct-unrelated> <http://www.w3.org/2000/01/rdf-schema#label> "Unrelated Shrine" .\n',
        encoding="utf-8",
    )
    return str(snap)


def _hg_run(ws, mirror):
    return cli_main(["run", "--run-dir", str(ws.run_dir), "--mirror", mirror])


def _run(tmp_path, mirror, names=("Alpha",)):
    ws = RunWorkspace.init(source_path="survey.pdf", run_dir=tmp_path / "run")
    ws.artifact_path(1).write_text(json.dumps(_container(*names)), encoding="utf-8")
    assert _hg_run(ws, mirror) == 0
    return ws


def test_attempts_record_input_and_output_hashes(tmp_path, mirror):
    ws = _run(tmp_path, mirror)
    stages = ws.load_manifest()["stages"]
    att = stages["stage_02_resolve"]["attempts"][-1]
    assert att["inputs"] == [
        {"path": "01_extracted.json", "sha256": _sha(ws.artifact_path(1))},
        {"path": "01_extraction_provenance.json", "sha256": None},  # not recorded: absent
    ]
    assert att["outputs"] == [{"path": "02_resolved.json", "sha256": _sha(ws.artifact_path(2))}]
    assert stages["stage_03_map"]["attempts"][-1]["inputs"][0]["path"] == "02_resolved.json"


def test_editing_01_regenerates_02_and_03(tmp_path, mirror):
    ws = _run(tmp_path, mirror)
    assert "Beta Mandir" not in ws.artifact_path(3).read_text(encoding="utf-8")
    ws.artifact_path(1).write_text(json.dumps(_container("Alpha", "Beta")), encoding="utf-8")

    assert _hg_run(ws, mirror) == 0

    assert "Beta Mandir" in ws.artifact_path(2).read_text(encoding="utf-8")
    assert "Beta Mandir" in ws.artifact_path(3).read_text(encoding="utf-8")
    assert len(ws.load_manifest()["stages"]["stage_02_resolve"]["attempts"]) == 2


def test_unchanged_rerun_skips_stage_2(tmp_path, mirror):
    ws = _run(tmp_path, mirror)
    assert _hg_run(ws, mirror) == 0
    assert len(ws.load_manifest()["stages"]["stage_02_resolve"]["attempts"]) == 1


def test_stale_01_that_cannot_be_regenerated_stops_and_names_files(tmp_path, mirror, capsys):
    ws = RunWorkspace.init(source_path="survey.pdf", run_dir=tmp_path / "run")
    pre = ws.artifact_path(0)
    pre.write_text(json.dumps({"chunks": ["one"]}), encoding="utf-8")
    ws.artifact_path(1).write_text(json.dumps(_container("Alpha")), encoding="utf-8")
    assert _hg_run(ws, mirror) == 0

    pre.write_text(json.dumps({"chunks": ["one", "two"]}), encoding="utf-8")
    capsys.readouterr()
    rc = _hg_run(ws, mirror)
    err = capsys.readouterr().err
    assert rc != 0
    assert "01_extracted.json" in err and "00_preprocessed.json" in err

    # Re-authoring 01 clears the staleness.
    ws.artifact_path(1).write_text(json.dumps(_container("Alpha", "Beta")), encoding="utf-8")
    assert _hg_run(ws, mirror) == 0
    assert "Beta Mandir" in ws.artifact_path(3).read_text(encoding="utf-8")


def test_mapper_ignores_02_built_from_different_01(tmp_path, mirror, monkeypatch):
    from map_to_rdf import main as map_main

    ws = _run(tmp_path, mirror)
    ws.artifact_path(1).write_text(json.dumps(_container("Alpha", "Gamma")), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["map_to_rdf.py", "--run-dir", str(ws.run_dir)])
    assert map_main() == 0
    assert "Gamma Mandir" in ws.artifact_path(3).read_text(encoding="utf-8")


def test_unrecorded_hand_curated_02_is_trusted_by_mapper_and_pipeline(tmp_path, mirror, capfd):
    ws = RunWorkspace.init(source_path="survey.pdf", run_dir=tmp_path / "run")
    ws.artifact_path(1).write_text(json.dumps(_container("Alpha")), encoding="utf-8")
    ws.artifact_path(2).write_text(json.dumps(_container("Curated")), encoding="utf-8")
    assert _hg_run(ws, mirror) == 0
    ttl = ws.artifact_path(3).read_text(encoding="utf-8")
    assert "Curated Mandir" in ttl and "Alpha Mandir" not in ttl
    assert "no recorded provenance" in capfd.readouterr().err


def _record(ws, model_id):
    assert record_main(["--run-dir", str(ws.run_dir), "--model-id", model_id]) == 0


def _stage2_attempts(ws):
    return len(ws.load_manifest()["stages"]["stage_02_resolve"]["attempts"])


def test_changing_stage1_provenance_regenerates_later_stages(tmp_path, mirror):
    ws = _run(tmp_path, mirror)
    _record(ws, "model-a")
    assert _hg_run(ws, mirror) == 0
    assert _stage2_attempts(ws) == 2  # first recording is a change from "no provenance"

    assert _hg_run(ws, mirror) == 0
    assert _stage2_attempts(ws) == 2  # unchanged provenance: skipped

    _record(ws, "model-b")
    assert _hg_run(ws, mirror) == 0
    assert _stage2_attempts(ws) == 3
