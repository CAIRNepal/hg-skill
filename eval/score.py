"""Benchmark scorer: score system outputs against gold by content, never by URI string.

Public API: score_path(gold, system) -> dict (metrics JSON); score_documents(gold, system) -> list[DocumentResult];
score_document(gold_doc, system_doc) -> DocumentResult; score_results(results) -> dict.

Extension points for later metrics: each metric family adds a key to `DocumentResult.metrics`
(computed from `alignment`, which carries gold<->system pairs) and an aggregator to `AGGREGATORS`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from eval import attr_date_rel
from eval.align import Alignment, Item, align
from eval.gold import GoldDocument, load_benchmark, load_gold
from eval.system import SystemDocument, find_document_output, load_system_document, span_of

SCHEMA_VERSION = "1"


@dataclass
class DocumentResult:
    doc_id: str
    gold: GoldDocument
    system: SystemDocument | None            # None when the system produced nothing for this document
    alignment: Alignment
    metrics: dict = field(default_factory=dict)   # metric family -> per-document values

    @property
    def missing_system_output(self) -> bool:
        return self.system is None


def prf(tp: int, fp: int, fn: int) -> dict:
    """P/R/F1 from counts. Rule for empty cases (eval/RUNNER.md, "Aggregation"): nothing in the gold and nothing
    predicted (0, 0, 0) is perfect agreement, P = R = F1 = 1.0, so a document with nothing to find does not drag
    a macro average down. Otherwise an empty denominator gives 0.0 (no predictions: P = 0; no gold: R = 0)."""
    if tp == fp == fn == 0:
        return {"tp": 0, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0, "f1": 1.0}
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r, "f1": f}


def gold_item(e) -> Item:
    return Item(ref=e.id, collection=e.collection, label=e.label, span=span_of(e.record),
                alt_labels=tuple(e.acceptable_alternatives.get("name", [])), record=e.record)


def _view(item: Item) -> dict:
    return {"id": item.ref, "collection": item.collection, "label": item.label}


def _entity_mode(al: Alignment, optional: set, strict: bool) -> dict:
    """Count one mode. Optional gold entities count neither for nor against the system."""
    tp, matched_g, matched_p = 0, set(), set()
    for pr in al.pairs:
        if pr.gold.ref in optional:
            matched_g.add(pr.gold.ref)
            matched_p.add(id(pr.pred))
        elif pr.exact or not strict:
            tp += 1
            matched_g.add(pr.gold.ref)
            matched_p.add(id(pr.pred))
    all_gold = [pr.gold for pr in al.pairs] + al.unmatched_gold
    miss_g = [g for g in all_gold if g.ref not in matched_g and g.ref not in optional]
    all_pred = [pr.pred for pr in al.pairs] + al.unmatched_pred
    miss_p = [p for p in all_pred if id(p) not in matched_p]
    out = prf(tp, len(miss_p), len(miss_g))
    out["unmatched_gold"] = [_view(g) for g in miss_g]
    out["unmatched_predicted"] = [_view(p) for p in miss_p]
    return out


def score_document(gold: GoldDocument, system: SystemDocument | None) -> DocumentResult:
    al = align([gold_item(e) for e in gold.entities], list(system.items) if system else [])
    optional = {e.id for e in gold.entities if e.optional}
    res = DocumentResult(gold.doc_id, gold, system, al)
    res.metrics["entity"] = {
        "strict": _entity_mode(al, optional, True),
        "relaxed": _entity_mode(al, optional, False),
        "alignments": [{"gold": pr.gold.ref, "predicted": pr.pred.ref, "weight": round(pr.weight, 4),
                        "label_exact": pr.exact} for pr in al.pairs],
    }
    res.metrics.update(attr_date_rel.compute(res))
    from eval.triples import score_triples
    res.metrics["triples"] = score_triples(gold, system, al)
    return res


def _aggregate_entity(results: list) -> dict:
    out = {}
    for mode in ("strict", "relaxed"):
        rows = [r.metrics["entity"][mode] for r in results]
        micro = prf(sum(x["tp"] for x in rows), sum(x["fp"] for x in rows), sum(x["fn"] for x in rows))
        n = len(rows) or 1
        macro = {k: sum(x[k] for x in rows) / n for k in ("precision", "recall", "f1")}
        out[mode] = {"micro": micro, "macro": macro}
    return out


# metric family -> function(list[DocumentResult]) -> aggregate dict. Later tickets register here.
def _aggregate_triples(results: list) -> dict:
    from eval.triples import aggregate_triples
    return aggregate_triples(results)


AGGREGATORS = {"entity": _aggregate_entity, "triples": _aggregate_triples, **attr_date_rel.AGGREGATORS}


def score_results(results: list) -> dict:
    docs = {r.doc_id: {"missing_system_output": r.missing_system_output, **r.metrics} for r in results}
    return {"schema_version": SCHEMA_VERSION, "documents": docs,
            **{fam: v for fam, agg in AGGREGATORS.items() if (v := agg(results)) is not None}}


def score_documents(gold_path, system_path, snapshot=None, seed=0, share=0.3) -> list:
    """Score a benchmark directory (or one gold document directory) against a system output path."""
    gold_path, system_path = Path(gold_path), Path(system_path)
    if (gold_path / "gold.json").is_file():
        return [score_document(load_gold(gold_path), load_system_document(system_path))]
    results = []
    for g in load_benchmark(gold_path):
        found = find_document_output(system_path, g.doc_id)
        results.append(score_document(g, load_system_document(found) if found else None))
    if snapshot:
        identity.attach_identity(results, snapshot, seed, share)
    return results


def score_path(gold_path, system_path, **identity_opts) -> dict:
    return score_results(score_documents(gold_path, system_path, **identity_opts))


from eval import identity  # noqa: E402  (registers AGGREGATORS['identity'])
