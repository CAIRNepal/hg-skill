"""Entity alignment between a gold document and a system output. Never looks at URI strings.

Public API: Item, fold, label_similarity, span_overlap, align, Alignment, THRESHOLD.
Reusable by later scorers (triples, attributes, relations): they take `Alignment.pairs`
to rewrite system entities to their aligned gold entities.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

THRESHOLD = 0.5       # minimum pair weight; set on dev and frozen
LABEL_WEIGHT = 0.7    # remainder is evidence-span overlap (when both spans are known)


@dataclass
class Item:
    """An entity on either side. `ref` is an opaque handle for reporting; alignment never reads it."""
    ref: str
    collection: str
    label: str
    span: tuple | None = None            # (page_number, para_start, para_end)
    alt_labels: tuple = ()               # accepted alternative labels (gold side)
    record: dict = field(default_factory=dict)


def fold(text: str) -> str:
    """Case-, accent- and punctuation-folded, whitespace-collapsed label."""
    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    s = re.sub(r"[^\w\s]", " ", s)
    return " ".join(s.split())


def _label_sim(a: str, b: str) -> float:
    ta, tb = set(fold(a).split()), set(fold(b).split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def label_similarity(gold: Item, pred: Item) -> float:
    """Token Jaccard on folded labels, best over the gold label and its acceptable alternatives."""
    return max(_label_sim(g, pred.label) for g in (gold.label, *gold.alt_labels))


def label_exact(gold: Item, pred: Item) -> bool:
    return fold(pred.label) in {fold(g) for g in (gold.label, *gold.alt_labels)}


def span_overlap(a: tuple | None, b: tuple | None) -> float | None:
    """Jaccard of paragraph intervals on the same page; None when either span is unknown."""
    if not a or not b:
        return None
    if a[0] != b[0]:
        return 0.0
    lo, hi = max(a[1], b[1]), min(a[2], b[2])
    inter = max(0, hi - lo + 1)
    union = (a[2] - a[1] + 1) + (b[2] - b[1] + 1) - inter
    return inter / union if union else 0.0


def pair_weight(gold: Item, pred: Item) -> float:
    if gold.collection != pred.collection:
        return 0.0
    lab = label_similarity(gold, pred)
    if lab <= 0:
        return 0.0
    sp = span_overlap(gold.span, pred.span)
    return lab if sp is None else LABEL_WEIGHT * lab + (1 - LABEL_WEIGHT) * sp


@dataclass
class Pair:
    gold: Item
    pred: Item
    weight: float
    exact: bool          # folded label equals the gold label or an acceptable alternative


@dataclass
class Alignment:
    pairs: list
    unmatched_gold: list
    unmatched_pred: list


def _max_assignment(w):
    """Maximum-weight assignment on a rectangular matrix (Hungarian, potentials form). Returns {row: col}."""
    n, m = len(w), len(w[0]) if w else 0
    if not n or not m:
        return {}
    size = max(n, m)
    cost = [[-(w[i][j] if i < n and j < m else 0.0) for j in range(size)] for i in range(size)]
    INF = float("inf")
    u, v, p, way = [0.0] * (size + 1), [0.0] * (size + 1), [0] * (size + 1), [0] * (size + 1)
    for i in range(1, size + 1):
        p[0], j0 = i, 0
        minv, used = [INF] * (size + 1), [False] * (size + 1)
        while True:
            used[j0] = True
            i0, delta, j1 = p[j0], INF, 0
            for j in range(1, size + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = cur, j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(size + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
    return {p[j] - 1: j - 1 for j in range(1, size + 1) if p[j] - 1 < n and j - 1 < m}


def align(gold: list, pred: list, threshold: float = THRESHOLD) -> Alignment:
    """One-to-one maximum-weight alignment of gold to predicted Items by type, folded label and span."""
    # Sub-threshold pairs are zeroed first so two weak pairs cannot outweigh (and displace) one strong pair.
    weights = [[w if w >= threshold else 0.0 for w in (pair_weight(g, p) for p in pred)] for g in gold]
    chosen = _max_assignment(weights)
    pairs, used_g, used_p = [], set(), set()
    for gi, pj in sorted(chosen.items()):
        wt = weights[gi][pj]
        if wt > 0.0 and wt >= threshold:
            pairs.append(Pair(gold[gi], pred[pj], wt, label_exact(gold[gi], pred[pj])))
            used_g.add(gi)
            used_p.add(pj)
    return Alignment(
        pairs=pairs,
        unmatched_gold=[g for i, g in enumerate(gold) if i not in used_g],
        unmatched_pred=[p for j, p in enumerate(pred) if j not in used_p],
    )
