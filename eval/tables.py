"""Paper tables from runner results (#74): T2 main comparison, T3 extraction by collection, T4 identity, T5 ablations.

`write_tables(out_dir)` reads `results/<cond>.rep<k>.json` and writes `tables.md` and `tables.json`.

Statistics: each document's score is first averaged over the repetitions, then a 95% bootstrap CI over
documents is taken with `eval.stats.compare` (against an all-zero system, so mean_diff is the mean).
Comparisons use `eval.stats.compare_metrics` on the repetition-averaged per-document scores, with Holm
over the primary comparisons: Full vs B1 triple F1, and Full vs B1 false-merge rate under S-minus
(listed only when both systems have identity scores, i.e. both emit resolution records; B0/B1 emit
Turtle, so that primary comparison is reported as not computable). "Run sd" is the spread of the
per-repetition mean triple F1.
"""
from __future__ import annotations

import json
from pathlib import Path
from statistics import mean, stdev

from eval.stats import compare, compare_metrics

F1 = "triples.with_types.f1"
FM = "derived.false_merge_rate_s_minus"
PRIMARY = [F1, FM]
ORDER = ["Full", "B0", "B1", "A-noKG", "A-noFeedback"]
ABLATIONS = ["A-noKG", "A-noFeedback"]
T2_COLUMNS = [("Triple P", "triples.with_types.precision", 3), ("Triple R", "triples.with_types.recall", 3),
              ("Triple F1", F1, 3), ("Hallucinated-triple rate", "derived.hallucinated_rate", 3),
              ("False-merge rate (S-)", FM, 3), ("SHACL conformance", "derived.conforms", 3),
              ("Processing success", "derived.success", 3), ("Tokens/doc", "derived.tokens", 0),
              ("Seconds/doc", "derived.seconds", 1)]


def _get(d, path):
    for part in path.split("."):
        d = d.get(part) if isinstance(d, dict) else None
    return d if isinstance(d, (int, float)) and not isinstance(d, bool) else None


def _set(d, path, value):
    *head, last = path.split(".")
    for part in head:
        d = d.setdefault(part, {})
    d[last] = value


def load_results(out_dir) -> dict:
    runs: dict = {}
    for p in sorted(Path(out_dir, "results").glob("*.rep*.json")):
        r = json.loads(p.read_text(encoding="utf-8"))
        runs.setdefault(r["run"]["condition"], []).append(r)
    return {c: sorted(runs[c], key=lambda r: r["run"]["repetition"]) for c in ORDER if c in runs}


def averaged(reps: list, paths: list) -> dict:
    """{'documents': {doc: nested}} with each path averaged over the repetitions that have it."""
    docs: dict = {}
    for doc in reps[0]["documents"]:
        entry: dict = {}
        for path in paths:
            vals = [v for r in reps if (v := _get(r["documents"].get(doc, {}), path)) is not None]
            if vals:
                _set(entry, path, mean(vals))
        docs[doc] = entry
    return {"documents": docs}


def _series(avg: dict, path: str) -> dict:
    return {d: v for d, e in avg["documents"].items() if (v := _get(e, path)) is not None}


def _cell(series: dict, resamples: int, seed: int):
    if not series:
        return None
    c = compare(series, {d: 0.0 for d in series}, n_resamples=resamples, seed=seed)
    return {"mean": c["mean_a"], "ci_low": c["ci_low"], "ci_high": c["ci_high"], "n": c["n"]}


def _fmt(cell, digits=3):
    if cell is None:
        return "n/a"
    f = f"{{:.{digits}f}}"
    return f"{f.format(cell['mean'])} [{f.format(cell['ci_low'])}, {f.format(cell['ci_high'])}]"


def _md(headers, rows) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _run_sd(reps):
    vals = [mean([v for d in r["documents"].values() if (v := _get(d, F1)) is not None] or [0.0]) for r in reps]
    return stdev(vals) if len(vals) > 1 else None


def build_t2(runs, avgs, resamples, seed):
    rows, data = [], {}
    for cond, reps in runs.items():
        cells = {name: _cell(_series(avgs[cond], path), resamples, seed) for name, path, _ in T2_COLUMNS}
        sd = _run_sd(reps)
        data[cond] = {"cells": cells, "reps": len(reps), "docs": len(reps[0]["documents"]), "f1_run_sd": sd}
        rows.append([cond, len(reps)] + [_fmt(cells[n], dg) for n, _, dg in T2_COLUMNS]
                    + ["n/a" if sd is None else f"{sd:.3f}"])
    return data, _md(["Condition", "r"] + [n for n, _, _ in T2_COLUMNS] + ["Triple F1 run sd"], rows)


