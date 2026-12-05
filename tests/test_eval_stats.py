"""Paired statistics report (issue #69). Seam: eval.stats.compare / compare_metrics and `hg eval compare`."""
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
for p in (REPO_ROOT, REPO_ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from eval.stats import compare, compare_metrics, holm  # noqa: E402
from hg.cli import main  # noqa: E402


def scores(vals):
    return {f"d{i}": v for i, v in enumerate(vals)}


def test_all_positive_differences_known_values():
    a, b = scores([1, 1, 1, 1]), scores([0, 0, 0, 0])
    for test in ("permutation", "wilcoxon"):
        r = compare(a, b, test=test, n_resamples=200, seed=1)
        assert r["n"] == 4 and r["mean_diff"] == 1.0
        assert (r["ci_low"], r["ci_high"]) == (1.0, 1.0)  # constant differences
        assert r["p_value"] == pytest.approx(2 / 16)  # only all-plus and all-minus are as extreme
    assert r["differences"] == {f"d{i}": 1.0 for i in range(4)}


def test_permutation_exact_mixed():
    # diffs 3, -1, 2: |sum| >= 4 for 4 of the 8 sign patterns
    r = compare(scores([3, 0, 2]), scores([0, 1, 0]), test="permutation", n_resamples=50, seed=0)
    assert r["p_value"] == pytest.approx(4 / 8)


def test_wilcoxon_exact_with_zero_dropped():
    # diffs 1, 2, 3, 0 -> zero dropped, ranks 1,2,3 all positive: p = 2/8
    r = compare(scores([1, 2, 3, 5]), scores([0, 0, 0, 5]), test="wilcoxon", n_resamples=50, seed=0)
    assert r["p_value"] == pytest.approx(0.25)
    assert r["n"] == 4


def test_seed_determinism_and_bootstrap_bounds():
    a = scores([0.9, 0.5, 0.7, 0.2, 0.8, 0.6])
    b = scores([0.4, 0.5, 0.1, 0.3, 0.2, 0.1])
    r1, r2 = compare(a, b, seed=7), compare(a, b, seed=7)
    assert r1 == r2
    diffs = list(r1["differences"].values())
    assert min(diffs) <= r1["ci_low"] <= r1["mean_diff"] <= r1["ci_high"] <= max(diffs)


def test_effect_size_dz():
    r = compare(scores([2, 4, 6]), scores([0, 0, 0]), n_resamples=50)
    assert r["effect_size_dz"] == pytest.approx(4 / 2)  # mean 4, sd 2


def test_holm_known_values():
    adj = holm({"x": 0.01, "y": 0.04, "z": 0.03})
    assert adj == {"x": pytest.approx(0.03), "z": pytest.approx(0.06), "y": pytest.approx(0.06)}
    assert holm({"a": 0.5})["a"] == 0.5
    assert holm({"a": 0.6, "b": 0.9}) == {"a": pytest.approx(1.0), "b": pytest.approx(1.0)}


def _doc(f1):
    return {"triples": {"f1": f1}, "entity": {"strict": {"f1": f1 / 2}}}


def test_compare_metrics_holm_over_primary_only():
    A = {"documents": {f"d{i}": _doc(v) for i, v in enumerate([1, 1, 1, 1])}}
    B = {"documents": {f"d{i}": _doc(v) for i, v in enumerate([0, 0, 0, 0])}}
    rep = compare_metrics(A, B, metrics=["triples.f1", "entity.strict.f1"], primary=["triples.f1"],
                          n_resamples=100, seed=3)
    assert rep["metrics"]["triples.f1"]["primary"] is True
    assert rep["metrics"]["triples.f1"]["p_adjusted"] == pytest.approx(0.125)
    assert rep["metrics"]["entity.strict.f1"]["primary"] is False
    assert "p_adjusted" not in rep["metrics"]["entity.strict.f1"]
    with pytest.raises(ValueError):
        compare_metrics(A, B, metrics=["triples.f1"], primary=["nope"])


def test_cli_exports_json(tmp_path):
    for name, vals in (("a", [1, 1, 1, 1]), ("b", [0, 0, 0, 0])):
        (tmp_path / f"{name}.json").write_text(json.dumps(
            {"documents": {f"d{i}": _doc(v) for i, v in enumerate(vals)}}), encoding="utf-8")
    out = tmp_path / "cmp.json"
    assert main(["eval", "compare", "--a", str(tmp_path / "a.json"), "--b", str(tmp_path / "b.json"),
                 "--metric", "triples.f1", "--primary", "triples.f1", "--resamples", "100",
                 "--seed", "5", "--out", str(out)]) == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    m = rep["metrics"]["triples.f1"]
    assert m["differences"] == {f"d{i}": 1.0 for i in range(4)}
    assert m["p_adjusted"] == pytest.approx(0.125)
    assert main(["eval", "compare", "--a", str(tmp_path / "a.json"), "--b", str(tmp_path / "missing.json"),
                 "--metric", "triples.f1"]) == 1


def test_unpaired_documents_raise_instead_of_being_dropped():
    with pytest.raises(ValueError, match="unpaired"):
        compare({"d0": 1.0, "d1": 0.5}, {"d0": 0.0}, n_resamples=10)
    with pytest.raises(ValueError, match="d2"):
        compare_metrics({"documents": {"d0": {"f1": 1.0}, "d2": {"f1": 0.2}}},
                        {"documents": {"d0": {"f1": 0.0}, "d2": {}}}, metrics=["f1"], n_resamples=10)


def test_prf_of_nothing_against_nothing_is_perfect():
    from eval.score import prf
    assert prf(0, 0, 0) == {"tp": 0, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0, "f1": 1.0}
    assert prf(0, 0, 3)["precision"] == 0.0 and prf(0, 2, 0)["recall"] == 0.0
