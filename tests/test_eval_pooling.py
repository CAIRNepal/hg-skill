"""Pooling (issue #71): blinded export of unmatched predictions and import of adjudication judgments.
Seam: `hg eval pool export|import` and the `hg eval score` metrics they change."""
import json
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from hg.cli import main  # noqa: E402

FIXTURE = REPO_ROOT / "eval" / "fixtures" / "tiny_benchmark"
SYS_A, SYS_B = "alpha-system", "bravo-system"


def _systems(tmp_path):
    a, b = tmp_path / SYS_A, tmp_path / SYS_B
    shutil.copytree(FIXTURE, a)
    shutil.copytree(FIXTURE, b)
    pred = b / "doc-001" / "predicted.json"
    data = json.loads(pred.read_text(encoding="utf-8"))
    data["places"].append({"id": "heritageGraph:place-bhaktapur", "name": "Bhaktapur",
                           "evidence_span": {"page_number": 1, "paragraph_span": [1, 1]}})
    pred.write_text(json.dumps(data), encoding="utf-8")
    return a, b


def _gold(tmp_path):
    g = tmp_path / "gold"
    shutil.copytree(FIXTURE, g)
    return g


def _export(tmp_path, a, b, gold, seed, name):
    out, key = tmp_path / f"{name}.json", tmp_path / f"{name}.key.json"
    rc = main(["eval", "pool", "export", "--gold", str(gold), "--system", str(a), "--system", str(b),
               "--seed", str(seed), "--out", str(out), "--key", str(key)])
    assert rc == 0
    return out, key


def _score(tmp_path, gold, system, name):
    out = tmp_path / f"{name}.metrics.json"
    assert main(["eval", "score", "--gold", str(gold), "--system", str(system), "--out", str(out)]) == 0
    return json.loads(out.read_text(encoding="utf-8"))["entity"]["relaxed"]["micro"]


def test_export_is_deterministic_for_a_seed_and_differs_across_seeds(tmp_path):
    a, b = _systems(tmp_path)
    gold = _gold(tmp_path)
    one, _ = _export(tmp_path, a, b, gold, 7, "one")
    two, _ = _export(tmp_path, b, a, gold, 7, "two")   # system order must not matter
    assert one.read_text(encoding="utf-8") == two.read_text(encoding="utf-8")
    ids = lambda p: [i["item_id"] for i in json.loads(p.read_text(encoding="utf-8"))["items"]]
    assert sorted(ids(one)) == sorted(ids(_export(tmp_path, a, b, gold, 8, "three")[0]))
    assert ids(one) != ids(tmp_path / "three.json")
    items = json.loads(one.read_text(encoding="utf-8"))["items"]
    labels = {i["label"] for i in items}
    assert {"Kathmandu", "Bhaktapur", "Indra Jatra"} <= labels
    assert len(ids(one)) == len(set(ids(one)))           # pooled across systems: Kathmandu once


def test_export_leaks_no_system_labels(tmp_path):
    a, b = _systems(tmp_path)
    out, key = _export(tmp_path, a, b, _gold(tmp_path), 1, "adj")
    text = out.read_text(encoding="utf-8")
    assert SYS_A not in text and SYS_B not in text and "system" not in text.lower()
    assert SYS_A in key.read_text(encoding="utf-8")       # the key is the unblinded side file
    for item in json.loads(text)["items"]:
        assert item["evidence_span"] and item["claim"] and item["judgment"] is None