def build_primary(runs, avgs, resamples, seed):
    """Full vs B1 on the primary metrics with Holm. Returns (data, markdown)."""
    if "Full" not in runs or "B1" not in runs:
        return {"status": "not run: needs both Full and B1"}, "_Primary comparison not run: needs both Full and B1._"
    usable, skipped = [], {}
    for m in PRIMARY:
        if set(_series(avgs["Full"], m)) & set(_series(avgs["B1"], m)):
            usable.append(m)
        else:
            skipped[m] = "no documents with this metric in both systems (B1 emits Turtle: no resolution records)" \
                if m == FM else "no common documents"
    data = {"a": "Full", "b": "B1", "skipped": skipped}
    if not usable:
        return data, "_No primary comparison could be computed._"
    rep = compare_metrics(avgs["Full"], avgs["B1"], metrics=usable, primary=usable, n_resamples=resamples, seed=seed)
    data["report"] = {m: {k: v for k, v in r.items() if k != "differences"} for m, r in rep["metrics"].items()}
    rows = [[m, r["n"], f"{r['mean_diff']:+.3f}", f"[{r['ci_low']:+.3f}, {r['ci_high']:+.3f}]", f"{r['p_value']:.4f}",
             f"{r['p_adjusted']:.4f}", "n/a" if r["effect_size_dz"] is None else f"{r['effect_size_dz']:.2f}"]
            for m, r in rep["metrics"].items()]
    md = _md(["Metric (Full - B1)", "n docs", "Mean diff", "95% CI", "p", "p (Holm)", "dz"], rows)
    if skipped:
        md += "\n\n" + "; ".join(f"`{m}` skipped: {why}" for m, why in skipped.items())
    return data, md


COLLECTION_HEAD = ["Collection", "Strict P", "Strict R", "Strict F1", "Relaxed P", "Relaxed R", "Relaxed F1", "Gold"]


def _prf(c):
    p = c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else 0.0
    r = c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else 0.0
    return p, r, 2 * p * r / (p + r) if p + r else 0.0


def build_t3(runs):
    data, parts = {}, []
    for cond, reps in runs.items():
        total: dict = {}
        for r in reps:
            for col, modes in r.get("by_collection", {}).items():
                for m, c in modes.items():
                    t = total.setdefault(col, {mm: {"tp": 0, "fp": 0, "fn": 0} for mm in ("strict", "relaxed")})[m]
                    for k in t:
                        t[k] += c[k]
        rows = []
        for col in sorted(total):
            s, x = _prf(total[col]["strict"]), _prf(total[col]["relaxed"])
            gold = (total[col]["relaxed"]["tp"] + total[col]["relaxed"]["fn"]) / len(reps)
            rows.append([col] + [f"{v:.3f}" for v in (*s, *x)] + [f"{gold:g}"])
        agg = [r for r in reps]
        extra = _t3_overall(agg)
        data[cond] = {"by_collection": {c: {m: {**v, **dict(zip(("precision", "recall", "f1"), _prf(v)))}
                                         for m, v in modes.items()} for c, modes in total.items()},
                      "overall": extra}
        parts.append(f"**{cond}** (counts pooled over {len(reps)} repetition(s); Gold = mean gold entities per repetition)\n\n"
                     + _md(COLLECTION_HEAD, rows) + "\n\n" + _t3_overall_md(extra))
    return data, "\n\n".join(parts) if parts else "_No results._"


def _t3_overall(reps):
    def m(path):
        vals = [v for r in reps if (v := _get(r, path)) is not None]
        return mean(vals) if vals else None
    return {"attribute_accuracy": m("attribute.micro.accuracy"), "relation_f1": m("relation.micro.f1"),
            "date_verbatim_accuracy": m("date.micro.verbatim_accuracy"),
            "date_bounds_exact_accuracy": m("date.micro.bounds_exact_accuracy")}


def _t3_overall_md(o):
    f = lambda v: "n/a" if v is None else f"{v:.3f}"  # noqa: E731
    return ("Overall (not split by collection; the scorer emits attribute, relation and date metrics per document only): "
            f"attribute accuracy {f(o['attribute_accuracy'])}, relation F1 {f(o['relation_f1'])}, "
            f"date verbatim accuracy {f(o['date_verbatim_accuracy'])}, date bounds exact {f(o['date_bounds_exact_accuracy'])}.")


