"""`hg eval run` smoke tests (#74): stubbed LLM, `predicted` extractor, no network. Kept small: each
pipeline document costs several mapper subprocesses."""
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from hg.cli import main  # noqa: E402

TINY = REPO_ROOT / "eval" / "fixtures" / "tiny_benchmark"
IDENT = REPO_ROOT / "eval" / "fixtures" / "identity_benchmark"

STUB = """
PFX = ("@prefix heritageGraph: <https://cair-nepal.org/heritagegraph/> ."
       " @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .")
NL = chr(10)
GOOD = (PFX.replace(" @prefix", NL + "@prefix") + NL
        + 'heritageGraph:place-patan a heritageGraph:Place ; rdfs:label "Patan" .' + NL
        + 'heritageGraph:struct-km a heritageGraph:ArchitecturalStructure ; rdfs:label "Krishna Mandir" ;' + NL
        + '    heritageGraph:hasCurrentLocation heritageGraph:place-patan .' + NL)

class Stub:
    model_id = "stub"
    settings = {"temperature": 0.0}
    total_tokens = 0
    def complete(self, prompt):
        self.total_tokens += 10
        return GOOD

def make():
    return Stub()
"""


def _run(tmp_path, *extra):
    stub = tmp_path / "stub_llm.py"
    stub.write_text(STUB, encoding="utf-8")
    out = tmp_path / "out"
    rc = main(["eval", "run", "--out", str(out), "--llm", f"{stub}:make", "--extractor", "predicted",
               "--resamples", "50", *extra])
    return rc, out


def test_test_split_requires_lock_flag(tmp_path, capsys):
    rc, out = _run(tmp_path, "--benchmark", str(TINY), "--split", "test", "--conditions", "B0", "--reps", "1")
    assert rc == 1 and "--lock-test" in capsys.readouterr().err
    assert not (out / "results").exists()
    rc, out = _run(tmp_path, "--benchmark", str(TINY), "--split", "test", "--lock-test", "--conditions", "B0", "--reps", "1")
    assert rc == 0
    assert json.loads((out / "run.json").read_text())["docs"] == ["doc-003"]


def test_llm_conditions_and_pipeline_write_results_and_tables(tmp_path):
    rc, out = _run(tmp_path, "--benchmark", str(TINY), "--conditions", "Full,B0,B1", "--reps", "2")
    assert rc == 0
    for cond in ("Full", "B0", "B1"):
        for rep in (1, 2):
            r = json.loads((out / "results" / f"{cond}.rep{rep}.json").read_text())
            assert set(r["documents"]) == {"doc-001", "doc-002"}     # the dev split only
            assert "derived" in r["documents"]["doc-001"] and r["run"]["condition"] == cond
    b0 = json.loads((out / "results" / "B0.rep1.json").read_text())
    assert b0["documents"]["doc-001"]["derived"]["tokens"] == 10
    full = json.loads((out / "results" / "Full.rep1.json").read_text())
    assert full["documents"]["doc-001"]["triples"]["with_types"]["f1"] > b0["documents"]["doc-001"]["triples"]["with_types"]["f1"]
    assert full["run"]["eval_condition"]["stage1_feedback"] is True
    md = (out / "tables.md").read_text(encoding="utf-8")
    for h in ("## T2 Main comparison", "## T3 Extraction by collection", "## T4 Identity", "## T5 Ablations"):
        assert h in md
    tables = json.loads((out / "tables.json").read_text())
    assert set(tables["T2"]) == {"Full", "B0", "B1"}
    assert "p_adjusted" in tables["primary"]["report"]["triples.with_types.f1"]      # Holm over the primary set
    assert "derived.false_merge_rate_s_minus" in tables["primary"]["skipped"]        # no identity without a snapshot


def test_identity_tables_and_ablation_deltas_with_snapshot(tmp_path):
    rc, out = _run(tmp_path, "--benchmark", str(IDENT), "--conditions", "Full,A-noKG", "--reps", "1",
                   "--snapshot", str(IDENT / "snapshot.nt"))
    assert rc == 0
    tables = json.loads((out / "tables.json").read_text())
    assert set(tables["T4"]["Full"]) == {"S", "S_minus"}
    assert set(tables["T5"]["A-noKG"]) >= {"triples.with_types.f1"}
    noskg = json.loads((out / "results" / "A-noKG.rep1.json").read_text())
    assert noskg["run"]["eval_condition"]["mirror"] is False
    assert noskg["identity"]["S"]["correct_link"] == 0       # no KG to link to