def test_import_adds_supported_items_and_raises_recall_for_every_predicting_system(tmp_path):
    a, b = _systems(tmp_path)
    gold = _gold(tmp_path)
    before = {n: _score(tmp_path, gold, s, f"b{n}") for n, s in (("a", a), ("b", b))}
    out, key = _export(tmp_path, a, b, gold, 3, "adj")
    adj = json.loads(out.read_text(encoding="utf-8"))
    for item in adj["items"]:
        item["judgment"] = "supported" if item["label"] == "Kathmandu" else "unsupported"
    out.write_text(json.dumps(adj), encoding="utf-8")
    assert main(["eval", "pool", "import", "--gold", str(gold), "--adjudication", str(out),
                 "--key", str(key)]) == 0
    after = {n: _score(tmp_path, gold, s, f"a{n}") for n, s in (("a", a), ("b", b))}
    for n in "ab":   # both systems predicted Kathmandu
        assert after[n]["tp"] == before[n]["tp"] + 1
        assert after[n]["fn"] == before[n]["fn"]
        assert after[n]["recall"] > before[n]["recall"]
    side = json.loads((gold / "doc-001" / "sidecar.json").read_text(encoding="utf-8"))
    pooled = [v["pooled"] for v in side["entities"].values() if "pooled" in v]
    assert len(pooled) == 1 and sorted(pooled[0]["systems"]) == [SYS_A, SYS_B] and pooled[0]["seed"] == 3
    # unsupported items did not enter the gold
    labels = [p["name"] for p in json.loads((gold / "doc-001" / "gold.json").read_text("utf-8"))["places"]]
    assert "Bhaktapur" not in labels and "Kathmandu" in labels


def test_round_trip_leaves_nothing_left_to_adjudicate_and_import_is_idempotent(tmp_path):
    a, b = _systems(tmp_path)
    gold = _gold(tmp_path)
    out, key = _export(tmp_path, a, b, gold, 5, "adj")
    adj = json.loads(out.read_text(encoding="utf-8"))
    for item in adj["items"]:
        item["judgment"] = "supported"
    out.write_text(json.dumps(adj), encoding="utf-8")
    args = ["eval", "pool", "import", "--gold", str(gold), "--adjudication", str(out)]
    assert main(args) == 0
    snapshot = (gold / "doc-001" / "gold.json").read_text(encoding="utf-8")
    assert main(args) == 0
    assert (gold / "doc-001" / "gold.json").read_text(encoding="utf-8") == snapshot
    again, _ = _export(tmp_path, a, b, gold, 5, "again")
    remaining = {i["label"] for i in json.loads(again.read_text(encoding="utf-8"))["items"]}
    assert not remaining & {"Kathmandu", "Bhaktapur"}     # absorbed into the gold, no longer unmatched
    for s in (a, b):
        assert _score(tmp_path, gold, s, "x")["precision"] > 0


def test_import_rejects_unknown_judgment(tmp_path):
    a, b = _systems(tmp_path)
    gold = _gold(tmp_path)
    out, _ = _export(tmp_path, a, b, gold, 1, "adj")
    adj = json.loads(out.read_text(encoding="utf-8"))
    adj["items"][0]["judgment"] = "maybe"
    out.write_text(json.dumps(adj), encoding="utf-8")
    assert main(["eval", "pool", "import", "--gold", str(gold), "--adjudication", str(out)]) == 1


def _snapshot(gold):
    return {p.relative_to(gold).as_posix(): p.read_bytes() for p in gold.rglob("*") if p.is_file()}


def _import_with(tmp_path, **changes):
    a, b = _systems(tmp_path)
    gold = _gold(tmp_path)
    out, _ = _export(tmp_path, a, b, gold, 1, "adj")
    adj = json.loads(out.read_text(encoding="utf-8"))
    for item in adj["items"]:
        item["judgment"] = "supported"
    adj["items"][0].update(changes)
    out.write_text(json.dumps(adj), encoding="utf-8")
    before = _snapshot(gold)
    rc = main(["eval", "pool", "import", "--gold", str(gold), "--adjudication", str(out)])
    return rc, gold, before


def test_import_rejects_non_core_collection_and_writes_nothing(tmp_path):
    rc, gold, before = _import_with(tmp_path, collection="place")      # typo for "places"
    assert rc == 1
    assert _snapshot(gold) == before


def test_import_that_would_make_gold_unloadable_writes_nothing(tmp_path):
    rc, gold, before = _import_with(tmp_path, evidence_span={"page_number": "one", "paragraph_span": "x"})
    assert rc == 1
    assert _snapshot(gold) == before
