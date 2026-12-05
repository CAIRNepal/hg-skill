"""hg eval score: entity alignment and entity F1 (issue #64). Seam: the `hg eval score` command."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from hg.cli import main  # noqa: E402

FIXTURE = REPO_ROOT / "eval" / "fixtures" / "tiny_benchmark"
MAPPER = REPO_ROOT / "skills" / "03_heritage-rdf-mapper" / "scripts" / "map_to_rdf.py"
MAPPING = REPO_ROOT / "skills" / "03_heritage-rdf-mapper" / "assets" / "mappings" / "heritagegraph.yaml"


def score(tmp_path, gold=FIXTURE, system=FIXTURE, name="metrics.json"):
    out = tmp_path / name
    rc = main(["eval", "score", "--gold", str(gold), "--system", str(system), "--out", str(out)])
    assert rc == 0
    return json.loads(out.read_text(encoding="utf-8"))


def approx(x):
    return pytest.approx(x, abs=1e-4)


def test_relaxed_micro_and_macro_on_fixture(tmp_path):
    m = score(tmp_path)["entity"]["relaxed"]
    mi = m["micro"]
    assert (mi["tp"], mi["fp"], mi["fn"]) == (6, 2, 1)
    assert mi["precision"] == approx(6 / 8)
    assert mi["recall"] == approx(6 / 7)
    # macro: mean of per-document P/R/F1 (docs: 2/3,1 ; 2/3,2/3 ; 1,1)
    assert m["macro"]["precision"] == approx((2 / 3 + 2 / 3 + 1) / 3)
    assert m["macro"]["recall"] == approx((1 + 2 / 3 + 1) / 3)


def test_strict_is_lower_than_relaxed_on_partial_label(tmp_path):
    m = score(tmp_path)["entity"]["strict"]["micro"]
    assert (m["tp"], m["fp"], m["fn"]) == (5, 3, 2)
    assert m["f1"] == approx(2 * (5 / 8) * (5 / 7) / (5 / 8 + 5 / 7))


def test_unmatched_predictions_and_gold_are_listed(tmp_path):
    docs = score(tmp_path)["documents"]
    d1 = docs["doc-001"]["entity"]["relaxed"]
    assert [e["label"] for e in d1["unmatched_predicted"]] == ["Kathmandu"]
    assert d1["unmatched_gold"] == []
    d2 = docs["doc-002"]["entity"]["relaxed"]
    assert [e["label"] for e in d2["unmatched_gold"]] == ["Bhimsen Temple"]  # optional festival not listed as missed
    assert [e["label"] for e in d2["unmatched_predicted"]] == ["Indra Jatra"]  # wrong class
    s1 = docs["doc-001"]["entity"]["strict"]
    assert [e["label"] for e in s1["unmatched_gold"]] == ["Krishna Mandir"]
    assert sorted(e["label"] for e in s1["unmatched_predicted"]) == ["Kathmandu", "Krishna Mandir, Patan"]


def test_alignment_ignores_uri_strings(tmp_path):
    # doc-003 predicts a different URI for the same content; renaming every URI changes nothing
    sysdir = tmp_path / "sys"
    shutil.copytree(FIXTURE, sysdir)
    for p in sysdir.glob("doc-*/predicted.json"):
        p.write_text(p.read_text(encoding="utf-8").replace("heritageGraph:", "urn:other:"), encoding="utf-8")
    base = score(tmp_path, name="a.json")
    renamed = score(tmp_path, system=sysdir, name="b.json")
    assert base["entity"] == renamed["entity"]
    d3 = base["documents"]["doc-003"]["entity"]["strict"]
    assert d3["tp"] == 2 and d3["fp"] == 0 and d3["fn"] == 0


def test_acceptable_alternative_label_is_strict_match(tmp_path):
    sysdir = tmp_path / "sys"
    shutil.copytree(FIXTURE, sysdir)
    p = sysdir / "doc-001" / "predicted.json"
    p.write_text(p.read_text(encoding="utf-8").replace("Krishna Mandir, Patan", "Krishna Temple"), encoding="utf-8")
    d1 = score(tmp_path, system=sysdir)["documents"]["doc-001"]["entity"]["strict"]
    assert d1["tp"] == 2 and d1["fn"] == 0


def test_run_directory_and_bare_turtle_are_accepted(tmp_path):
    gold = FIXTURE / "doc-001"
    run = tmp_path / "run"
    run.mkdir()
    shutil.copy(gold / "predicted.json", run / "02_resolved.json")
    run_metrics = score(tmp_path, gold=gold, system=run, name="run.json")
    ttl = tmp_path / "pred.ttl"
    subprocess.run([sys.executable, str(MAPPER), str(gold / "predicted.json"), "--mapping", str(MAPPING),
                    "--out", str(ttl)], check=True, capture_output=True)
    ttl_metrics = score(tmp_path, gold=gold, system=ttl, name="ttl.json")
    for m in (run_metrics, ttl_metrics):
        mi = m["entity"]["relaxed"]["micro"]
        assert (mi["tp"], mi["fp"], mi["fn"]) == (2, 1, 0)


def test_missing_system_document_scores_as_empty(tmp_path):
    sysdir = tmp_path / "sys"
    shutil.copytree(FIXTURE, sysdir)
    shutil.rmtree(sysdir / "doc-003")
    m = score(tmp_path, system=sysdir)
    assert m["documents"]["doc-003"]["missing_system_output"] is True
    assert m["documents"]["doc-003"]["entity"]["relaxed"]["fn"] == 2


def test_alignment_keeps_a_strong_pair_over_two_sub_threshold_pairs():
    """Label-only weights (token Jaccard): w(A,P)=4/5=0.8, w(A,Q)=3/7~0.43, w(B,P)=2/5=0.4, w(B,Q)=0.
    Both weak pairs are below THRESHOLD (0.5) and sum to 0.83 > 0.8, but only the strong A-P pair may be matched."""
    sys.path.insert(0, str(REPO_ROOT))
    from eval.align import Item, align

    gold = [Item("A", "structures", "a b c d e"), Item("B", "structures", "a b y")]
    pred = [Item("P", "structures", "a b c d"), Item("Q", "structures", "c d e z w")]
    al = align(gold, pred)
    assert [(p.gold.ref, p.pred.ref) for p in al.pairs] == [("A", "P")]
    assert [g.ref for g in al.unmatched_gold] == ["B"] and [p.ref for p in al.unmatched_pred] == ["Q"]


def _align_mod():
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    import eval.align as a
    return a


def test_fold_keeps_devanagari_words_whole():
    a = _align_mod()
    assert a.fold("पशुपतिनाथ मन्दिर").split() == ["पशुपतिनाथ", "मन्दिर"]
    assert a.fold("Pāṭan  Durbār") == "patan durbar"          # Latin diacritics still fold


def test_generic_heritage_tokens_do_not_align_different_sites():
    a = _align_mod()
    gold = [a.Item("g1", "structures", "Ram Temple, Patan"), a.Item("g2", "structures", "Nyatapola Temple")]
    pred = [a.Item("p1", "structures", "Ram Temple, Kathmandu"), a.Item("p2", "structures", "Nyatapola")]
    al = a.align(gold, pred)
    assert [(p.gold.ref, p.pred.ref) for p in al.pairs] == [("g2", "p2")]


def test_align_threshold_is_a_parameter():
    a = _align_mod()
    gold, pred = [a.Item("g", "structures", "a b c")], [a.Item("p", "structures", "a b z")]   # Jaccard 0.5
    assert len(a.align(gold, pred, threshold=0.5).pairs) == 1
    assert a.align(gold, pred, threshold=0.6).pairs == []


def test_tune_threshold_sweeps_dev_split():
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from eval.tune_threshold import sweep
    rows = sweep(FIXTURE, FIXTURE, split="dev", taus=[0.3, 0.5, 0.95])
    assert [r["tau"] for r in rows] == [0.3, 0.5, 0.95]
    assert rows[0]["docs"] == 2 and all(0.0 <= r["f1"] <= 1.0 for r in rows)
    assert rows[-1]["tp"] <= rows[1]["tp"]          # a stricter tau never aligns more
