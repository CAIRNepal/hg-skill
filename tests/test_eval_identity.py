"""hg eval score --snapshot: identity metrics under S and S-minus (issue #68). Seam: the `hg eval score` command."""
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from hg.cli import main  # noqa: E402

BENCH = REPO_ROOT / "eval" / "fixtures" / "identity_benchmark"
SNAPSHOT = BENCH / "snapshot.nt"
HG = "https://cair-nepal.org/heritagegraph/"
SEED_REMOVES_PASHUPATINATH = 5
SEED_REMOVES_NYATAPOLA = 0


def score(tmp_path, seed=SEED_REMOVES_PASHUPATINATH, share=0.3, name="m.json", snapshot=SNAPSHOT):
    out = tmp_path / name
    argv = ["eval", "score", "--gold", str(BENCH), "--system", str(BENCH), "--out", str(out)]
    if snapshot is not None:
        argv += ["--snapshot", str(snapshot), "--seed", str(seed), "--s-minus-share", str(share)]
    assert main(argv) == 0
    return json.loads(out.read_text(encoding="utf-8"))


def approx(x):
    return pytest.approx(x, abs=1e-4)


def test_identity_family_absent_without_snapshot(tmp_path):
    assert "identity" not in score(tmp_path, snapshot=None)


def test_identity_under_full_snapshot(tmp_path):
    s = score(tmp_path)["identity"]["S"]
    assert (s["n_in_kg"], s["correct_link"], s["false_split"], s["false_merge"]) == (3, 2, 1, 0)
    assert s["link_accuracy"] == approx(2 / 3)
    assert s["false_split_rate"] == approx(1 / 3)
    assert s["false_merge_rate"] == 0
    # NIL class: Changu is correctly NIL; the split Pashupatinath was wrongly called NIL
    nil = s["nil"]
    assert (nil["tp"], nil["fp"], nil["fn"]) == (1, 1, 0)
    assert nil["precision"] == approx(0.5) and nil["recall"] == approx(1.0)


def test_diff_gate_catches_the_false_split(tmp_path):
    gate = score(tmp_path)["identity"]["S"]["diff_gate"]
    assert (gate["tp"], gate["fp"], gate["fn"]) == (1, 0, 0)
    assert gate["precision"] == 1.0 and gate["recall"] == 1.0


def test_review_queue_rate_and_precision(tmp_path):
    q = score(tmp_path)["identity"]["S"]["review_queue"]
    assert (q["queued"], q["evaluated"], q["needed"]) == (2, 4, 1)
    assert q["rate"] == approx(0.5)
    assert q["precision"] == approx(0.5)


def test_false_merge_under_s_minus_is_counted(tmp_path):
    ident = score(tmp_path)["identity"]
    assert ident["s_minus"]["removed"] == [HG + "struct-pashupatinath"]
    m = ident["S_minus"]
    # the removed entity is NIL now; the twin with the same label absorbs it
    assert m["false_merge"] == 1 and m["false_merge_rate"] == approx(1 / 4)
    assert (m["n_in_kg"], m["correct_link"], m["false_split"]) == (2, 2, 0)
    assert (m["nil"]["tp"], m["nil"]["fn"], m["nil"]["fp"]) == (1, 1, 0)
    assert m["nil"]["recall"] == approx(0.5)


def test_s_minus_is_deterministic_and_seeded(tmp_path):
    a = score(tmp_path, name="a.json")["identity"]
    b = score(tmp_path, name="b.json")["identity"]
    assert a == b
    other = score(tmp_path, seed=SEED_REMOVES_NYATAPOLA, name="c.json")["identity"]
    assert other["s_minus"]["removed"] == [HG + "struct-nyatapola"]
    # removing Nyatapola makes it NIL and the system correctly mints new: no false merge
    assert other["S_minus"]["false_merge"] == 0


def test_share_controls_how_many_are_removed(tmp_path):
    none = score(tmp_path, share=0.0, name="z.json")["identity"]["s_minus"]["removed"]
    allr = score(tmp_path, share=1.0, name="o.json")["identity"]["s_minus"]["removed"]
    assert none == [] and len(allr) == 3


def test_confidence_is_not_reported(tmp_path):
    assert "confidence" not in json.dumps(score(tmp_path)["identity"])


def test_ambiguous_resolution_counts_as_minted_not_linked(monkeypatch):
    """Stage 2 marks mirror-ambiguous entities `ambiguous` (with a locally minted uri). Identity scoring treats
    linked / local / ambiguous explicitly: only `linked` is a link; `ambiguous` and `local` are minted, and an
    entity without any resolution must not be mistaken for a shared minted URI."""
    sys.path.insert(0, str(REPO_ROOT))
    from types import SimpleNamespace as NS
    from eval import identity
    from eval.align import Alignment, Item, Pair

    K = HG + "struct-a"
    gold = [NS(id=i, optional=False, kg_uri=k, cluster_id=f"cl-{i}", ambiguous=None)
            for i, k in (("a", K), ("b", None), ("c", None), ("d", None), ("e", None))]
    resolved = {"structures": [
        {"id": "pa", "resolution": {"status": "ambiguous", "uri": HG + "local/a"}},
        {"id": "pb", "resolution": {"status": "ambiguous", "uri": HG + "local/b"}},
        {"id": "pc", "resolution": {"status": "local", "uri": HG + "local/c"}},
        {"id": "pd"}, {"id": "pe"}]}
    monkeypatch.setattr(identity, "_stage2_and_5", lambda *a: (resolved, [], {"suspected_duplicates": []}))
    mirror = NS(check_exact_uri=lambda u: u == K, get_canonical_uri=lambda u: u)
    pairs = [Pair(Item(g.id, "structures", g.id), Item("p" + g.id, "structures", g.id), 1.0, True) for g in gold]
    res = NS(system=NS(container={"structures": []}), gold=NS(entities=gold), alignment=Alignment(pairs, [], []))
    c = identity._condition(res, mirror)
    assert (c["false_split"], c["false_merge"], c["correct_link"]) == (1, 0, 0)
    assert c["ambiguous"] == 2
    assert [e["outcome"] for e in c["entities"]] == ["false_split"] + ["correct_nil"] * 4