T4_COLUMNS = [("Link accuracy", "link_accuracy"), ("False-merge rate", "false_merge_rate"),
              ("False-split rate", "false_split_rate"), ("NIL F1", "nil.f1"),
              ("Gate precision", "diff_gate.precision"), ("Gate recall", "diff_gate.recall"),
              ("Queue rate", "review_queue.rate"), ("Queue precision", "review_queue.precision")]


def build_t4(runs):
    data, rows = {}, []
    for cond, reps in runs.items():
        for snap, label in (("S", "S"), ("S_minus", "S-")):
            ident = [r["identity"][snap] for r in reps if "identity" in r]
            if not ident:
                rows.append([cond, label] + ["n/a"] * len(T4_COLUMNS))
                continue
            vals = {name: mean(v for i in ident if (v := _get(i, path)) is not None) for name, path in T4_COLUMNS}
            data.setdefault(cond, {})[snap] = vals
            rows.append([cond, label] + [f"{vals[n]:.3f}" for n, _ in T4_COLUMNS])
    note = ("Means over repetitions, pooled over documents. n/a: no identity scores (no `--snapshot`, or the "
            "system emits Turtle without resolution records, as B0/B1 do).")
    return data, _md(["Condition", "Snapshot"] + [n for n, _ in T4_COLUMNS], rows) + "\n\n" + note


def build_t5(runs, avgs, resamples, seed):
    if "Full" not in runs:
        return {}, "_Ablation deltas need the Full condition._"
    data, rows = {}, []
    for cond in ABLATIONS:
        if cond not in runs:
            continue
        for name, path in (("Delta triple F1", F1), ("Delta false-merge rate (S-)", FM)):
            a, b = _series(avgs[cond], path), _series(avgs["Full"], path)
            if not set(a) & set(b):
                rows.append([cond, name, "n/a", "n/a", 0])
                continue
            c = compare(a, b, n_resamples=resamples, seed=seed)
            data.setdefault(cond, {})[path] = {k: v for k, v in c.items() if k != "differences"}
            rows.append([cond, name, f"{c['mean_diff']:+.3f}", f"[{c['ci_low']:+.3f}, {c['ci_high']:+.3f}]", c["n"]])
    if not rows:
        return {}, "_No ablation conditions were run._"
    return data, _md(["Condition", "Metric (condition - Full)", "Delta", "95% CI", "n docs"], rows) + \
        "\n\nA CI that includes 0 means no measurable contribution."


def write_tables(out_dir, resamples: int = 10000, seed: int = 0) -> dict:
    out = Path(out_dir)
    runs = load_results(out)
    if not runs:
        raise ValueError(f"no results found under {out / 'results'}")
    paths = [p for _, p, _ in T2_COLUMNS] + [FM, "derived.false_merge_rate_s"]
    avgs = {c: averaged(reps, paths) for c, reps in runs.items()}
    meta = json.loads((out / "run.json").read_text(encoding="utf-8")) if (out / "run.json").is_file() else {}
    t2, t2md = build_t2(runs, avgs, resamples, seed)
    prim, primmd = build_primary(runs, avgs, resamples, seed)
    t3, t3md = build_t3(runs)
    t4, t4md = build_t4(runs)
    t5, t5md = build_t5(runs, avgs, resamples, seed)
    head = (f"# Results: split `{meta.get('split', '?')}`, {len(next(iter(runs.values()))[0]['documents'])} documents, "
            f"conditions {', '.join(runs)}\n\nCells are mean [95% bootstrap CI over documents] of per-document "
            "scores averaged over repetitions.\n")
    md = "\n\n".join([head, "## T2 Main comparison", t2md, "### Primary comparison (Holm-corrected)", primmd,
                      "## T3 Extraction by collection", t3md, "## T4 Identity under S and S-minus", t4md,
                      "## T5 Ablations vs Full", t5md]) + "\n"
    (out / "tables.md").write_text(md, encoding="utf-8")
    (out / "tables.json").write_text(json.dumps({"T2": t2, "primary": prim, "T3": t3, "T4": t4, "T5": t5},
                                                indent=2, ensure_ascii=False), encoding="utf-8")
    return {"markdown": str(out / "tables.md"), "json": str(out / "tables.json")}
