"""E6 reproducibility checks (evals plan section 4, E6; issue #73).

Public API (also a CLI via ``python -m eval.reproducibility`` or ``main(argv)``):

- run_identity(extracted, runs, mirror, workdir): rerun Stages 2-6 ``runs`` times from a fixed
  ``01_extracted.json`` on fresh run directories; report byte identity and RDF isomorphism of
  ``03_graph.ttl`` and per-file identity of the Stage 6 bundle.
- inject_faults(extracted, mirror, workdir): inject four faults and report, per fault type,
  whether the manifest machinery detects it. Undetected faults are reported as such.
- stage1_agreement(paths): pairwise entity-level F1 across repeated Stage 1 outputs.

Fault injection edits repo files (a gazetteer, an untracked marker file) in place and always
restores them in a ``finally`` block.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import itertools
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
for _d in (REPO_ROOT / "src", REPO_ROOT / "skills" / "common"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from hg.cli import main as _hg_main  # noqa: E402
from run_workspace import RunWorkspace  # noqa: E402

GAZETTEER_DIR = REPO_ROOT / "skills" / "02_heritage-entity-resolution" / "assets" / "gazetteers"
BUNDLE_DIRNAME = "06_contribution_bundle"
HG = "https://cair-nepal.org/heritagegraph/"
RDFS_LABEL = "http://www.w3.org/2000/01/rdf-schema#label"


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _hg_run(run_dir: Path, mirror: Optional[Path]) -> int:
    argv = ["run", "--run-dir", str(run_dir)]
    if mirror:
        argv += ["--mirror", str(mirror)]
    return _hg_main(argv)


def _fresh_run(extracted: Path, run_dir: Path, mirror: Optional[Path]) -> RunWorkspace:
    ws = RunWorkspace.init(source_path="e6-reproducibility.json", run_dir=run_dir)
    shutil.copyfile(extracted, ws.artifact_path(1))
    rc = _hg_run(run_dir, mirror)
    if rc != 0:
        raise RuntimeError(f"hg run failed (rc={rc}) in {run_dir}")
    return ws


# --- identity across reruns --------------------------------------------------------------

def run_identity(extracted: Path, runs: int, mirror: Optional[Path], workdir: Path) -> Dict[str, Any]:
    from rdflib import Graph
    from rdflib.compare import isomorphic

    workdir = Path(workdir)
    graphs: List[Path] = []
    bundles: List[Dict[str, str]] = []
    errors: List[str] = []
    for i in range(runs):
        try:
            ws = _fresh_run(Path(extracted), workdir / f"identity-{i:02d}", mirror)
        except Exception as exc:  # a failed run counts against the identity rates
            errors.append(f"run {i}: {exc}")
            continue
        graphs.append(ws.artifact_path(3))
        bdir = ws.run_dir / BUNDLE_DIRNAME
        bundles.append({p.name: _sha(p) for p in sorted(bdir.iterdir()) if p.is_file()})

    completed = len(graphs)
    ref_bytes = graphs[0].read_bytes() if graphs else None
    ref_graph = Graph().parse(graphs[0], format="turtle") if graphs else None
    byte_ok = sum(1 for g in graphs if g.read_bytes() == ref_bytes)
    iso_ok = sum(1 for g in graphs if isomorphic(Graph().parse(g, format="turtle"), ref_graph))

    names = sorted(set().union(*bundles)) if bundles else []
    file_identity = {
        n: sum(1 for b in bundles if b.get(n) == bundles[0].get(n)) / runs for n in names
    }
    return {
        "runs": runs,
        "completed": completed,
        "graph_byte_identical_rate": byte_ok / runs if runs else 0.0,
        "graph_isomorphic_rate": iso_ok / runs if runs else 0.0,
        "bundle_file_identity": file_identity,
        "bundle_identical_rate": sum(1 for b in bundles if b == bundles[0]) / runs if bundles else 0.0,
        "errors": errors,
    }


# --- fault injection ---------------------------------------------------------------------

@contextlib.contextmanager
def _patched_file(path: Path, new_bytes: bytes) -> Iterator[None]:
    original = path.read_bytes()
    path.write_bytes(new_bytes)
    try:
        yield
    finally:
        path.write_bytes(original)


def _attempts(ws: RunWorkspace) -> int:
    return len(ws.load_manifest()["stages"]["stage_02_resolve"]["attempts"])


def _gazetteer_mismatch(ws: RunWorkspace) -> bool:
    recorded = ws.load_manifest()["provenance"]["gazetteers"]
    return any(_sha(GAZETTEER_DIR / Path(g["path"]).name) != g["sha256"] for g in recorded)


def _result(changed_inputs: bool, mismatch: bool, regenerated: bool, note: str) -> Dict[str, Any]:
    return {
        "detected": changed_inputs or mismatch,
        "channels": {
            "changed_inputs": changed_inputs,
            "manifest_hash_mismatch": mismatch,
            "regenerated": regenerated,
        },
        "note": note,
    }


def inject_faults(extracted: Path, mirror: Path, workdir: Path) -> Dict[str, Any]:
    """Inject each fault into a completed run and report which detection channels fire.

    Channels: ``changed_inputs`` (RunWorkspace.changed_inputs for Stage 2), ``manifest_hash_mismatch``
    (a hash or flag recorded in the manifest no longer matches reality), and ``regenerated``
    (a second ``hg run`` re-executed Stage 2). ``detected`` is true if either of the first two fires.
    """
    workdir = Path(workdir)
    extracted, mirror = Path(extracted), Path(mirror)
    report: Dict[str, Any] = {}

    # 1. edited 01_extracted.json
    ws = _fresh_run(extracted, workdir / "fault-extraction", mirror)
    before_graph, before_attempts = ws.artifact_path(3).read_bytes(), _attempts(ws)
    doc = json.loads(ws.artifact_path(1).read_text(encoding="utf-8"))
    doc["structures"].append(
        dict(doc["structures"][0], id="heritageGraph:struct-e6-edit", name="E6 Edited Mandir"))
    ws.artifact_path(1).write_text(json.dumps(doc), encoding="utf-8")
    ci = bool(ws.changed_inputs(2))
    _hg_run(ws.run_dir, mirror)
    regen = _attempts(ws) > before_attempts and ws.artifact_path(3).read_bytes() != before_graph
    report["edited_extraction"] = _result(
        ci, False, regen, "changed_inputs names 01_extracted.json; a rerun regenerates 02 and 03.")

    # 2. changed gazetteer row (repo file, restored afterwards)
    ws = _fresh_run(extracted, workdir / "fault-gazetteer", mirror)
    target = GAZETTEER_DIR / "example-nepal.csv"
    changed = target.read_text(encoding="utf-8").replace("/place/patan,", "/place/patan-e6-changed,", 1)
    before_attempts = _attempts(ws)
    with _patched_file(target, changed.encode("utf-8")):
        ci = bool(ws.changed_inputs(2))
        mismatch = _gazetteer_mismatch(ws)
        _hg_run(ws.run_dir, mirror)
        regen = _attempts(ws) > before_attempts
    report["changed_gazetteer_row"] = _result(
        ci, mismatch, regen,
        "Gazetteer hashes are recorded in the manifest but are not Stage 2 inputs: comparing them "
        "detects the change, while changed_inputs and a plain rerun do not regenerate Stage 2.")

    # 3. replaced snapshot
    ws = _fresh_run(extracted, workdir / "fault-snapshot", mirror)
    snap = workdir / "fault-snapshot-mirror.nt"
    shutil.copyfile(mirror, snap)
    _hg_run(ws.run_dir, snap)  # record the copy as the run's mirror
    recorded = ws.load_manifest()["mirror"]["sha256"]
    before_attempts = _attempts(ws)
    snap.write_bytes(snap.read_bytes() + f'<{HG}struct-e6-swap> <{RDFS_LABEL}> "Swapped" .\n'.encode("utf-8"))
    ci = bool(ws.changed_inputs(2))
    mismatch = _sha(snap) != recorded
    _hg_run(ws.run_dir, snap)
    regen = _attempts(ws) > before_attempts
    restamped = ws.load_manifest()["mirror"]["sha256"] != recorded
    report["replaced_snapshot"] = _result(
        ci, mismatch, regen,
        "Manifest mirror.sha256 differs from the swapped file; Stage 2 is not re-executed "
        f"(the diff gate reruns and the manifest mirror hash is re-stamped: {restamped}).")

    # 4. dirty working tree
    base = _fresh_run(extracted, workdir / "fault-dirty-base", mirror)
    base_dirty = base.load_manifest()["environment"]["git_dirty"]
    marker = REPO_ROOT / "_e6_dirty_marker.tmp"
    try:
        marker.write_text("dirty", encoding="utf-8")
        dirty_ws = _fresh_run(extracted, workdir / "fault-dirty-new", mirror)
        new_dirty = dirty_ws.load_manifest()["environment"]["git_dirty"]
        stale_ci = bool(base.changed_inputs(2))
    finally:
        marker.unlink(missing_ok=True)
    flipped = base_dirty is False and new_dirty is True
    note = ("A fresh run records git_dirty=true; an existing run's manifest is not updated, "
            "and outputs are not regenerated.")
    if base_dirty is not False:
        note = f"Not testable: baseline git_dirty was {base_dirty!r}, so a flip could not be observed."
    report["dirty_working_tree"] = _result(stale_ci, flipped, False, note)
    return report


# --- Stage 1 agreement -------------------------------------------------------------------

def _entities(path: Path) -> set:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    out = set()
    for key, val in doc.items():
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    label = item.get("name") or item.get("label") or item.get("id") or ""
                    out.add((key, " ".join(str(label).casefold().split())))
    return out


def _f1(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    tp = len(a & b)
    if tp == 0:
        return 0.0
    p, r = tp / len(b), tp / len(a)
    return 2 * p * r / (p + r)


def stage1_agreement(paths: Iterable[Path]) -> Dict[str, Any]:
    """Pairwise entity F1 (collection + folded name) across repeated Stage 1 extractions."""
    paths = [Path(p) for p in paths]
    ents = {p: _entities(p) for p in paths}
    pairs = [
        {"pair": [a.name, b.name], "f1": _f1(ents[a], ents[b])}
        for a, b in itertools.combinations(paths, 2)
    ]
    f1s = [p["f1"] for p in pairs]
    return {
        "n_extractions": len(paths),
        "pairs": pairs,
        "mean_f1": sum(f1s) / len(f1s) if f1s else None,
        "min_f1": min(f1s) if f1s else None,
        "max_f1": max(f1s) if f1s else None,
    }


# --- entry point -------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    """Entry point for the E6 report. Wire as ``hg eval reproducibility`` by calling ``main(rest_argv)``."""
    ap = argparse.ArgumentParser(prog="eval.reproducibility", description="E6 reproducibility checks.")
    ap.add_argument("--extracted", required=True, type=Path, help="fixed 01_extracted.json")
    ap.add_argument("--runs", type=int, default=10)
    ap.add_argument("--mirror", type=Path, required=True, help="mirror snapshot (.nt)")
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument("--stage1", nargs="*", type=Path, default=[], help="stored repeated Stage 1 outputs")
    ap.add_argument("--out", type=Path, default=None, help="write the JSON report here")
    args = ap.parse_args(argv)

    report = {
        "identity": run_identity(args.extracted, args.runs, args.mirror, args.workdir),
        "fault_injection": inject_faults(args.extracted, args.mirror, args.workdir),
        "stage1_agreement": stage1_agreement(args.stage1),
    }
    text = json.dumps(report, indent=2)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
