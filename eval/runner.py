"""Experiment runner (#74): `hg eval run` runs conditions x repetitions over a named split.

Conditions:
  B0, B1                 LLM-only baselines behind `LLMClient` (eval.baseline_b0 / baseline_b1).
  Full, A-noKG, A-noFeedback
                         The pipeline. Stage 1 is an agent, so it is a pluggable per-document
                         `Extractor` that must produce `01_extracted.json`; the runner orchestrates
                         Stages 2-6 afterwards (`hg run --run-dir`), with the condition recorded in the
                         Run Manifest (eval.conditions).

Plugging in code (`--llm SPEC`, `--extractor SPEC`), SPEC being one of:
  module:attr | path/to/file.py:attr   attr is an object, or a zero-argument factory returning one
  cmd:<shell template>                 extractor only; placeholders {doc_id} {doc_dir} {source} {run_dir}
                                       {out} {condition}; the command must write {out}
  predicted                            extractor only; copies <doc_dir>/predicted.json (fixtures, smoke tests)
An Extractor is `fn(job: ExtractionJob) -> dict | None`; it writes `job.out_path` and may return
{"tokens": n}. To attach a real agent, write a small wrapper that starts the agent on `job.source`
with the Stage 1 skill, points it at `job.run_dir` (its `validate_extraction.py --run-dir` calls then
honour the A-noFeedback condition from the manifest) and moves the final Container to `job.out_path`.
An LLMClient may expose a cumulative `total_tokens` attribute; the runner records per-document deltas.
An LLMClient may also expose `seed` (or `settings["seed"]`); it is recorded in run.json as `llm.seed`.

Stage 1 provenance: when an extractor records it (skills/01_heritage-extract/scripts/record_extraction_provenance.py
writes `01_extraction_provenance.json` in the run directory: model id/version, agent, skill/prompt hashes,
sampling, tokens), the runner copies it into run.json under `extraction_provenance.<cond>.rep<k>.<doc>` and into
each result's `run.extraction_provenance`.

Outputs under --out:
  run.json                           configuration, split, documents, LLM settings and seed, Stage 1 provenance
  results/<cond>.rep<k>.json         a superset of `hg eval score` output (feed it to `hg eval compare`),
                                     plus "run", "by_collection" and a per-document "derived" block
  systems/<cond>/rep<k>/...          raw system outputs
  tables.md, tables.json             T2 / T3 / T4 / T5 (see eval.tables)
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
for _d in (REPO_ROOT / "src", REPO_ROOT / "skills" / "common"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from eval.baseline_b0 import build_ontology_card, generate_turtle  # noqa: E402
from eval.baseline_b1 import generate_b1  # noqa: E402
from eval.conditions import CONDITIONS  # noqa: E402
from eval.gold import load_gold  # noqa: E402
from eval.score import SCHEMA_VERSION, score_document, score_results  # noqa: E402
from eval.splits import select_split  # noqa: E402
from eval.system import find_document_output, load_system_document  # noqa: E402

LLM_CONDITIONS = ("B0", "B1")
PIPELINE_CONDITIONS = tuple(CONDITIONS)
ALL_CONDITIONS = ("Full", "B0", "B1", "A-noKG", "A-noFeedback")


@dataclass
class ExtractionJob:
    doc_id: str
    doc_dir: Path          # benchmark document directory (a real agent must not be shown gold.json)
    source: Path           # the source document to extract from
    run_dir: Path          # initialised run workspace (manifest already records the eval condition)
    out_path: Path         # write the Stage 1 Container here (01_extracted.json)
    condition: dict        # {"name": ..., "mirror": bool, "gazetteers": bool, "stage1_feedback": bool, ...}
    repetition: int


Extractor = Callable[[ExtractionJob], Optional[dict]]


def load_object(spec: str):
    """Resolve `module:attr` or `file.py:attr`."""
    mod_part, _, attr = spec.rpartition(":")
    if not mod_part or not attr or (len(mod_part) == 1 and mod_part.isalpha()):
        raise ValueError(f"bad spec {spec!r}: expected module:attr or file.py:attr")
    if mod_part.endswith(".py"):
        loc = importlib.util.spec_from_file_location(Path(mod_part).stem, mod_part)
        if loc is None or loc.loader is None:
            raise ValueError(f"cannot load {mod_part}")
        mod = importlib.util.module_from_spec(loc)
        loc.loader.exec_module(mod)
    else:
        mod = importlib.import_module(mod_part)
    return getattr(mod, attr)


def load_llm(spec: str):
    """An LLMClient object, or a zero-argument factory returning one."""
    obj = load_object(spec)
    return obj if hasattr(obj, "complete") else obj()


def predicted_extractor(job: ExtractionJob) -> Optional[dict]:
    shutil.copyfile(job.doc_dir / "predicted.json", job.out_path)
    return None


def _quote(value) -> str:
    """Quote one argument for the shell `subprocess.run(shell=True)` uses: cmd.exe on Windows, sh elsewhere."""
    return subprocess.list2cmdline([str(value)]) if sys.platform == "win32" else shlex.quote(str(value))


def command_extractor(template: str) -> Extractor:
    def run(job: ExtractionJob) -> Optional[dict]:
        q = {k: _quote(v) for k, v in {
            "doc_id": job.doc_id, "doc_dir": job.doc_dir, "source": job.source, "run_dir": job.run_dir,
            "out": job.out_path, "condition": job.condition["name"]}.items()}
        r = subprocess.run(template.format(**q), shell=True, capture_output=True, text=True, encoding="utf-8")
        if r.returncode != 0:
            raise RuntimeError(f"extractor command failed (rc={r.returncode}): {(r.stderr or r.stdout).strip()[:500]}")
        return None
    return run


def resolve_extractor(spec: str) -> Extractor:
    if spec == "predicted":
        return predicted_extractor
    if spec.startswith("cmd:"):
        return command_extractor(spec[4:])
    return load_object(spec)


# --- one condition x repetition ----------------------------------------------------------

def _tokens(llm):
    t = getattr(llm, "total_tokens", None)
    return t if isinstance(t, (int, float)) else None


def _run_llm_condition(cond, docs, system_dir, llm, snapshot, card, costs):
    for d in docs:
        t0, k0 = time.perf_counter(), _tokens(llm)
        try:
            text = (d / "source.txt").read_text(encoding="utf-8")
            res = generate_turtle(text, llm, card) if cond == "B0" else generate_b1(text, llm, card, mirror=snapshot)
            system_dir.mkdir(parents=True, exist_ok=True)
            (system_dir / f"{d.name}.ttl").write_text(res.turtle, encoding="utf-8")
            (system_dir / f"{d.name}.meta.json").write_text(json.dumps(res.metadata, indent=2), encoding="utf-8")
            err = None
        except Exception as exc:  # noqa: BLE001 - one failing document must not abort the experiment
            err = f"{type(exc).__name__}: {exc}"[:500]
        k1 = _tokens(llm)
        costs[d.name] = {"seconds": time.perf_counter() - t0, "error": err,
                         "tokens": (k1 - k0) if k0 is not None and k1 is not None else None}


def _diff_gate_duplicates(ws) -> Optional[int]:
    """Suspected-duplicate count when `hg run` stopped at the Stage 5 diff gate (Stages 2-4 done and 05 report
    written with duplicates); None for every other non-zero exit (a real pipeline failure)."""
    try:
        report = json.loads(ws.artifact_path(5).read_text(encoding="utf-8"))
        n = int(report["counts"]["suspected_duplicates"])
        done = all(ws.artifact_path(i).is_file() for i in (2, 3, 4))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return n if n > 0 and done else None


def _extraction_provenance(run_dir) -> Optional[dict]:
    """The Stage 1 provenance record of a run directory (see record_extraction_provenance.py), or None."""
    from run_workspace import EXTRACTION_PROVENANCE_FILE
    p = Path(run_dir) / EXTRACTION_PROVENANCE_FILE
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    except (OSError, ValueError):
        return None


def _llm_config(llm) -> Optional[dict]:
    if llm is None:
        return None
    settings = dict(getattr(llm, "settings", {}) or {})
    seed = getattr(llm, "seed", None)
    return {"model_id": getattr(llm, "model_id", None), "settings": settings,
            "seed": seed if seed is not None else settings.get("seed")}


def _run_pipeline_condition(cond, docs, system_dir, extractor, snapshot, rep, costs):
    from hg.cli import main as hg_main
    from eval.conditions import set_condition
    from run_workspace import RunWorkspace

    empty_cache = Path(tempfile.mkdtemp(prefix="hg-eval-cache-"))   # keeps `hg run` from picking up a synced snapshot
    try:
        for d in docs:
            t0, err, tokens, dups = time.perf_counter(), None, None, None
            run_dir = system_dir / d.name
            try:
                source = d / "source.txt"
                if not source.is_file():   # the workspace checksums a source file; fixtures may carry only predicted.json
                    source = system_dir / "_sources" / f"{d.name}.txt"
                    source.parent.mkdir(parents=True, exist_ok=True)
                    source.write_text("(no source.txt in the benchmark document)\n", encoding="utf-8")
                ws = RunWorkspace.init(source_path=str(source), run_dir=run_dir)
                record = set_condition(run_dir, cond)
                job = ExtractionJob(d.name, d, source, run_dir, ws.artifact_path(1), {"name": cond, **record}, rep)
                info = extractor(job)
                tokens = (info or {}).get("tokens")
                if not job.out_path.is_file():
                    raise RuntimeError(f"extractor did not write {job.out_path.name}")
                argv = ["run", "--run-dir", str(run_dir), "--cache-dir", str(empty_cache)]
                if snapshot and CONDITIONS[cond]["mirror"]:   # A-noKG: no mirror for Stage 2 or Stage 5
                    argv += ["--mirror", str(snapshot)]
                rc = hg_main(argv)
                if rc != 0:
                    dups = _diff_gate_duplicates(ws)   # a diff-gate stop is a result, not a crash
                    if dups is None:
                        raise RuntimeError(f"hg run failed (rc={rc})")
            except Exception as exc:  # noqa: BLE001
                err = f"{type(exc).__name__}: {exc}"[:500]
            costs[d.name] = {"seconds": time.perf_counter() - t0, "error": err, "tokens": tokens,
                             "suspected_duplicates": dups, "extraction_provenance": _extraction_provenance(run_dir)}
    finally:
        shutil.rmtree(empty_cache, ignore_errors=True)


def entity_counts_by_collection(res) -> dict:
    """{collection: {"strict"|"relaxed": {tp, fp, fn}}} for one DocumentResult (same rules as the scorer)."""
    optional = {e.id for e in res.gold.entities if e.optional}
    out: dict = {}

    def bump(col, mode, key):
        out.setdefault(col, {m: {"tp": 0, "fp": 0, "fn": 0} for m in ("strict", "relaxed")})[mode][key] += 1

    for pr in res.alignment.pairs:
        if pr.gold.ref in optional:
            continue
        bump(pr.gold.collection, "relaxed", "tp")
        if pr.exact:
            bump(pr.gold.collection, "strict", "tp")
        else:
            bump(pr.gold.collection, "strict", "fn")
            bump(pr.pred.collection, "strict", "fp")
    for g in res.alignment.unmatched_gold:
        if g.ref not in optional:
            for m in ("strict", "relaxed"):
                bump(g.collection, m, "fn")
    for p in res.alignment.unmatched_pred:
        for m in ("strict", "relaxed"):
            bump(p.collection, m, "fp")
    return out


def derived_metrics(res, cost: dict) -> dict:
    """Per-document numbers the tables need that the scorer does not emit as plain numerics."""
    t = res.metrics["triples"]
    gap, val = t["gap"], t["validity"]
    n = gap["triples"]
    out = {
        # unsupported / wrong triples over system triples; None when nothing was emitted. Such documents are
        # counted by `empty_output` / `failed` (T2 "Failed or empty docs"), so a silent system cannot look clean.
        "hallucinated_rate": gap["unsupported_triples"] / n if n else None,
        "wrong_rate": gap["wrong_triples"] / n if n else None,
        "empty_output": float(n == 0),
        "conforms": float(bool(val["conforms"])),                             # SHACL conformance
        "conformant": float(bool(val["conformant"])),                         # conforms and non-vacuous
        "success": float(bool(val["conformant"]) and not res.missing_system_output and not cost.get("error")),
        "failed": float(bool(cost.get("error")) or res.missing_system_output),
        "seconds": cost.get("seconds"),
    }
    if cost.get("suspected_duplicates") is not None:       # Stage 5 gate stopped `hg run`; not a failure
        out["diff_gate_failed"] = 1.0
        out["suspected_duplicates"] = cost["suspected_duplicates"]
    elif "suspected_duplicates" in cost:
        out["diff_gate_failed"] = 0.0
    if cost.get("tokens") is not None:
        out["tokens"] = cost["tokens"]
    ident = res.metrics.get("identity")
    if ident and ident["S"].get("evaluated_system"):
        out["false_merge_rate_s"] = ident["S"]["false_merge_rate"]
        out["false_merge_rate_s_minus"] = ident["S_minus"]["false_merge_rate"]
    return out


def score_condition(cond, docs, system_dir, costs, snapshot, seed, share) -> dict:
    results = []
    for d in docs:
        gold = load_gold(d)
        found = find_document_output(system_dir, d.name)
        try:
            sysdoc = load_system_document(found) if found else None
        except Exception as exc:  # noqa: BLE001
            costs[d.name]["error"] = costs[d.name]["error"] or f"unreadable output: {exc}"[:500]
            sysdoc = None
        results.append(score_document(gold, sysdoc))
    if snapshot and cond in PIPELINE_CONDITIONS:
        from eval.identity import attach_identity
        attach_identity(results, snapshot, seed, share, use_kg=CONDITIONS[cond]["mirror"])
    out = score_results(results)
    by_col: dict = {}
    for r in results:
        out["documents"][r.doc_id]["derived"] = derived_metrics(r, costs[r.doc_id])
        for col, modes in entity_counts_by_collection(r).items():
            for m, c in modes.items():
                tgt = by_col.setdefault(col, {mm: {"tp": 0, "fp": 0, "fn": 0} for mm in ("strict", "relaxed")})[m]
                for k in tgt:
                    tgt[k] += c[k]
    out["by_collection"] = by_col
    return out


# --- the experiment ----------------------------------------------------------------------

def run_experiment(benchmark, out_dir, conditions, reps: int = 3, split: str = "dev", lock_test: bool = False,
                   extractor: Optional[Extractor] = None, llm=None, snapshot=None, seed: int = 0,
                   share: float = 0.3, resamples: int = 10000, log: Callable[[str], None] = print) -> dict:
    from eval.tables import write_tables

    bad = [c for c in conditions if c not in ALL_CONDITIONS]
    if bad:
        raise ValueError(f"unknown condition(s) {bad}; choose from {', '.join(ALL_CONDITIONS)}")
    if reps < 1:
        raise ValueError("reps must be >= 1")
    ids = select_split(benchmark, split, lock_test)       # SplitError (a ValueError) when TEST is not unlocked
    if any(c in LLM_CONDITIONS for c in conditions) and llm is None:
        raise ValueError("B0/B1 need --llm")
    if any(c in PIPELINE_CONDITIONS for c in conditions) and extractor is None:
        raise ValueError("Full/A-noKG/A-noFeedback need --extractor (Stage 1 is an agent; see eval.runner)")
    if snapshot and not Path(snapshot).exists():
        raise ValueError(f"snapshot not found: {snapshot}")

    out = Path(out_dir)
    docs = [Path(benchmark) / i for i in ids]
    card = build_ontology_card()
    (out / "results").mkdir(parents=True, exist_ok=True)
    meta = {"schema_version": SCHEMA_VERSION, "started_at": datetime.now(timezone.utc).isoformat(),
            "benchmark": str(benchmark), "split": split, "test_locked": split == "test", "docs": ids,
            "conditions": list(conditions), "reps": reps, "snapshot": str(snapshot) if snapshot else None,
            "seed": seed, "s_minus_share": share, "resamples": resamples,
            "llm": _llm_config(llm), "extraction_provenance": {}}
    (out / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    for cond in conditions:
        for rep in range(1, reps + 1):
            log(f"[{cond} rep{rep}] {len(docs)} documents")
            system_dir = out / "systems" / cond / f"rep{rep}"
            costs: dict = {}
            shutil.rmtree(system_dir, ignore_errors=True)   # a rerun into an existing --out must not see stale outputs
            if cond in LLM_CONDITIONS:
                _run_llm_condition(cond, docs, system_dir, llm, snapshot, card, costs)
            else:
                _run_pipeline_condition(cond, docs, system_dir, extractor, snapshot, rep, costs)
            scored = score_condition(cond, docs, system_dir, costs, snapshot, seed, share)
            scored["run"] = {"condition": cond, "repetition": rep, "split": split, "docs": ids,
                             "eval_condition": CONDITIONS.get(cond),
                             "errors": {k: v["error"] for k, v in costs.items() if v["error"]}}
            prov = {k: v["extraction_provenance"] for k, v in costs.items() if v.get("extraction_provenance")}
            if prov:
                scored["run"]["extraction_provenance"] = prov
                meta["extraction_provenance"].setdefault(cond, {})[f"rep{rep}"] = prov
            for doc_id, err in scored["run"]["errors"].items():
                log(f"  WARNING {cond} rep{rep} {doc_id}: {err}")
            (out / "results" / f"{cond}.rep{rep}.json").write_text(
                json.dumps(scored, indent=2, ensure_ascii=False), encoding="utf-8")
    tables = write_tables(out, resamples=resamples, seed=seed)
    meta["finished_at"] = datetime.now(timezone.utc).isoformat()
    (out / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return {"out": str(out), "tables": tables}
