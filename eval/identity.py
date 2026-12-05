"""Identity metrics (E3): link accuracy, false merge / split, NIL P/R/F1, diff gate, review queue.

Runs the real Stage 2 resolution (`resolve_container_entities`) and Stage 5 diff (`compute_diff`)
over each system Container against a frozen snapshot S and against S-minus: S with the triples of a
seeded random share of the gold in-KG entities removed. For removed entities the correct answer is
NIL, so a link to a look-alike neighbour is a false merge. `confidence` is a constant and is
deliberately neither reported nor calibrated.

Public API: build_s_minus, attach_identity, aggregate_identity. Importing this module registers the
"identity" family in `eval.score.AGGREGATORS`; `attach_identity` fills `DocumentResult.metrics["identity"]`.

Definitions (per aligned, non-optional gold entity; truth = gold kg_uri if still in the snapshot, else NIL;
external_id counts as NIL for the KG, because batch mode never links to external authorities):
  correct link   system linked to the truth URI
  false merge    system linked to the wrong URI, or linked an entity whose truth is NIL; also two gold
                 entities of different clusters sharing one minted URI
  false split    system minted a new entity although the truth is in the snapshot
  NIL class      positive = "system minted new": tp = truth NIL and minted, fp = truth in KG and minted,
                 fn = truth NIL and linked
  diff gate      Stage 5 `suspected_duplicates` vs gold false splits (by entity subject URI)
  review queue   rate = queued / evaluated; a queued entity "needed a human" when its gold is in the
                 snapshot (a split to repair) or its gold identity is flagged ambiguous
Gold entities the extraction missed (unaligned) are skipped: that is an extraction error (E1).
Stage 2 resolution status: only `linked` is a link. `local` and `ambiguous` (several mirror or gazetteer
candidates, staged for review with a locally minted uri) are both "minted"; `ambiguous` is also counted.
Turtle-only systems (B0/B1) have no resolution records, so they are not scored here: that would need reading
identity decisions from the graph (a subject that is a snapshot URI, or owl:sameAs / skos:exactMatch to one)
instead of re-running Stage 2.
"""
from __future__ import annotations

