#!/usr/bin/env python3
"""Unified CLI facade for HeritageGraph skills and transformation pipeline (hg).

Commands:
  hg sync    : Anonymously fetch ontology artifacts and KG snapshots from S3 Open Data
  hg doctor  : Non-blocking diagnostic checks for environment, dependencies, and network
  hg run     : End-to-end transformation from raw documents to validated graph & bundle
  hg diff    : Compare generated graph against local KG mirror (Stage 05)
  hg eval score : Score a system output against a gold benchmark
  hg eval run   : Run conditions x repetitions over a split and write tables
  hg bundle  : Package validated run into contribution bundle (Stage 06)
"""
import argparse
import sys
from pathlib import Path
from typing import List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = REPO_ROOT / "skills"
SRC_DIR = REPO_ROOT / "src"
COMMON_DIR = SKILLS_DIR / "common"

for d in (SRC_DIR, COMMON_DIR):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))


def cmd_sync(args: argparse.Namespace) -> int:
    from hg.sync import S3SyncManager, sync_assets

    cache_dir = Path(args.cache_dir) if args.cache_dir else None
    bucket_url = args.bucket if hasattr(args, "bucket") and args.bucket else None

    target = "all"
    if getattr(args, "ontology_only", False):
        target = "ontology"
    elif getattr(args, "snapshots_only", False):
        target = "snapshot"

    # A mirror built from the public endpoint is not the published snapshot: always try to replace it.
    from hg.remote_mirror import is_endpoint_mirror

    rebuild = not args.offline and target != "ontology" and is_endpoint_mirror(cache_dir)

    try:
        results = sync_assets(
            cache_dir=cache_dir,
            force=rebuild,
            target=target,
            offline=args.offline,
            bucket=bucket_url if bucket_url else "cair-nepal-heritagegraph-opendata",
        )
        print("Sync completed successfully.")
        return 0
    except Exception as exc:
        missing = "404" in str(exc) and not bucket_url and not args.offline and target != "ontology"
        if missing:
            try:
                from hg.remote_mirror import sync_from_endpoint

                if target == "all":
                    sync_assets(cache_dir=cache_dir, target="ontology")
                path = sync_from_endpoint(cache_dir)
                print(f"No snapshot is published yet; built a mirror from the public endpoint: {path}")
                return 0
            except Exception as fallback:
                print(f"Public endpoint fallback failed: {fallback}", file=sys.stderr)
        print(f"Error during sync: {exc}", file=sys.stderr)
        return 1


def cmd_doctor(args: argparse.Namespace) -> int:
    from hg.doctor import run_doctor

    cache_dir = Path(args.cache_dir) if args.cache_dir else None
    rep = run_doctor(cache_dir=cache_dir, check_network=not args.no_network, verbose=True)
    return 0 if rep["healthy"] else 1


def cmd_diff(args: argparse.Namespace) -> int:
    if getattr(args, "between", None):
        return cmd_diff_between(*args.between)
    if not args.mirror:
        print("hg diff needs --mirror SNAPSHOT (or --between RUN_A RUN_B)", file=sys.stderr)
        return 2
    diff_script = SKILLS_DIR / "05_heritage-diff" / "scripts" / "diff_graph.py"
    if str(diff_script.parent) not in sys.path:
        sys.path.insert(0, str(diff_script.parent))

    from diff_graph import main as diff_main

    argv = []
    if args.graph:
        argv.append(args.graph)
    if args.run_dir:
        argv.extend(["--run-dir", args.run_dir])
    if args.mirror:
        argv.extend(["--mirror", args.mirror])
    if args.out:
        argv.extend(["--out", args.out])
    if args.no_fail:
        argv.append("--no-fail-on-duplicates")

    return diff_main(argv)


def cmd_bundle(args: argparse.Namespace) -> int:
    bundle_script = SKILLS_DIR / "06_heritage-contribute" / "scripts" / "package_bundle.py"
    if str(bundle_script.parent) not in sys.path:
        sys.path.insert(0, str(bundle_script.parent))

    from package_bundle import main as bundle_main

    argv = []
    if args.run_dir:
        argv.append(args.run_dir)
    if args.out:
        argv.extend(["--out", args.out])
    if args.run_id:
        argv.extend(["--run-id", args.run_id])
    if getattr(args, "public_only", False):
        argv.append("--public-only")

    return bundle_main(argv)


def cmd_diff_between(a: str, b: str) -> int:
    from hg.commands import render
    from hg.explore import diff_between

    print(render(diff_between(Path(a), Path(b))))
    return 0


