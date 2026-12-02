"""hg eval score: attribute accuracy, date scoring and relation P/R/F1 (issue #66). Seam: `hg eval score`."""
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from hg.cli import main  # noqa: E402

FIXTURE = REPO_ROOT / "eval" / "fixtures" / "tiny_benchmark"


@pytest.fixture(scope="module")
def metrics(tmp_path_factory):
    out = tmp_path_factory.mktemp("m") / "metrics.json"
    assert main(["eval", "score", "--gold", str(FIXTURE), "--system", str(FIXTURE), "--out", str(out)]) == 0
    return json.loads(out.read_text(encoding="utf-8"))


def approx(x):
    return pytest.approx(x, abs=1e-4)


def test_all_three_families_reported_per_document(metrics):
    for doc in metrics["documents"].values():
        for fam in ("attribute", "date", "relation"):
            assert fam in doc


def test_attribute_accuracy_micro(metrics):
    a = metrics["attribute"]["micro"]
    # gold attributes on aligned entities: 3 (doc-001) + 2 (doc-002) + 3 (doc-003); only the partial name is wrong
    assert (a["correct"], a["total"]) == (7, 8)
    assert a["accuracy"] == approx(7 / 8)


def test_attribute_accuracy_per_document(metrics):
    d = metrics["documents"]
    assert d["doc-001"]["attribute"]["accuracy"] == approx(2 / 3)
    assert d["doc-002"]["attribute"]["accuracy"] == approx(1.0)


def test_not_stated_slot_with_value_is_hallucination(metrics):
    d = metrics["documents"]
    h1 = d["doc-001"]["attribute"]["hallucinated"]
    assert [(h["entity"], h["slot"]) for h in h1] == [("heritageGraph:struct-krishna-mandir", "has_architectural_style")]
    assert metrics["attribute"]["micro"]["hallucinated"] == 2


def test_date_verbatim_and_bounds(metrics):
    dt = metrics["documents"]["doc-001"]["date"]
    assert dt["gold_dates"] == 1
    assert dt["verbatim_correct"] == 1
    assert (dt["bounds_exact_correct"], dt["bounds_total"]) == (1, 2)
    assert dt["overlap_mean"] == approx(0.25)    # gold [1702,1703) vs predicted [1702,1706)


def test_invented_bounds_counted_separately(metrics):
    assert metrics["documents"]["doc-003"]["date"]["invented_bounds"] == 2
    assert metrics["documents"]["doc-001"]["date"]["invented_bounds"] == 0
    assert metrics["date"]["micro"]["invented_bounds"] == 2
    assert metrics["date"]["micro"]["verbatim_accuracy"] == approx(1.0)


def test_relation_prf(metrics):
    d = metrics["documents"]
    assert (d["doc-001"]["relation"]["tp"], d["doc-001"]["relation"]["fp"], d["doc-001"]["relation"]["fn"]) == (1, 0, 0)
    assert (d["doc-002"]["relation"]["tp"], d["doc-002"]["relation"]["fn"]) == (0, 1)
    # wrong slot name on aligned head and tail: one FP and one FN
    assert (d["doc-003"]["relation"]["fp"], d["doc-003"]["relation"]["fn"]) == (1, 1)
    mi = metrics["relation"]["micro"]
    assert (mi["tp"], mi["fp"], mi["fn"]) == (1, 1, 2)
    assert mi["precision"] == approx(0.5)
    assert mi["recall"] == approx(1 / 3)
