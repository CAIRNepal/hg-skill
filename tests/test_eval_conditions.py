"""Eval conditions (A-noKG, A-noFeedback) and eval-mode isolation, through stage entry points (#67)."""
import csv
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
for d in (REPO_ROOT, REPO_ROOT / "skills" / "common",
          REPO_ROOT / "skills" / "01_heritage-extract" / "scripts",
          REPO_ROOT / "skills" / "02_heritage-entity-resolution" / "scripts"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

from run_workspace import RunWorkspace
from eval.conditions import main as cond_main
from resolve_entities import main as resolve_main
from validate_extraction import main as validate_main

HG = "https://cair-nepal.org/heritagegraph/"
PLACE = {"id": "heritageGraph:place-p", "name": "Patan"}


def _run(tmp_path, extracted, name="run"):
    ws = RunWorkspace.init(source_path="s.pdf", run_dir=tmp_path / name)
    ws.artifact_path(1).write_text(json.dumps(extracted), encoding="utf-8")
    return ws


def _gaz(tmp_path):
    g = tmp_path / "gaz"
    g.mkdir()
    (g / "places.csv").write_text(
        "uri,label,alt_labels,kind,context,match_type\n"
        "http://www.wikidata.org/entity/Q1,Patan,,place,,exact\n", encoding="utf-8")
    return g


def _resolved_place(ws):
    return json.loads(ws.artifact_path(2).read_text(encoding="utf-8"))["places"][0]["resolution"]


def test_condition_is_recorded_in_manifest(tmp_path):
    ws = _run(tmp_path, {"id": "heritageGraph:b", "places": [PLACE]})
    assert cond_main(["--run-dir", str(ws.run_dir), "--condition", "A-noKG"]) == 0
    ev = ws.load_manifest()["eval"]
    assert ev["condition"] == "A-noKG" and ev["mode"] is True
    assert ev["mirror"] is False and ev["gazetteers"] is False


def test_unknown_condition_rejected(tmp_path):
    ws = _run(tmp_path, {"id": "heritageGraph:b", "places": [PLACE]})
    with pytest.raises(SystemExit):
        cond_main(["--run-dir", str(ws.run_dir), "--condition", "bogus"])


def test_full_uses_gazetteer_but_noKG_ignores_it(tmp_path):
    gaz = _gaz(tmp_path)
    ws = _run(tmp_path, {"id": "heritageGraph:b", "places": [PLACE]})
    cond_main(["--run-dir", str(ws.run_dir), "--condition", "Full"])
    assert resolve_main(["--run-dir", str(ws.run_dir), "--gazetteers", str(gaz), "--no-network"]) == 0
    assert _resolved_place(ws)["status"] == "linked"

    ws2 = _run(tmp_path, {"id": "heritageGraph:b", "places": [PLACE]}, name="run2")
    cond_main(["--run-dir", str(ws2.run_dir), "--condition", "A-noKG"])
    assert resolve_main(["--run-dir", str(ws2.run_dir), "--gazetteers", str(gaz), "--no-network"]) == 0
    assert _resolved_place(ws2)["status"] != "linked"


def test_noKG_ignores_mirror(tmp_path):
    mirror = tmp_path / "m.nt"
    mirror.write_text(f'<{HG}place-p> <http://www.w3.org/2000/01/rdf-schema#label> "Patan" .\n', encoding="utf-8")
    ws = _run(tmp_path, {"id": "heritageGraph:b", "places": [PLACE]})
    cond_main(["--run-dir", str(ws.run_dir), "--condition", "A-noKG"])
    assert resolve_main(["--run-dir", str(ws.run_dir), "--mirror", str(mirror), "--no-network"]) == 0
    assert _resolved_place(ws)["source"] != "kg_mirror"


STRUCT = {"id": "heritageGraph:b", "structures": [{"id": "heritageGraph:s", "name": "Unknown Temple"}]}


def test_eval_mode_refuses_curated_writeback(tmp_path, monkeypatch):
    gaz = tmp_path / "gaz"
    gaz.mkdir()
    ws = _run(tmp_path, STRUCT)
    cond_main(["--run-dir", str(ws.run_dir), "--condition", "Full"])
    answers = iter(["c", "http://www.wikidata.org/entity/Q9", "y"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    rc = resolve_main(["--run-dir", str(ws.run_dir), "--interactive", "--gazetteers", str(gaz), "--no-network"])
    assert rc == 0
    assert not (gaz / "curated-links.csv").exists()
    assert ws.load_manifest()["stages"]["stage_02_resolve"]["metrics"]["curated_writeback_refused"] >= 1


def test_non_eval_run_still_writes_back(tmp_path, monkeypatch):
    gaz = tmp_path / "gaz"
    gaz.mkdir()
    ws = _run(tmp_path, STRUCT)
    answers = iter(["c", "http://www.wikidata.org/entity/Q9", "y"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert resolve_main(["--run-dir", str(ws.run_dir), "--interactive", "--gazetteers", str(gaz), "--no-network"]) == 0
    with open(gaz / "curated-links.csv", encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 1


def test_noFeedback_withholds_validation_errors(tmp_path, capsys):
    ws = _run(tmp_path, {"id": "heritageGraph:b", "places": [{"id": "heritageGraph:p"}]})   # missing name
    assert validate_main(["--run-dir", str(ws.run_dir)]) == 1
    assert "  - " in capsys.readouterr().out          # normal run shows details

    cond_main(["--run-dir", str(ws.run_dir), "--condition", "A-noFeedback"])
    assert validate_main(["--run-dir", str(ws.run_dir)]) == 1   # verdict and exit code unchanged
    out = capsys.readouterr().out
    assert "INVALID" in out and "  - " not in out
    assert ws.load_manifest()["eval"]["stage1_feedback"] is False