KG_EXTRACTOR = """
import json

import pytest

def extract(job):
    job.out_path.write_text(json.dumps({
        "id": "heritageGraph:batch-kg",
        "places": [{"id": "heritageGraph:pred-bhaktapur", "name": "Bhaktapur"}],
        "structures": [{"id": "heritageGraph:pred-nyatapola", "name": "Nyatapola Temple", "existence_status": "Extant",
                        "has_current_location": "heritageGraph:pred-bhaktapur"}],
    }), encoding="utf-8")
"""


def test_snapshot_reaches_stage2_for_full_but_not_for_a_nokg(tmp_path):
    ext = tmp_path / "kg_extractor.py"
    ext.write_text(KG_EXTRACTOR, encoding="utf-8")
    out = tmp_path / "out"
    rc = main(["eval", "run", "--out", str(out), "--extractor", f"{ext}:extract", "--resamples", "50",
               "--benchmark", str(IDENT), "--conditions", "Full,A-noKG", "--reps", "1",
               "--snapshot", str(IDENT / "snapshot.nt")])
    assert rc == 0
    kg = "https://cair-nepal.org/heritagegraph/struct-nyatapola"
    full = (out / "systems" / "Full" / "rep1" / "doc-101" / "02_resolved.json").read_text(encoding="utf-8")
    nokg = (out / "systems" / "A-noKG" / "rep1" / "doc-101" / "02_resolved.json").read_text(encoding="utf-8")
    assert kg in full          # Full links the entity to the KG URI
    assert kg not in nokg      # A-noKG mints locally


def test_command_extractor_handles_paths_with_spaces(tmp_path):
    sys.path.insert(0, str(REPO_ROOT))
    from eval.runner import ExtractionJob, resolve_extractor

    spaced = tmp_path / "dir with spaces"
    spaced.mkdir()
    script = spaced / "ext.py"
    script.write_text("import sys, pathlib; pathlib.Path(sys.argv[1]).write_text(sys.argv[2] + '|' + sys.argv[3])",
                      encoding="utf-8")
    out = spaced / "01 out.json"
    job = ExtractionJob("doc-001", spaced, spaced / "source file.txt", spaced / "run", out, {"name": "Full"}, 1)
    ext = resolve_extractor(f'cmd:"{sys.executable}" "{script}" {{out}} {{source}} {{doc_id}}')
    ext(job)
    assert out.read_text(encoding="utf-8") == f"{spaced / 'source file.txt'}|doc-001"


FAILING_LLM = """
class Boom:
    model_id = "boom"
    settings = {}
    def complete(self, prompt):
        raise RuntimeError("llm down")

def make():
    return Boom()
"""


def test_rerun_into_existing_out_starts_clean(tmp_path):
    rc, out = _run(tmp_path, "--benchmark", str(TINY), "--conditions", "B0", "--reps", "1")
    assert rc == 0
    # Same --out again with a failing LLM: B0 documents must not be scored from the previous run's .ttl.
    bad = tmp_path / "boom_llm.py"
    bad.write_text(FAILING_LLM, encoding="utf-8")
    rc = main(["eval", "run", "--out", str(out), "--llm", f"{bad}:make", "--resamples", "50",
               "--benchmark", str(TINY), "--conditions", "B0", "--reps", "1"])
    assert rc == 0
    b0 = json.loads((out / "results" / "B0.rep1.json").read_text())
    assert set(b0["run"]["errors"]) == {"doc-001", "doc-002"}
    assert b0["documents"]["doc-001"]["derived"]["failed"] == 1.0
    assert b0["documents"]["doc-001"]["triples"]["with_types"]["f1"] == 0.0     # not the stale first-run graph


def test_pipeline_rerun_into_existing_out_does_not_hit_run_exists(tmp_path):
    ext = tmp_path / "kg_extractor.py"
    ext.write_text(KG_EXTRACTOR, encoding="utf-8")
    out = tmp_path / "out"
    argv = ["eval", "run", "--out", str(out), "--extractor", f"{ext}:extract", "--resamples", "50",
            "--benchmark", str(IDENT), "--conditions", "Full", "--reps", "1"]
    assert main(argv) == 0 and main(argv) == 0
    full = json.loads((out / "results" / "Full.rep1.json").read_text())
    assert full["run"]["errors"] == {}


DUP_EXTRACTOR = KG_EXTRACTOR.replace("Nyatapola Temple", "Pashupatinath Temple")