def cmd_eval_score(args: argparse.Namespace) -> int:
    import json

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from eval.gold import GoldError
    from eval.score import score_path

    try:
        opts = {}
        if getattr(args, "snapshot", None):
            opts = {"snapshot": args.snapshot, "seed": args.seed, "share": args.s_minus_share}
        metrics = score_path(args.gold, args.system, **opts)
    except (GoldError, FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    text = json.dumps(metrics, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


def cmd_eval_compare(args: argparse.Namespace) -> int:
    import json

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from eval.stats import compare_metrics

    try:
        a = json.loads(Path(args.a).read_text(encoding="utf-8"))
        b = json.loads(Path(args.b).read_text(encoding="utf-8"))
        report = compare_metrics(a, b, metrics=args.metric, primary=args.primary or [],
                                 test=args.test, n_resamples=args.resamples, seed=args.seed)
    except (OSError, ValueError, KeyError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


def cmd_eval_pool(args: argparse.Namespace) -> int:
    import json

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from eval import pooling
    from eval.gold import GoldError

    def _load(p):
        return json.loads(Path(p).read_text(encoding="utf-8"))

    try:
        if args.action == "export":
            if not args.system or not args.out:
                raise ValueError("pool export needs --system (one or more) and --out")
            adjudication, key = pooling.export_pool(args.gold, args.system, args.seed)
            Path(args.out).write_text(json.dumps(adjudication, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            if args.key:
                Path(args.key).write_text(json.dumps(key, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"Exported {len(adjudication['items'])} items to adjudicate")
        else:
            if not args.adjudication:
                raise ValueError("pool import needs --adjudication")
            summary = pooling.import_pool(args.gold, _load(args.adjudication), _load(args.key) if args.key else None)
            print(json.dumps(summary, indent=2))
    except (GoldError, FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_eval_reproduce(args: argparse.Namespace) -> int:
    """E6 reproducibility report: pass the remaining arguments to eval.reproducibility.main."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from eval import reproducibility

    return reproducibility.main(args.rest)


def cmd_eval_run(args: argparse.Namespace) -> int:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from eval import runner
    from eval.gold import GoldError

    try:
        conds = [c.strip() for c in args.conditions.split(",") if c.strip()]
        extractor = runner.resolve_extractor(args.extractor) if args.extractor else None
        llm = runner.load_llm(args.llm) if args.llm else None
        res = runner.run_experiment(
            args.benchmark, args.out, conds, reps=args.reps, split=args.split, lock_test=args.lock_test,
            extractor=extractor, llm=llm, snapshot=args.snapshot, seed=args.seed,
            share=args.s_minus_share, resamples=args.resamples)
    except (GoldError, FileNotFoundError, ValueError, AttributeError, ImportError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Results in {res['out']}; tables: {res['tables']['markdown']}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from hg.doctor import check_repo_layout

    layout_err = check_repo_layout()
    if layout_err:
        print(layout_err, file=sys.stderr)
        return 1
    if args.mirror and not Path(args.mirror).is_file():
        print(f"Mirror snapshot not found or not a file: {args.mirror}", file=sys.stderr)
        return 1

    pipeline_script = SKILLS_DIR / "00_heritage-to-rdf" / "scripts" / "run_pipeline.py"
    if str(pipeline_script.parent) not in sys.path:
        sys.path.insert(0, str(pipeline_script.parent))

    from run_pipeline import run_pipeline

    # Resolve mirror snapshot if not explicitly provided
    mirror_path = args.mirror
    mirror_verification = "unverified"
    if not mirror_path:
        from hg.cache import resolve_mirror_snapshot

        try:
            mirror_path = str(resolve_mirror_snapshot(args.cache_dir))
            mirror_verification = "verified"
        except FileNotFoundError:
            mirror_path = None  # no synced snapshot: diff gate is skipped
            print("WARNING: no KG snapshot, so the duplicate check is SKIPPED. Run `hg sync`.", file=sys.stderr)
        except ValueError as exc:  # includes ChecksumMismatchError
            print(f"Mirror snapshot verification failed: {exc}", file=sys.stderr)
            return 1

    rc, run_path = run_pipeline(
        input_path=args.input,
        run_dir=args.run_dir,
        ontology=args.ontology,
        base_uri=args.base,
        shapes=args.shapes,
        interactive=args.interactive,
        force=args.force,
        mirror=mirror_path,
    )
    if rc != 0:
        return rc

    # Run Stage 5 (diff) if mirror is available
    if mirror_path:
        from run_workspace import RunWorkspace

        RunWorkspace(run_path).record_mirror(mirror_path, mirror_verification)
        diff_script = SKILLS_DIR / "05_heritage-diff" / "scripts" / "diff_graph.py"
        if str(diff_script.parent) not in sys.path:
            sys.path.insert(0, str(diff_script.parent))
        from diff_graph import main as diff_main

        diff_rc = diff_main([
            "--run-dir", str(run_path),
            "--mirror", mirror_path,
        ])
        if diff_rc != 0:
            print("Stage 05 Diff Gate failed: duplicate entities detected.", file=sys.stderr)
            return diff_rc

    # Run Stage 6 (bundle) on the same run directory
    bundle_script = SKILLS_DIR / "06_heritage-contribute" / "scripts" / "package_bundle.py"
    if str(bundle_script.parent) not in sys.path:
        sys.path.insert(0, str(bundle_script.parent))
    from package_bundle import main as bundle_main

    bundle_rc = bundle_main([str(run_path)])
    if bundle_rc != 0:
        return bundle_rc

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hg",
        description="HeritageGraph CLI - transform, validate, diff, and contribute cultural heritage data.",
    )
    subparsers = parser.add_subparsers(dest="command", help="Subcommand to execute")

    # hg sync
    p_sync = subparsers.add_parser("sync", help="Synchronize ontology assets and KG snapshot from S3")
    p_sync.add_argument("--cache-dir", default=None, help="Cache directory (default: $HG_CACHE_DIR or ~/.cache/heritagegraph)")
    p_sync.add_argument("--offline", action="store_true", help="Use local cache without querying remote S3")
    p_sync.add_argument("--ontology-only", action="store_true", help="Sync only ontology schemas and shapes")
    p_sync.add_argument("--snapshots-only", action="store_true", help="Sync only latest knowledge graph snapshot")
    p_sync.add_argument("--bucket", default=None, help="Custom S3 bucket base URL")
    p_sync.set_defaults(func=cmd_sync)

    # hg doctor
    p_doc = subparsers.add_parser("doctor", help="Check environment, dependencies, cache, and connectivity")
    p_doc.add_argument("--cache-dir", default=None, help="Cache directory to inspect")
    p_doc.add_argument("--no-network", action="store_true", help="Skip remote endpoint connectivity checks")
    p_doc.set_defaults(func=cmd_doctor)

    # hg run
    p_run = subparsers.add_parser("run", help="Run end-to-end transformation pipeline (Stages 01-06)")
    p_run.add_argument("input", nargs="?", default=None, help="Input source document (PDF, CSV/TSV/XLSX, JSON, TXT, TEI-XML) or run dir")
    p_run.add_argument("--run-dir", default=None, help="Existing pipeline run workspace directory")
    p_run.add_argument("--mirror", default=None, help="Path to local KG mirror snapshot (.nt/.ttl)")
    p_run.add_argument("--cache-dir", default=None, help="Cache directory holding snapshot")
    p_run.add_argument("--ontology", default="heritagegraph", help="Ontology mapping (default: heritagegraph)")
    p_run.add_argument("--base", default="https://w3id.org/heritagegraph/", help="Base URI for local minting")
    p_run.add_argument("--shapes", default=None, help="Path to SHACL shapes file")
    p_run.add_argument("--interactive", "-i", action="store_true", help="Enable HITL interactive review in Stage 2")
    p_run.add_argument("--force", action="store_true",
                       help="Re-initialise an existing run directory, archiving its previous manifest")
    p_run.set_defaults(func=cmd_run)

    # hg diff
    p_diff = subparsers.add_parser("diff", help="Diff triplified graph against local KG mirror (Stage 05)")
    p_diff.add_argument("graph", nargs="?", default=None, help="Path to 03_graph.ttl or run directory")
    p_diff.add_argument("--run-dir", default=None, help="Pipeline run directory")
    p_diff.add_argument("--between", nargs=2, metavar=("RUN_A", "RUN_B"), help="Compare two runs or graphs")
    p_diff.add_argument("--mirror", default=None, help="Path to local KG mirror snapshot (.nt/.ttl)")
    p_diff.add_argument("--out", default=None, help="Output diff report JSON path")
    p_diff.add_argument("--no-fail", action="store_true", help="Do not exit with error on suspected duplicates")
    p_diff.set_defaults(func=cmd_diff)

    # hg bundle
    p_bundle = subparsers.add_parser("bundle", help="Package a completed run into a contribution bundle (Stage 06)")
    p_bundle.add_argument("run_dir", nargs="?", default=None, help="Pipeline run directory")
    p_bundle.add_argument("--out", default=None, help="Output contribution bundle directory")
    p_bundle.add_argument("--run-id", default=None, help="Override contribution run ID")
    p_bundle.add_argument("--public-only", action="store_true",
                          help="Leave out triples about entities from restricted source material")
    p_bundle.set_defaults(func=cmd_bundle)

    # hg eval
    p_eval = subparsers.add_parser("eval", help="Evaluation harness commands")
    eval_sub = p_eval.add_subparsers(dest="eval_command")
    p_score = eval_sub.add_parser("score", help="Score a system output against a gold benchmark (metrics JSON)")
    p_score.add_argument("--gold", required=True, help="Benchmark directory, or one gold document directory")
    p_score.add_argument("--system", required=True,
                         help="System output: per-document run dirs / .ttl / Container JSON under a root, or one of them")
    p_score.add_argument("--out", default=None, help="Write metrics JSON here instead of stdout")
    p_score.add_argument("--snapshot", default=None,
                         help="KG snapshot S (.nt/.ttl): adds identity metrics under S and the seeded S-minus")
    p_score.add_argument("--seed", type=int, default=0, help="Seed for the S-minus draw (default 0)")
    p_score.add_argument("--s-minus-share", type=float, default=0.3,
                         help="Share of gold in-KG entities removed in S-minus (default 0.3)")
    p_score.set_defaults(func=cmd_eval_score)
    p_cmp = eval_sub.add_parser("compare", help="Paired bootstrap CIs, test and Holm correction for two scored systems")
    p_cmp.add_argument("--a", required=True, help="Metrics JSON from `hg eval score` for system A")
    p_cmp.add_argument("--b", required=True, help="Metrics JSON for system B (differences are A - B)")
    p_cmp.add_argument("--metric", action="append", required=True, help="Dotted metric path, e.g. triples.f1 (repeatable)")
    p_cmp.add_argument("--primary", action="append", help="Metric in the primary set (repeatable; Holm over these)")
    p_cmp.add_argument("--test", choices=["permutation", "wilcoxon"], default="permutation")
    p_cmp.add_argument("--resamples", type=int, default=10000)
    p_cmp.add_argument("--seed", type=int, default=0)
    p_cmp.add_argument("--out", default=None, help="Write report JSON here instead of stdout")
    p_cmp.set_defaults(func=cmd_eval_compare)
    p_run_eval = eval_sub.add_parser("run", help="Run conditions x repetitions over a split; write results JSON and tables")
    p_run_eval.add_argument("--benchmark", required=True, help="Benchmark directory with a splits.json (see eval/splits.py)")
    p_run_eval.add_argument("--out", required=True, help="Output directory (results/, systems/, tables.md)")
    p_run_eval.add_argument("--conditions", default="Full,B0,B1", help="Comma list of Full,B0,B1,A-noKG,A-noFeedback")
    p_run_eval.add_argument("--reps", type=int, default=3, help="Repetitions per condition (default 3)")
    p_run_eval.add_argument("--split", default="dev", choices=["dev", "validation", "test"])
    p_run_eval.add_argument("--lock-test", action="store_true",
                            help="Required to run the test split; run it once, after freezing on dev")
    p_run_eval.add_argument("--extractor", default=None,
                            help="Stage 1 extractor for pipeline conditions: module:attr | file.py:attr | cmd:<template> | predicted")
    p_run_eval.add_argument("--llm", default=None, help="LLMClient for B0/B1: module:attr | file.py:attr")
    p_run_eval.add_argument("--snapshot", default=None, help="Frozen KG snapshot (.nt/.ttl): Stage 5, B1 candidates, identity (S, S-minus)")
    p_run_eval.add_argument("--seed", type=int, default=0, help="Seed for the S-minus draw and bootstrap (default 0)")
    p_run_eval.add_argument("--s-minus-share", type=float, default=0.3, help="Share of in-KG gold entities removed for S-minus")
    p_run_eval.add_argument("--resamples", type=int, default=10000, help="Bootstrap resamples (default 10000)")
    p_run_eval.set_defaults(func=cmd_eval_run)
    p_pool = eval_sub.add_parser("pool", help="Pooling: blinded export of unmatched predictions / import of judgments")
    p_pool.add_argument("action", choices=["export", "import"])
    p_pool.add_argument("--gold", required=True, help="Benchmark directory, or one gold document directory")
    p_pool.add_argument("--system", action="append", default=[], help="export: a system output (repeat per system)")
    p_pool.add_argument("--seed", type=int, default=0, help="export: shuffle seed (default 0)")
    p_pool.add_argument("--out", default=None, help="export: blinded adjudication file")
    p_pool.add_argument("--key", default=None, help="export: write the unblinded key here; import: read it for provenance")
    p_pool.add_argument("--adjudication", default=None, help="import: adjudication file with judgments")
    p_pool.set_defaults(func=cmd_eval_pool)
    p_repro = eval_sub.add_parser(
        "reproduce", help="E6 reproducibility checks (identity across reruns, fault injection, Stage 1 agreement)",
        description="Arguments after `reproduce` go to eval.reproducibility: --extracted FILE --mirror FILE "
                    "--workdir DIR [--runs N] [--stage1 FILE...] [--out FILE]")
    p_repro.add_argument("rest", nargs=argparse.REMAINDER, help="arguments for eval.reproducibility")
    p_repro.set_defaults(func=cmd_eval_reproduce)
    p_eval.set_defaults(func=lambda a: (p_eval.print_help(), 1)[1])

    # Contributor commands (status, next, decide, ...)
    from hg.commands import register

    register(subparsers)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
