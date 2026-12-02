"""E6 reproducibility checks (#73): identity across reruns, fault injection, Stage 1 agreement."""
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
for d in (REPO_ROOT, REPO_ROOT / "src", REPO_ROOT / "skills" / "common"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

from eval import reproducibility as repro

HG = "https://cair-nepal.org/heritagegraph/"


def _container(*names):
    return {
        "id": "heritageGraph:batch-e6",
        "places": [{"id": "heritageGraph:place-p", "name": "Patan"}],
        "guthis": [{"id": "heritageGraph:guthi-g", "name": "G Guthi"}],
        "structures": [{
            "id": f"heritageGraph:struct-{n.lower()}", "name": f"{n} Mandir",
            "existence_status": "Extant",
            "has_current_location": "heritageGraph:place-p",
            "managed_by_guthi": ["heritageGraph:guthi-g"],
        } for n in names],
    }


@pytest.fixture
def extracted(tmp_path):
    p = tmp_path / "extracted.json"
    p.write_text(json.dumps(_container("Alpha")), encoding="utf-8")
    return p


@pytest.fixture
def mirror(tmp_path):
    p = tmp_path / "mirror.nt"
    p.write_text(
        f'<{HG}struct-unrelated> <http://www.w3.org/2000/01/rdf-schema#label> "Unrelated" .\n',
        encoding="utf-8",
    )
    return p


def test_identity_rates_over_reruns(tmp_path, extracted, mirror):
    rep = repro.run_identity(extracted, runs=3, mirror=mirror, workdir=tmp_path / "w")
    assert rep["runs"] == 3 and rep["completed"] == 3
    assert rep["graph_byte_identical_rate"] == 1.0
    assert rep["graph_isomorphic_rate"] == 1.0
    # per-file bundle identity is reported, whatever it turns out to be
    assert "contribution-graph.nq" in rep["bundle_file_identity"]
    for rate in rep["bundle_file_identity"].values():
        assert 0.0 <= rate <= 1.0


def test_fault_injection_reports_every_fault_type(tmp_path, extracted, mirror):
    rep = repro.inject_faults(extracted, mirror=mirror, workdir=tmp_path / "w")
    assert set(rep) == {"edited_extraction", "changed_gazetteer_row",
                        "replaced_snapshot", "dirty_working_tree"}
    for r in rep.values():
        assert isinstance(r["detected"], bool)
        assert set(r["channels"]) >= {"changed_inputs", "manifest_hash_mismatch", "regenerated"}
        assert r["note"]
    ed = rep["edited_extraction"]
    assert ed["detected"] and ed["channels"]["changed_inputs"] and ed["channels"]["regenerated"]
    assert rep["replaced_snapshot"]["channels"]["manifest_hash_mismatch"]
    assert rep["changed_gazetteer_row"]["channels"]["manifest_hash_mismatch"]


def test_fault_injection_restores_repo_files(tmp_path, extracted, mirror):
    gaz = sorted((REPO_ROOT / "skills" / "02_heritage-entity-resolution" / "assets" / "gazetteers").glob("*.csv"))
    before = {g: g.read_bytes() for g in gaz}
    repro.inject_faults(extracted, mirror=mirror, workdir=tmp_path / "w")
    assert {g: g.read_bytes() for g in gaz} == before
    assert not list(REPO_ROOT.glob("_e6_dirty_marker*"))


def test_stage1_agreement_pairwise(tmp_path):
    a, b, c = (tmp_path / f"{n}.json" for n in "abc")
    a.write_text(json.dumps(_container("Alpha", "Beta")), encoding="utf-8")
    b.write_text(json.dumps(_container("Alpha", "Beta")), encoding="utf-8")
    c.write_text(json.dumps(_container("Alpha")), encoding="utf-8")
    rep = repro.stage1_agreement([a, b, c])
    pairs = {tuple(p["pair"]): p["f1"] for p in rep["pairs"]}
    assert pairs[("a.json", "b.json")] == 1.0
    # c has 3 entities (place, guthi, Alpha) vs 4 in a: P=1, R=.75
    assert pairs[("a.json", "c.json")] == pytest.approx(2 * 1 * 0.75 / 1.75)
    assert rep["min_f1"] == pytest.approx(2 * 0.75 / 1.75) and rep["max_f1"] == 1.0
    assert rep["n_extractions"] == 3


def test_main_writes_json_report(tmp_path, extracted, mirror):
    out = tmp_path / "e6.json"
    rc = repro.main(["--extracted", str(extracted), "--runs", "2", "--mirror", str(mirror),
                     "--workdir", str(tmp_path / "w"), "--stage1", str(extracted), str(extracted),
                     "--out", str(out)])
    assert rc == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert set(rep) == {"identity", "fault_injection", "stage1_agreement"}


def test_hg_eval_reproduce_dispatches_to_the_module(capsys):
    from hg.cli import main

    with pytest.raises(SystemExit) as exc:       # required arguments missing: the module's own parser answers
        main(["eval", "reproduce"])
    assert exc.value.code == 2
    assert "--extracted" in capsys.readouterr().err
