"""Attribute accuracy, date scoring and relation P/R/F1 (E1), computed over the entity alignment.

Registered in eval.score: `DocumentResult.metrics["attribute" | "date" | "relation"]` come from `compute(res)`;
`AGGREGATORS` here are merged into eval.score.AGGREGATORS.

Conventions:
- Only aligned, non-optional gold entities are scored. Missed entities are the entity metric's job.
- Attribute = a scalar slot of the gold record other than META_SLOTS, relation slots and the timespan.
  Single-token values (enums, controlled values) need an exact match; free text is compared folded, and
  `acceptable_alternatives[slot]` is accepted for both.
- Date = the entity's `has_timespan` (an id into `time_spans`, or an inline object) with `text` (verbatim form),
  `date_earliest`, `date_latest` (ISO bounds). Overlap is the Jaccard of the intervals the bounds denote.
  A predicted bound where the gold has none is an invented bound (counted separately).
- A `not_stated` slot with any predicted value is a hallucination; it is listed under `hallucinated`
  (a not-stated timespan is one hallucination, and its bounds also count as invented bounds).
- Relation = (head, slot, tail) where the slot value is the id of another entity of the same container.
  Predicted relations count only when head and tail both align; the slot must match exactly.
"""
from __future__ import annotations

import re

from eval.align import fold

META_SLOTS = {"id", "evidence_span", "sensitivity", "license", "note", "description", "has_timespan"}
BOUNDS = ("date_earliest", "date_latest")
_ISO = re.compile(r"^(-?\d{1,6})(?:-(\d{2}))?(?:-(\d{2}))?")


def _prf(tp, fp, fn):
    from eval.score import prf     # one rule for the empty case everywhere (see eval.score.prf)
    return prf(tp, fp, fn)


def _records(container):
    out = {}
    for recs in (container or {}).values():
        if isinstance(recs, list):
            for r in recs:
                if isinstance(r, dict) and r.get("id"):
                    out[r["id"]] = r
    return out


def _empty(v):
    return v in (None, "", [], {})


def _timespan(rec, by_id):
    ts = rec.get("has_timespan")
    if isinstance(ts, str):
        ts = by_id.get(ts)
    return ts if isinstance(ts, dict) else None


def _is_relation(v, ids):
    if isinstance(v, str):
        return v in ids
    return isinstance(v, list) and bool(v) and all(isinstance(x, str) and x in ids for x in v)


def _norm(v, exact):
    vals = v if isinstance(v, list) else [v]
    return sorted(str(x).strip() if exact else fold(str(x)) for x in vals)


def _value_ok(slot, gold_v, pred_v, alternatives):
    if _empty(pred_v):
        return False
    for c in [gold_v, *alternatives.get(slot, [])]:
        exact = not any(" " in str(x) for x in (c if isinstance(c, list) else [c]))
        if _norm(c, exact) == _norm(pred_v, exact):
            return True
    return False


def _interval(iso):
    """Fractional-year interval [lo, hi) denoted by an ISO bound of year, month or day precision."""
    m = _ISO.match(str(iso).strip()) if iso else None
    if not m:
        return None
    y, mo, d = int(m.group(1)), m.group(2), m.group(3)
    if d:
        lo = y + (int(mo) - 1) / 12 + (int(d) - 1) / 372     # months as 31 slots: keeps Dec 31 ending on the year
        return lo, lo + 1 / 372
    if mo:
        lo = y + (int(mo) - 1) / 12
        return lo, lo + 1 / 12
    return float(y), y + 1.0


def _ymd(iso, end):
    """Calendar day an ISO bound denotes: the first day of its period for an earliest bound, the last for a latest one."""
    m = _ISO.match(str(iso).strip()) if iso else None
    if not m:
        return None
    y, mo, d = m.group(1), m.group(2), m.group(3)
    if not mo:
        mo, d = ("12", "31") if end else ("01", "01")
    elif not d:
        d = "31" if end else "01"      # month-end approximated as the 31st; only used for equality of like precision
    return f"{int(y)}-{mo}-{d}"


def _span(ts):
    a, b = _interval(ts.get("date_earliest")), _interval(ts.get("date_latest"))
    a, b = a or b, b or a
    return (min(a[0], b[0]), max(a[1], b[1])) if a and b else None


def _overlap(g, p):
    if not g or not p:
        return 0.0
    inter = max(0.0, min(g[1], p[1]) - max(g[0], p[0]))
    union = (g[1] - g[0]) + (p[1] - p[0]) - inter
    return inter / union if union else 0.0


def _targets(v):
    return v if isinstance(v, list) else [v]