def test_diff_gate_failure_is_recorded_separately_from_pipeline_failure(tmp_path):
    ext = tmp_path / "dup_extractor.py"
    ext.write_text(DUP_EXTRACTOR, encoding="utf-8")
    out = tmp_path / "out"
    rc = main(["eval", "run", "--out", str(out), "--extractor", f"{ext}:extract", "--resamples", "50",
               "--benchmark", str(IDENT), "--conditions", "Full", "--reps", "1",
               "--snapshot", str(IDENT / "snapshot.nt")])
    assert rc == 0
    res = json.loads((out / "results" / "Full.rep1.json").read_text())
    d = res["documents"]["doc-101"]["derived"]
    assert d["diff_gate_failed"] == 1.0 and d["suspected_duplicates"] >= 1   # duplicates were detected ...
    assert d["failed"] == 0.0 and d["success"] == 1.0                        # ... but 02/03/04 completed and were scored
    assert res["run"]["errors"] == {}


def test_documents_without_triples_have_no_hallucination_or_wrong_rate(tmp_path):
    bad = tmp_path / "boom_llm.py"
    bad.write_text(FAILING_LLM, encoding="utf-8")
    out = tmp_path / "out"
    rc = main(["eval", "run", "--out", str(out), "--llm", f"{bad}:make", "--resamples", "50",
               "--benchmark", str(TINY), "--conditions", "B0", "--reps", "1"])
    assert rc == 0
    res = json.loads((out / "results" / "B0.rep1.json").read_text())
    d = res["documents"]["doc-001"]["derived"]
    assert d["hallucinated_rate"] is None and d["wrong_rate"] is None
    t2 = json.loads((out / "tables.json").read_text())["T2"]["B0"]["cells"]
    assert t2["Hallucinated-triple rate"] is None                      # not a perfect 0.000


PROV_EXTRACTOR = KG_EXTRACTOR + """
    from run_workspace import RunWorkspace
    RunWorkspace.find(job.run_dir).record_extraction_provenance(
        {"model_id": "agent-model", "model_version": "2026-01", "sampling": {"temperature": 0.2}})
"""


def test_run_json_records_stage1_provenance_and_llm_seed(tmp_path):
    ext = tmp_path / "prov_extractor.py"
    ext.write_text(PROV_EXTRACTOR, encoding="utf-8")
    stub = tmp_path / "seeded_llm.py"
    stub.write_text(STUB.replace('settings = {"temperature": 0.0}', 'settings = {"temperature": 0.0}\n    seed = 7'),
                    encoding="utf-8")
    out = tmp_path / "out"
    rc = main(["eval", "run", "--out", str(out), "--extractor", f"{ext}:extract", "--llm", f"{stub}:make",
               "--resamples", "50", "--benchmark", str(IDENT), "--conditions", "Full,B0", "--reps", "1"])
    assert rc == 0
    meta = json.loads((out / "run.json").read_text())
    assert meta["llm"]["seed"] == 7
    prov = meta["extraction_provenance"]["Full"]["rep1"]
    assert set(prov) == {"doc-101", "doc-102"}
    assert prov["doc-101"]["model_id"] == "agent-model" and prov["doc-101"]["sampling"]["temperature"] == 0.2
    assert "B0" not in meta["extraction_provenance"]
    res = json.loads((out / "results" / "Full.rep1.json").read_text())
    assert res["run"]["extraction_provenance"]["doc-102"]["model_version"] == "2026-01"


def test_t2_headline_is_micro_and_counts_failed_or_empty_documents(tmp_path):
    bad = tmp_path / "boom_llm.py"
    bad.write_text(FAILING_LLM, encoding="utf-8")
    rc, out = _run(tmp_path, "--benchmark", str(TINY), "--conditions", "Full,B0", "--reps", "1")
    assert rc == 0
    tables = json.loads((out / "tables.json").read_text())
    full = json.loads((out / "results" / "Full.rep1.json").read_text())
    cells = tables["T2"]["Full"]["cells"]
    assert cells["Triple F1"]["mean"] == pytest.approx(full["triples"]["with_types"]["micro"]["f1"])
    assert cells["Triple F1 (macro)"]["mean"] == pytest.approx(full["triples"]["with_types"]["macro"]["f1"])
    # Full fails both tiny documents at Stage 1 (the fixture containers carry evidence_span / time-span text,
    # which the extraction schema rejects); the column must count those failures, not hide them.
    assert cells["Failed or empty docs"]["mean"] == len(full["run"]["errors"]) == 2
    rc = main(["eval", "run", "--out", str(out), "--llm", f"{bad}:make", "--resamples", "50",
               "--benchmark", str(TINY), "--conditions", "B0", "--reps", "1"])
    b0 = json.loads((out / "tables.json").read_text())["T2"]["B0"]["cells"]
    assert b0["Failed or empty docs"]["mean"] == 2                    # both dev documents, shown, not skipped
    assert "Failed or empty docs" in (out / "tables.md").read_text(encoding="utf-8")
