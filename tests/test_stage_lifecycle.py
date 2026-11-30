"""Stage lifecycle: stage() context manager, attempts[] history, crash handling (#49)."""
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
for d in (REPO_ROOT / "src", REPO_ROOT / "skills" / "common"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

from hg.cli import main as cli_main
from run_workspace import RunWorkspace

GOOD_EXTRACTED = {
    "id": "heritageGraph:batch-lc-01",
    "places": [{"id": "heritageGraph:place-patan", "name": "Patan"}],
    "guthis": [{"id": "heritageGraph:guthi-x", "name": "X Guthi"}],
    "structures": [{
        "id": "heritageGraph:struct-lc-krishna", "name": "Krishna Mandir",
        "existence_status": "Extant",
        "has_current_location": "heritageGraph:place-patan",
        "managed_by_guthi": ["heritageGraph:guthi-x"],
    }],
}


def _manifest_text(ws):
    return ws.manifest_path.read_text(encoding="utf-8")


def _seed(tmp_path, data=None):
    ws = RunWorkspace.init(source_path="survey.pdf", run_dir=tmp_path / "run")
    ws.artifact_path(1).write_text(json.dumps(GOOD_EXTRACTED if data is None else data), encoding="utf-8")
    return ws


# --- Seam 2: RunWorkspace -------------------------------------------------

def test_stage_records_success_attempt(tmp_path):
    ws = RunWorkspace.init(source_path="s.pdf", run_dir=tmp_path / "r")
    with ws.stage(0, "ingest", meta={"k": "v"}) as st:
        st.metrics["chunks"] = 3
    s = ws.load_manifest()["stages"]["stage_00_ingest"]
    assert s["status"] == "success"
    assert s["metrics"]["chunks"] == 3
    assert len(s["attempts"]) == 1
    a = s["attempts"][0]
    assert a["status"] == "success"
    assert a["started_at"] and a["ended_at"]
    assert a["metrics"]["chunks"] == 3
    assert a["inputs"] == [] and a["outputs"] == []
    assert "error" not in a


def test_stage_records_failure_and_reraises(tmp_path):
    ws = RunWorkspace.init(source_path="s.pdf", run_dir=tmp_path / "r")
    with pytest.raises(ValueError, match="boom"):
        with ws.stage(2, "resolve"):
            raise ValueError("boom")
    s = ws.load_manifest()["stages"]["stage_02_resolve"]
    assert s["status"] == "failed"
    assert "boom" in s["error"]
    assert s["attempts"][0]["status"] == "failed"
    assert "boom" in s["attempts"][0]["error"]


def test_attempts_append_only_across_failed_then_success(tmp_path):
    ws = RunWorkspace.init(source_path="s.pdf", run_dir=tmp_path / "r")
    with pytest.raises(RuntimeError):
        with ws.stage(3, "map"):
            raise RuntimeError("first")
    first = ws.load_manifest()["stages"]["stage_03_map"]["attempts"][0]
    with ws.stage(3, "map"):
        pass
    s = ws.load_manifest()["stages"]["stage_03_map"]
    assert s["status"] == "success"
    assert [a["status"] for a in s["attempts"]] == ["failed", "success"]
    assert s["attempts"][0] == first


def test_stage_non_exception_status_and_inputs_outputs(tmp_path):
    ws = RunWorkspace.init(source_path="s.pdf", run_dir=tmp_path / "r")
    inp = tmp_path / "in.txt"
    inp.write_text("x", encoding="utf-8")
    with ws.stage(4, "validate", inputs=[inp]) as st:
        out = tmp_path / "out.txt"
        out.write_text("y", encoding="utf-8")
        st.outputs.append(out)
        st.status = "violations"
    a = ws.load_manifest()["stages"]["stage_04_validate"]["attempts"][0]
    assert a["status"] == "violations"
    assert a["inputs"][0]["sha256"] and a["inputs"][0]["path"].endswith("in.txt")
    assert a["outputs"][0]["sha256"] and a["outputs"][0]["path"].endswith("out.txt")


def test_no_private_timing_fields_in_manifest(tmp_path):
    ws = RunWorkspace.init(source_path="s.pdf", run_dir=tmp_path / "r")
    ws.record_stage_start(0, "ingest")
    assert "_start_perf" not in _manifest_text(ws)
    ws.record_stage_finish(0, "ingest", status="success")
    assert "_start_perf" not in _manifest_text(ws)
    s = ws.load_manifest()["stages"]["stage_00_ingest"]
    assert s["duration_seconds"] is not None


# --- Seam 1: hg CLI -------------------------------------------------------

def test_cli_corrupt_artifact_json_marks_stage_failed(tmp_path):
    ws = _seed(tmp_path)
    ws.artifact_path(1).write_text("{ not json", encoding="utf-8")
    rc = cli_main(["run", "--run-dir", str(ws.run_dir)])
    assert rc != 0
    m = ws.load_manifest()
    s = m["stages"]["stage_01_extract"]
    assert s["status"] == "failed" and s["error"]
    assert all(st["status"] != "in_progress" for st in m["stages"].values())
    assert "_start_perf" not in _manifest_text(ws)
    assert m["status"] == "failed"


def test_cli_validator_crash_is_failed_not_violations(tmp_path):
    ws = _seed(tmp_path)
    bad_shapes = tmp_path / "bad.shacl.ttl"
    bad_shapes.write_text("this is not turtle @@@", encoding="utf-8")
    rc = cli_main(["run", "--run-dir", str(ws.run_dir), "--shapes", str(bad_shapes)])
    assert rc >= 2
    m = ws.load_manifest()
    assert m["stages"]["stage_04_validate"]["status"] == "failed"
    assert m["stages"]["stage_04_validate"]["error"]
    assert m["status"] == "failed"


def test_cli_validator_violations_still_recorded_as_violations(tmp_path):
    ws = _seed(tmp_path, data={"id": "heritageGraph:batch-empty", "structures": []})
    rc = cli_main(["run", "--run-dir", str(ws.run_dir)])
    assert rc == 1
    m = ws.load_manifest()
    assert m["stages"]["stage_04_validate"]["status"] == "violations"
    assert m["status"] == "violations"