import copy
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for _d in (REPO_ROOT / "src", REPO_ROOT / "skills" / "common",
           REPO_ROOT / "skills" / "02_heritage-entity-resolution" / "scripts",
           REPO_ROOT / "skills" / "05_heritage-diff" / "scripts"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from eval import gold as _gold  # noqa: E402
from eval.score import AGGREGATORS, prf  # noqa: E402
from hg.mirror import OxigraphMirror  # noqa: E402

COUNT_KEYS = ("evaluated", "n_in_kg", "correct_link", "false_merge", "false_split", "nil_tp", "nil_fp", "nil_fn",
              "gate_tp", "gate_fp", "gate_fn", "queued", "needed", "unaligned_gold", "ambiguous")


def _quads_about(store, uri: str) -> list:
    import pyoxigraph as ox
    node = ox.NamedNode(uri)
    return list(store.quads_for_pattern(node, None, None)) + list(store.quads_for_pattern(None, None, node))


def build_s_minus(snapshot, gold_uris, share: float = 0.3, seed: int = 0):
    """Return (mirror, removed_uris): the snapshot minus all triples of a seeded `share` of `gold_uris`.

    Only URIs present in the snapshot are candidates. The draw is over the sorted candidates, so it is
    reproducible for a seed. At least one is removed when share > 0 and any candidate exists.
    """
    mirror = OxigraphMirror(snapshot)
    present = sorted({u for u in gold_uris if _quads_about(mirror.store, u)})
    k = min(len(present), max(1, round(share * len(present)))) if present and share > 0 else 0
    removed = sorted(random.Random(seed).sample(present, k))
    for uri in removed:
        for q in _quads_about(mirror.store, uri):
            mirror.store.remove(q)
    return mirror, removed


def _div(a, b) -> float:
    return a / b if b else 0.0


def _rates(c: dict) -> dict:
    return {
        **c,
        "link_accuracy": _div(c["correct_link"], c["n_in_kg"]),
        "false_merge_rate": _div(c["false_merge"], c["evaluated"]),
        "false_split_rate": _div(c["false_split"], c["n_in_kg"]),
        "nil": prf(c["nil_tp"], c["nil_fp"], c["nil_fn"]),
        "diff_gate": prf(c["gate_tp"], c["gate_fp"], c["gate_fn"]),
        "review_queue": {"queued": c["queued"], "evaluated": c["evaluated"], "needed": c["needed"],
                         "rate": _div(c["queued"], c["evaluated"]), "precision": _div(c["needed"], c["queued"])},
    }


def _empty() -> dict:
    return {k: 0 for k in COUNT_KEYS}


def _stage2_and_5(container: dict, mirror: OxigraphMirror, workdir: Path):
    """Run Stage 2 resolution, then Stage 5 diff on the mapped graph. Returns (resolved, queue, report)."""
    from diff_graph import compute_diff
    from resolve_entities import resolve_container_entities

    out = resolve_container_entities(copy.deepcopy(container), gazetteers_dir=None, query_network=False,
                                     mirror=mirror)
    resolved = out["data"]
    graph_input = copy.deepcopy(resolved)
    for col in _gold.CORE_COLLECTIONS:           # a linked entity adopts the KG URI as its subject
        for rec in graph_input.get(col) or []:
            res = rec.get("resolution") if isinstance(rec, dict) else None
            if isinstance(res, dict) and res.get("status") == "linked" and res.get("uri"):
                rec["id"] = res["uri"]
    src, ttl = workdir / "resolved.json", workdir / "graph.ttl"
    src.write_text(json.dumps(graph_input), encoding="utf-8")
    r = subprocess.run([sys.executable, str(_gold.MAPPER), str(src), "--mapping", str(_gold.MAPPING),
                        "--out", str(ttl)], capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0 or not ttl.exists():
        raise RuntimeError(f"mapper failed: {(r.stderr or r.stdout).strip()}")
    return resolved, out["review_queue"], compute_diff(ttl, mirror)


def _record_by_id(container: dict) -> dict:
    return {str(r.get("id")): r for col in _gold.CORE_COLLECTIONS for r in container.get(col) or []
            if isinstance(r, dict)}


def _condition(res, mirror: OxigraphMirror, resolve_mirror: OxigraphMirror | None = None) -> dict:
    """Identity counts for one document under one snapshot.

    `mirror` defines the truth; `resolve_mirror` (default: the same) is what the system may resolve against."""
    c = _empty()
    sysdoc = res.system
    if sysdoc is None or sysdoc.container is None:
        return {**_rates(c), "evaluated_system": False}
    with tempfile.TemporaryDirectory() as td:
        resolved, queue, report = _stage2_and_5(sysdoc.container, resolve_mirror or mirror, Path(td))
    by_id = _record_by_id(resolved)
    queued = {str(q.get("id")) for q in queue}
    suspected = {d["uri"] for d in report["suspected_duplicates"]}
    gold_by_id = {e.id: e for e in res.gold.entities}
    c["unaligned_gold"] = len(res.alignment.unmatched_gold)
    minted_by_uri, entities = {}, []
    for pr in res.alignment.pairs:
        g = gold_by_id[pr.gold.ref]
        if g.optional:
            continue
        rec = by_id.get(pr.pred.ref) or {}
        r = rec.get("resolution") or {}
        status = r.get("status") or ("linked" if r.get("uri") else "local")   # the Stage 3 mapper's default
        linked = r.get("uri") if status == "linked" else None     # local / ambiguous: minted, not linked
        c["ambiguous"] += status == "ambiguous"
        truth = g.kg_uri if g.kg_uri and mirror.check_exact_uri(g.kg_uri) else None
        subject = OxigraphMirror.expand_uri(str(rec.get("id", "")))
        c["evaluated"] += 1
        c["n_in_kg"] += truth is not None
        if truth and linked and mirror.get_canonical_uri(linked) == mirror.get_canonical_uri(truth):
            kind = "correct_link"
        elif linked:
            kind = "false_merge"
        elif truth:
            kind = "false_split"
        else:
            kind = "correct_nil"
        if kind in ("correct_link", "false_merge", "false_split"):
            c[kind] += 1
        c["nil_tp"] += kind == "correct_nil"
        c["nil_fp"] += kind == "false_split"
        c["nil_fn"] += kind == "false_merge" and truth is None
        if kind == "false_split":
            c["gate_tp"] += subject in suspected
            c["gate_fn"] += subject not in suspected
        elif subject in suspected:
            c["gate_fp"] += 1
        if str(pr.pred.ref) in queued:
            c["queued"] += 1
            c["needed"] += truth is not None or (g.ambiguous or {}).get("category") == "identity"
        if not linked and r.get("uri"):        # no resolution record: no minted URI to share
            prior = minted_by_uri.setdefault(r.get("uri"), g.cluster_id)
            if prior != g.cluster_id and kind != "false_merge":   # two clusters collapsed into one minted entity
                c["false_merge"] += 1
                kind = "false_merge"
        entities.append({"gold": g.id, "predicted": pr.pred.ref, "outcome": kind})
    return {**_rates(c), "evaluated_system": True, "entities": entities}


def attach_identity(results: list, snapshot, seed: int = 0, share: float = 0.3, use_kg: bool = True) -> None:
    """Fill `res.metrics["identity"]` for every document under S and S-minus.

    The S-minus draw is made once over the gold in-KG entities of the whole benchmark.
    `use_kg=False` (A-noKG): truth still comes from S / S-minus, but the system resolves against an empty KG.
    """
    snapshot = Path(snapshot)
    s_mirror = OxigraphMirror(snapshot)
    in_kg = sorted({e.kg_uri for r in results for e in r.gold.entities if e.kg_uri and not e.optional
                    and s_mirror.check_exact_uri(e.kg_uri)})
    m_mirror, removed = build_s_minus(snapshot, in_kg, share, seed)
    empty = None if use_kg else OxigraphMirror()
    for res in results:
        res.metrics["identity"] = {
            "S": _condition(res, s_mirror, empty),
            "S_minus": _condition(res, m_mirror, empty),
            "s_minus": {"seed": seed, "share": share, "removed": removed},
        }


def aggregate_identity(results: list):
    """Pooled (micro) identity metrics over documents; None when identity was not attached."""
    rows = [r.metrics["identity"] for r in results if "identity" in r.metrics]
    if not rows:
        return None
    out = {"s_minus": rows[0]["s_minus"]}
    for cond in ("S", "S_minus"):
        total = _empty()
        for row in rows:
            for k in COUNT_KEYS:
                total[k] += row[cond][k]
        out[cond] = _rates(total)
    return out


AGGREGATORS["identity"] = aggregate_identity
