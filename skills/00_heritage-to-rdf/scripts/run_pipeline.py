#!/usr/bin/env python3
"""Orchestrate the end-to-end transformation of cultural heritage data into a validated RDF knowledge graph.

Operates natively within an isolated RunWorkspace under runs/<run_id>/, tracking provenance
across stages 00_preprocessed.json through 04_shacl_report.json in manifest.json.
Aligned with ADR-0003 and GLOSSARY.md.

Usage:
  python run_pipeline.py [--run-dir DIR] [input_path] [--ontology heritagegraph|cidoc-crm] [--base URI]
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Optional, Tuple, Union

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = Path(__file__).resolve().parents[1].parent
COMMON_DIR = SKILLS_DIR / "common"

for d in (COMMON_DIR,):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

try:
    from run_workspace import RunWorkspace, compute_sha256
except ImportError:
    RunWorkspace = None


STAGE0_EXTENSIONS = (".pdf", ".csv", ".tsv", ".xlsx", ".json", ".txt", ".xml", ".tei")


def find_skill_dir(base_name: str) -> Path:
    """Find skill directory with or without numeric prefix."""
    for path in SKILLS_DIR.iterdir():
        if path.is_dir() and (path.name == base_name or path.name.endswith(f"_{base_name}")):
            return path
    return SKILLS_DIR / base_name


def run_subcommand(cmd, ws=None):
    print("$", " ".join(map(str, cmd)))
    rc = subprocess.run([str(c) for c in cmd]).returncode
    if rc != 0 and ws is not None:
        # A stage that died without recording its outcome must not stay in_progress.
        ws.close_open_stages(f"stage process exited with code {rc}")
    return rc


def stale_extraction(ws) -> Optional[str]:
    """Return the changed upstream file name if 01 is stale relative to it, else None.

    01 is stale when its last validated attempt recorded a different hash for an upstream
    input (e.g. 00_preprocessed.json) and 01 itself has not been re-authored since.
    """
    att = ws.last_success_attempt(1)
    changed = ws.changed_inputs(1)
    if not att or not changed:
        return None
    p1 = ws.artifact_path(1)
    recorded_out = {o["path"]: o.get("sha256") for o in att.get("outputs", [])}
    if recorded_out.get(p1.name) == compute_sha256(p1):
        return changed[0]
    return None


def run_pipeline(
    input_path: Optional[Union[str, Path]] = None,
    run_dir: Optional[Union[str, Path]] = None,
    ontology: str = "heritagegraph",
    base_uri: str = "https://w3id.org/heritagegraph/",
    shapes: Optional[Union[str, Path]] = None,
    interactive: bool = False,
    force: bool = False,
    mirror: Optional[Union[str, Path]] = None,
) -> Tuple[int, Path]:
    """Run pipeline stages sequentially inside an isolated RunWorkspace.

    Returns (rc, run_dir) so callers act on exactly the run that was created or given.
    """
    ws = None
    inp = Path(input_path) if input_path else None

    if run_dir:
        if inp and inp.is_file() and (force or not (Path(run_dir) / "manifest.json").exists()):
            ws = RunWorkspace.init(inp, run_dir=run_dir, force=force)
        else:
            ws = RunWorkspace(run_dir)
    elif inp and inp.is_dir():
        ws = RunWorkspace(inp)
    elif inp and inp.is_file():
        if inp.name in ("01_extracted.json", "02_resolved.json") and (inp.parent / "manifest.json").exists():
            ws = RunWorkspace(inp.parent)
        else:
            ws = RunWorkspace.init(inp)
    else:
        raise ValueError("Must provide either an input file or a --run-dir")

    extract_dir = find_skill_dir("heritage-extract")
    resolve_dir = find_skill_dir("heritage-entity-resolution")
    mapper_dir = find_skill_dir("heritage-rdf-mapper")
    validator_dir = find_skill_dir("heritage-shacl-validate")

    # Stage 0: Ingestion if raw file exists and 00_preprocessed.json missing
    if inp and inp.is_file() and inp.suffix.lower() in STAGE0_EXTENSIONS and (force or not ws.artifact_path(0).exists()):
        rc = run_subcommand([
            sys.executable, extract_dir / "scripts" / "ingest_raw.py",
            str(inp), "--run-dir", str(ws.run_dir), "--use-existing"
        ], ws)
        if rc != 0:
            ws.finalize(status="failed", summary={"failed_stage": "stage_00_ingest"})
            return rc, ws.run_dir

    # Stage 1 is LLM-authored and cannot be produced by this orchestrator.
    if not ws.artifact_path(1).exists() and not ws.artifact_path(2).exists():
        print(
            f"Stage 1 extraction required: {ws.artifact_path(1).name} not found in {ws.run_dir}. "
            "Author it with the heritage-extract skill, then rerun.",
            file=sys.stderr,
        )
        ws.finalize(status="failed", summary={"failed_stage": "stage_01_extract"})
        return 1, ws.run_dir

    # Stage 1: Validate extraction if 01_extracted.json exists
    p1 = ws.artifact_path(1)
    if p1.exists():
        stale = stale_extraction(ws)
        if stale:
            print(
                f"Stale artifact: {p1.name} was extracted from an earlier {stale}, which has since changed. "
                f"Stage 1 is LLM-authored and cannot be regenerated here; re-author {p1.name} "
                f"with the heritage-extract skill, then rerun.",
                file=sys.stderr,
            )
            ws.finalize(status="failed", summary={"failed_stage": "stage_01_extract"})
            return 1, ws.run_dir
        rc = run_subcommand([
            sys.executable, extract_dir / "scripts" / "validate_extraction.py",
            "--run-dir", str(ws.run_dir)
        ], ws)
        if rc != 0:
            ws.finalize(status="failed", summary={"failed_stage": "stage_01_extract"})
            return rc, ws.run_dir

    # Stage 2: Entity resolution if 01_extracted.json exists and (02_resolved.json missing or interactive review requested)
    p2 = ws.artifact_path(2)
    log = ws.run_dir / "decisions.jsonl"
    decided = log.exists() and p2.exists() and log.stat().st_mtime_ns > p2.stat().st_mtime_ns
    if p1.exists() and (not p2.exists() or interactive or decided or bool(ws.changed_inputs(2))):
        resolve_cmd = [
            sys.executable, resolve_dir / "scripts" / "resolve_entities.py",
            "--run-dir", str(ws.run_dir), "--base", base_uri
        ]
        if mirror:
            resolve_cmd.extend(["--mirror", str(mirror)])
        if interactive:
            resolve_cmd.append("--interactive")
        rc = run_subcommand(resolve_cmd, ws)
        if rc != 0:
            ws.finalize(status="failed", summary={"failed_stage": "stage_02_resolve"})
            return rc, ws.run_dir

    # Stage 3: Map to RDF
    mapping_file = mapper_dir / f"assets/mappings/{ontology}.yaml"
    rc = run_subcommand([
        sys.executable, mapper_dir / "scripts" / "map_to_rdf.py",
        "--run-dir", str(ws.run_dir),
        "--mapping", str(mapping_file),
        "--base", base_uri,
    ], ws)
    if rc != 0:
        ws.finalize(status="failed", summary={"failed_stage": "stage_03_map"})
        return rc, ws.run_dir

    # Stage 4: SHACL Validation
    shapes_path = Path(shapes) if shapes else validator_dir / "assets" / "shapes" / "HeritageGraph.shacl.ttl"
    if not shapes_path.exists():
        shapes_path = validator_dir / f"assets/shapes/{ontology}.shacl.ttl"
    if not shapes_path.exists():
        shapes_path = REPO_ROOT / "schemas" / "HeritageGraph.shacl.ttl"

    validate_cmd = [
        sys.executable, validator_dir / "scripts" / "validate.py",
        "--run-dir", str(ws.run_dir),
        "--shapes", str(shapes_path)
    ]
    if ontology != "heritagegraph":
        validate_cmd.append("--allow-crm-only")  # alternate mappings emit no heritageGraph: instances
    rc = run_subcommand(validate_cmd, ws)

    ws.record_provenance(
        mapping=mapping_file,
        shapes=shapes_path,
        gazetteers_dir=find_skill_dir("heritage-entity-resolution") / "assets" / "gazetteers",
    )

    # Finalize workspace manifest
    p4 = ws.artifact_path(4)
    total_triples = 0
    if p4.exists():
        try:
            with open(p4, "r", encoding="utf-8") as f:
                rep = json.load(f)
                total_triples = rep.get("triples", 0)
        except Exception:
            pass

    # Validator contract: rc 0 = conforms, rc 1 = violations found, rc >= 2 = validator crashed.
    if rc >= 2:
        ws.finalize(status="failed", summary={"failed_stage": "stage_04_validate"})
        return rc, ws.run_dir

    ws.finalize(
        status="completed" if rc == 0 else "violations",
        summary={
            "shacl_conformant": rc == 0,
            "total_triples": total_triples,
            "ontology": ontology
        }
    )
    return rc, ws.run_dir


def main():
    ap = argparse.ArgumentParser(description="Orchestrate HeritageGraph transformation pipeline.")
    ap.add_argument("input", nargs="?", default=None, help="Input source file or run directory")
    ap.add_argument("--run-dir", default=None, help="Pipeline run directory")
    ap.add_argument("--ontology", default="heritagegraph",
                    help="Target ontology mapping (default: heritagegraph; alternate: cidoc-crm)")
    ap.add_argument("--base", default="https://w3id.org/heritagegraph/", help="Base URI for local minting")
    ap.add_argument("--shapes", default=None, help="Path to SHACL shapes file")
    ap.add_argument("--interactive", "-i", action="store_true", help="Launch interactive human review in Stage 2")
    ap.add_argument("--force", action="store_true",
                    help="Re-initialise an existing run directory (previous manifest is archived)")
    args = ap.parse_args()

    rc, _ = run_pipeline(
        input_path=args.input,
        run_dir=args.run_dir,
        ontology=args.ontology,
        base_uri=args.base,
        shapes=args.shapes,
        interactive=args.interactive,
        force=args.force,
    )
    return rc


if __name__ == "__main__":
    sys.exit(main())