def compute(res) -> dict:
    gold, system, al = res.gold, res.system, res.alignment
    g_recs = _records(gold.container)
    p_recs = _records(system.records if system else None)   # Turtle: records recovered from the graph
    g_ids, p_ids = set(g_recs), set(p_recs)
    g_ent = {e.id: e for e in gold.entities}
    pred_to_gold = {pr.pred.ref: pr.gold.ref for pr in al.pairs}

    correct = total = 0
    hallucinated = []
    dates = {"gold_dates": 0, "verbatim_correct": 0, "bounds_total": 0, "bounds_exact_correct": 0,
             "overlap_sum": 0.0, "invented_bounds": 0}
    for pr in al.pairs:
        ent, prec = g_ent[pr.gold.ref], pr.pred.record
        if ent.optional:
            continue
        grec = ent.record
        for slot, gv in grec.items():
            if slot in META_SLOTS or _empty(gv) or isinstance(gv, dict) or _is_relation(gv, g_ids):
                continue
            total += 1
            correct += _value_ok(slot, gv, prec.get(slot), ent.acceptable_alternatives)
        for slot in ent.not_stated:
            if not _empty(prec.get(slot)):
                hallucinated.append({"entity": ent.id, "slot": slot, "predicted": prec[slot]})
        g_ts, p_ts = _timespan(grec, g_recs), _timespan(prec, p_recs)
        if g_ts:
            dates["gold_dates"] += 1
            dates["verbatim_correct"] += bool(p_ts and g_ts.get("text") and p_ts.get("text") == g_ts["text"])
            for b in BOUNDS:
                if not _empty(g_ts.get(b)):
                    dates["bounds_total"] += 1
                    end = b == "date_latest"
                    want = _ymd(g_ts[b], end)
                    dates["bounds_exact_correct"] += bool(p_ts and want and _ymd(p_ts.get(b), end) == want)
            dates["overlap_sum"] += _overlap(_span(g_ts), _span(p_ts) if p_ts else None)
        if p_ts:
            dates["invented_bounds"] += sum(
                1 for b in BOUNDS if not _empty(p_ts.get(b)) and _empty((g_ts or {}).get(b)))

    # relations over aligned heads and tails; optional entities count neither way
    def skip(h, t):
        return g_ent[h].optional or g_ent[t].optional

    g_rel = {(e.id, slot, t) for e in gold.entities for slot, v in e.record.items()
             if slot not in META_SLOTS and _is_relation(v, g_ids) for t in _targets(v)}
    g_rel = {x for x in g_rel if x[2] in g_ent and not skip(x[0], x[2])}
    p_rel = {(pr.gold.ref, slot, pred_to_gold[t]) for pr in al.pairs
             for slot, v in pr.pred.record.items()
             if slot not in META_SLOTS and _is_relation(v, p_ids)
             for t in _targets(v) if t in pred_to_gold}
    p_rel = {x for x in p_rel if not skip(x[0], x[2])}
    rel = _prf(len(g_rel & p_rel), len(p_rel - g_rel), len(g_rel - p_rel))
    rel["missed"] = [list(t) for t in sorted(g_rel - p_rel)]
    rel["spurious"] = [list(t) for t in sorted(p_rel - g_rel)]

    n = dates["gold_dates"]
    dates["overlap_mean"] = dates["overlap_sum"] / n if n else 0.0
    attr = {"correct": correct, "total": total, "accuracy": correct / total if total else 0.0,
            "hallucinated": hallucinated}
    return {"attribute": attr, "date": dates, "relation": rel}


def _agg_attribute(results):
    rows = [r.metrics["attribute"] for r in results]
    c, t = sum(x["correct"] for x in rows), sum(x["total"] for x in rows)
    return {"micro": {"correct": c, "total": t, "accuracy": c / t if t else 0.0,
                      "hallucinated": sum(len(x["hallucinated"]) for x in rows)},
            # documents with no gold attribute on an aligned entity have nothing to score: left out of the macro
            "macro": {"accuracy": (sum(x["accuracy"] for x in scored) / len(scored))
                      if (scored := [x for x in rows if x["total"]]) else 0.0}}


def _agg_date(results):
    rows = [r.metrics["date"] for r in results]

    def s(k):
        return sum(x[k] for x in rows)

    n, bt = s("gold_dates"), s("bounds_total")
    return {"micro": {"gold_dates": n, "verbatim_correct": s("verbatim_correct"),
                      "verbatim_accuracy": s("verbatim_correct") / n if n else 0.0,
                      "bounds_total": bt, "bounds_exact_correct": s("bounds_exact_correct"),
                      "bounds_exact_accuracy": s("bounds_exact_correct") / bt if bt else 0.0,
                      "overlap_mean": s("overlap_sum") / n if n else 0.0,
                      "invented_bounds": s("invented_bounds")}}


def _agg_relation(results):
    rows = [r.metrics["relation"] for r in results]
    micro = _prf(sum(x["tp"] for x in rows), sum(x["fp"] for x in rows), sum(x["fn"] for x in rows))
    k = len(rows) or 1
    return {"micro": micro, "macro": {m: sum(x[m] for x in rows) / k for m in ("precision", "recall", "f1")}}


AGGREGATORS = {"attribute": _agg_attribute, "date": _agg_date, "relation": _agg_relation}
