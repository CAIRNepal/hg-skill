"""Paired statistics for system comparison (issue #69). Standard library only.

Public API: compare(), holm(), compare_metrics(); CLI: `hg eval compare`.
"""
import itertools
import random
from statistics import mean, stdev

EXACT_MAX_N = 16  # exact sign-flip enumeration up to 2**16 patterns
EPS = 1e-12


def _bootstrap_ci(diffs: list, n_resamples: int, rng: random.Random, confidence: float) -> tuple:
    n = len(diffs)
    means = sorted(sum(rng.choices(diffs, k=n)) / n for _ in range(n_resamples))
    alpha = 1 - confidence
    lo = means[int(alpha / 2 * n_resamples)]
    hi = means[max(int((1 - alpha / 2) * n_resamples) - 1, 0)]
    return lo, hi


def _permutation_p(diffs: list, n_resamples: int, rng: random.Random) -> float:
    n, obs = len(diffs), abs(sum(diffs))
    if n <= EXACT_MAX_N:
        hits = sum(1 for signs in itertools.product((1, -1), repeat=n)
                   if abs(sum(s * d for s, d in zip(signs, diffs))) >= obs - EPS)
        return hits / 2 ** n
    hits = sum(1 for _ in range(n_resamples)
               if abs(sum(d if rng.random() < 0.5 else -d for d in diffs)) >= obs - EPS)
    return (hits + 1) / (n_resamples + 1)


def _doubled_ranks(abs_vals: list) -> list:
    """Average ranks (1-based) of abs_vals, doubled so they are integers."""
    order = sorted(range(len(abs_vals)), key=lambda i: abs_vals[i])
    ranks = [0] * len(abs_vals)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and abs(abs_vals[order[j + 1]] - abs_vals[order[i]]) <= EPS:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = i + j + 2  # 2 * mean(i+1 .. j+1)
        i = j + 1
    return ranks


def _wilcoxon_p(diffs: list) -> float:
    """Exact two-sided Wilcoxon signed-rank p (zeros dropped, tied ranks averaged)."""
    nz = [d for d in diffs if abs(d) > EPS]
    if not nz:
        return 1.0
    r2 = _doubled_ranks([abs(d) for d in nz])
    total = sum(r2)
    obs = abs(2 * sum(r for r, d in zip(r2, nz) if d > 0) - total)
    counts = {0: 1}  # distribution of the doubled positive-rank sum over all sign patterns
    for r in r2:
        nxt = dict(counts)
        for s, c in counts.items():
            nxt[s + r] = nxt.get(s + r, 0) + c
        counts = nxt
    hits = sum(c for s, c in counts.items() if abs(2 * s - total) >= obs)
    return hits / 2 ** len(nz)


def compare(a: dict, b: dict, test: str = "permutation", n_resamples: int = 10000,
            seed: int = 0, confidence: float = 0.95) -> dict:
    """Paired comparison of per-document scores a and b (doc_id -> float); differences are a - b.

    Both sides must score exactly the same documents: an unpaired document raises ValueError (listing them)
    rather than being dropped, because silently shrinking the sample changes the comparison. Callers that
    mean to compare on the common documents must restrict both sides themselves and report what they left out."""
    if test not in ("permutation", "wilcoxon"):
        raise ValueError(f"unknown test {test!r}")
    only_a, only_b = sorted(set(a) - set(b)), sorted(set(b) - set(a))
    if only_a or only_b:
        raise ValueError(f"unpaired documents: only in a {only_a}, only in b {only_b}")
    docs = sorted(a)
    if not docs:
        raise ValueError("no documents to compare")
    diffs = [a[d] - b[d] for d in docs]
    rng = random.Random(seed)
    lo, hi = _bootstrap_ci(diffs, n_resamples, rng, confidence)
    p = _permutation_p(diffs, n_resamples, rng) if test == "permutation" else _wilcoxon_p(diffs)
    sd = stdev(diffs) if len(diffs) > 1 else 0.0
    md = mean(diffs)
    return {"n": len(docs),
            "mean_a": mean(a[d] for d in docs), "mean_b": mean(b[d] for d in docs), "mean_diff": md,
            "ci_low": lo, "ci_high": hi, "confidence": confidence, "n_resamples": n_resamples, "seed": seed,
            "test": test, "p_value": p, "effect_size_dz": md / sd if sd > EPS else None,
            "differences": dict(zip(docs, diffs))}


def holm(pvalues: dict) -> dict:
    """Holm-Bonferroni adjusted p-values (monotone, capped at 1)."""
    items = sorted(pvalues.items(), key=lambda kv: kv[1])
    m, out, running = len(items), {}, 0.0
    for i, (k, p) in enumerate(items):
        running = max(running, min(1.0, (m - i) * p))
        out[k] = running
    return out


def _extract(metrics: dict, path: str) -> dict:
    out = {}
    for doc_id, doc in metrics["documents"].items():
        v = doc
        for part in path.split("."):
            v = v.get(part) if isinstance(v, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[doc_id] = float(v)
    return out


def compare_metrics(metrics_a: dict, metrics_b: dict, metrics: list, primary: list = (), **opts) -> dict:
    """Compare two `hg eval score` outputs on dotted metric paths (e.g. 'triples.f1').

    Holm correction is applied over `primary` only; secondary metrics keep raw p-values."""
    unknown = [p for p in primary if p not in metrics]
    if unknown:
        raise ValueError(f"primary metrics not among compared metrics: {unknown}")
    res = {}
    for m in metrics:
        try:
            res[m] = compare(_extract(metrics_a, m), _extract(metrics_b, m), **opts)
        except ValueError as exc:
            raise ValueError(f"{m}: {exc}") from exc
    adj = holm({m: res[m]["p_value"] for m in primary}) if primary else {}
    for m, r in res.items():
        r["primary"] = m in adj
        if m in adj:
            r["p_adjusted"] = adj[m]
    return {"primary": list(primary), "correction": "holm", "metrics": res}
