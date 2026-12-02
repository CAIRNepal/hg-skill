"""Gold incompleteness by pooling (TREC style; evals_plan E1).

Export every unmatched prediction from several systems as a blinded, seed-shuffled adjudication file;
import the annotator's judgments so supported items join the gold for every system at once.

Public API:
  export_pool(gold, systems, seed) -> (adjudication, key)   blinded file + unblinded key (item_id -> systems)
  import_pool(gold, adjudication, key=None) -> summary      additive update of gold.json and sidecar.json
  item_id(doc_id, collection, label, span) -> str           stable id, identical across systems and seeds
CLI: `hg eval pool export|import` (see src/hg/cli.py).

Adjudication item: {item_id, doc_id, collection, label, claim, evidence_span, judgment}; judgment is
null (pending), "supported" or "unsupported". A supported item needs an evidence_span (gold requires one),
so predictions without a span (bare Turtle) can be adjudicated but not imported.
"""
from __future__ import annotations

import hashlib
import json
import random
import shutil
import tempfile
from pathlib import Path

from eval.align import fold
from eval.gold import CORE_COLLECTIONS, GoldError, load_benchmark, load_gold
from eval.score import score_documents

SCHEMA_VERSION = "1"
JUDGMENTS = ("supported", "unsupported")


def item_id(doc_id: str, collection: str, label: str, span) -> str:
    raw = json.dumps([doc_id, collection, fold(label), list(span) if span else None], ensure_ascii=False)
    return "pool-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _span_dict(span):
    return {"page_number": span[0], "paragraph_span": [span[1], span[2]]} if span else None


def export_pool(gold, systems, seed: int = 0):
    """Pool unmatched predictions of all `systems` (paths) against `gold`. Returns (adjudication, key)."""
    pooled: dict = {}
    for system in systems:
        for res in score_documents(gold, system):
            for p in res.alignment.unmatched_pred:
                iid = item_id(res.doc_id, p.collection, p.label, p.span)
                entry = pooled.setdefault(iid, {
                    "item_id": iid, "doc_id": res.doc_id, "collection": p.collection, "label": p.label,
                    "claim": f"{p.label} ({p.collection})", "evidence_span": _span_dict(p.span),
                    "judgment": None, "_systems": set()})
                entry["_systems"].add(Path(system).name)
    rows = [pooled[k] for k in sorted(pooled)]
    random.Random(seed).shuffle(rows)
    key = {"schema_version": SCHEMA_VERSION, "seed": seed,
           "items": {r["item_id"]: {"systems": sorted(r["_systems"])} for r in rows}}
    items = [{k: v for k, v in r.items() if k != "_systems"} for r in rows]
    return {"schema_version": SCHEMA_VERSION, "seed": seed, "items": items}, key


def _write_json(path: Path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _doc_dirs(gold) -> dict:
    gold = Path(gold)
    if (gold / "gold.json").is_file():
        return {gold.name: gold}
    return {d.doc_id: d.path for d in load_benchmark(gold)}


def import_pool(gold, adjudication: dict, key: dict | None = None) -> dict:
    """Add supported items to the gold Container and sidecar of their document. Idempotent."""
    items = adjudication.get("items", [])
    problems = [f"{i.get('item_id')}: judgment must be one of {list(JUDGMENTS)} or null, got {i.get('judgment')!r}"
                for i in items if i.get("judgment") not in (None, *JUDGMENTS)]
    dirs = _doc_dirs(gold)
    for i in items:
        if i.get("judgment") == "supported":
            if i.get("doc_id") not in dirs:
                problems.append(f"{i['item_id']}: unknown document '{i.get('doc_id')}'")
            if not i.get("evidence_span"):
                problems.append(f"{i['item_id']}: supported item has no evidence_span, cannot enter the gold")
            if i.get("collection") not in CORE_COLLECTIONS:
                problems.append(f"{i['item_id']}: collection {i.get('collection')!r} is not one of {list(CORE_COLLECTIONS)}")
    if problems:
        raise GoldError(problems)
    seed = adjudication.get("seed")
    summary = {"added": [], "already_present": [], "unsupported": 0, "pending": 0}
    touched: dict = {}
    for i in items:
        j = i.get("judgment")
        if j is None:
            summary["pending"] += 1
        elif j == "unsupported":
            summary["unsupported"] += 1
        else:
            d = dirs[i["doc_id"]]
            doc = touched.setdefault(i["doc_id"], {
                "dir": d, "container": _read_json(d / "gold.json"), "sidecar": _read_json(d / "sidecar.json")})
            eid = "heritageGraph:" + i["item_id"]
            if eid in doc["sidecar"]["entities"]:
                summary["already_present"].append(i["item_id"])
                continue
            doc["container"].setdefault(i["collection"], []).append({
                "id": eid, "name": i["label"], "sensitivity": "public", "evidence_span": i["evidence_span"]})
            systems = (key or {}).get("items", {}).get(i["item_id"], {}).get("systems", [])
            doc["sidecar"]["entities"][eid] = {
                "identity": {"nil": True, "cluster_id": "cl-" + i["item_id"]},
                "pooled": {"item_id": i["item_id"], "seed": seed, "systems": systems}}
            summary["added"].append(i["item_id"])
    # Validate every updated document in a scratch copy first: nothing is written unless all of them load.
    with tempfile.TemporaryDirectory(prefix="hg-pool-") as tmp:
        for doc_id, doc in touched.items():
            scratch = Path(tmp) / doc_id
            shutil.copytree(doc["dir"], scratch)
            _write_json(scratch / "gold.json", doc["container"])
            _write_json(scratch / "sidecar.json", doc["sidecar"])
            load_gold(scratch)
    for doc in touched.values():
        _write_json(doc["dir"] / "gold.json", doc["container"])
        _write_json(doc["dir"] / "sidecar.json", doc["sidecar"])
    return summary
