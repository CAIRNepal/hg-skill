"""Sweep the entity-alignment threshold tau on a tuning split and print alignment F1 per tau.

    python -m eval.tune_threshold --gold BENCHMARK --system SYSTEM_ROOT [--split dev] [--taus 0.3,0.4,0.5]

Alignment F1 here is the relaxed entity F1 at that tau: an aligned (gold, predicted) pair is a true positive,
unaligned gold entities are false negatives and unaligned predictions false positives; optional gold
entities count neither way (the scorer's rules, eval.score). Counts are pooled over the split's documents.
Choose tau on dev (the plan puts thresholds on dev/validation), then freeze it in eval.align.THRESHOLD.
Never run this on the test split; it is refused.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from eval.align import align
from eval.gold import load_gold
from eval.splits import select_split
from eval.system import find_document_output, load_system_document

DEFAULT_TAUS = tuple(round(0.2 + 0.05 * i, 2) for i in range(15))   # 0.20 .. 0.90


def sweep(benchmark, system_root, split: str = "dev", taus=DEFAULT_TAUS) -> list:
    """[{tau, tp, fp, fn, precision, recall, f1, docs}] for each tau, pooled over the split."""
    from eval.score import _entity_mode, gold_item, prf
    if split == "test":
        raise ValueError("tune on dev or validation, never on the locked test split")
    docs = []
    for doc_id in select_split(benchmark, split):
        g = load_gold(Path(benchmark) / doc_id)
        found = find_document_output(system_root, doc_id)
        pred = list(load_system_document(found).items) if found else []
        docs.append(([gold_item(e) for e in g.entities], pred, {e.id for e in g.entities if e.optional}))
    rows = []
    for tau in taus:
        tp = fp = fn = 0
        for gold, pred, optional in docs:
            m = _entity_mode(align(gold, pred, threshold=tau), optional, strict=False)
            tp, fp, fn = tp + m["tp"], fp + m["fp"], fn + m["fn"]
        rows.append({"tau": tau, **prf(tp, fp, fn), "docs": len(docs)})
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="eval.tune_threshold", description=__doc__.splitlines()[0])
    ap.add_argument("--gold", required=True, help="Benchmark directory with splits.json")
    ap.add_argument("--system", required=True, help="System output root (one output per document)")
    ap.add_argument("--split", default="dev", choices=["dev", "validation"])
    ap.add_argument("--taus", default=None, help="Comma-separated thresholds (default 0.20..0.90 step 0.05)")
    a = ap.parse_args(argv)
    taus = [float(x) for x in a.taus.split(",")] if a.taus else DEFAULT_TAUS
    rows = sweep(a.gold, a.system, a.split, taus)
    print(f"{'tau':>6} {'P':>6} {'R':>6} {'F1':>6}   tp/fp/fn   ({rows[0]['docs'] if rows else 0} docs, {a.split})")
    for r in rows:
        print(f"{r['tau']:>6.2f} {r['precision']:>6.3f} {r['recall']:>6.3f} {r['f1']:>6.3f}   "
              f"{r['tp']}/{r['fp']}/{r['fn']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
