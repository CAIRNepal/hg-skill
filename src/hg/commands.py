"""The contributor commands of `hg`. Every command takes --json. Exit codes: 0 done, 1 needs action, 2 wrong use."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
for extra in (REPO / "skills" / "common", REPO / "skills" / "01_heritage-extract" / "scripts"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))


def load_mirror_for(args):
    """The mirror named on the command line, else the synced one, else None."""
    from hg.cache import resolve_mirror_snapshot
    from hg.mirror import OxigraphMirror

    path = getattr(args, "mirror", None)
    if not path:
        try:
            path = resolve_mirror_snapshot(getattr(args, "cache_dir", None))
        except (FileNotFoundError, ValueError):
            return None
    return OxigraphMirror(path)


def _run_dir(args) -> Path:
    path = Path(args.run)
    if not (path / "manifest.json").is_file() and not (path / "01_extracted.json").is_file():
        raise ValueError(f"'{path}' is not a run directory. Try `hg runs`.")
    return path


def cmd_status(a):
    from hg import review

    return review.status(_run_dir(a), load_mirror_for(a))


def cmd_next(a):
    from hg import review

    opened = review.open_issues(_run_dir(a), load_mirror_for(a))
    if not opened:
        return {"done": True, "next_step": f"hg complete {a.run}"}
    same_kind = [i["id"] for i in opened[1:] if i["kind"] == opened[0]["kind"]]
    return {**opened[0], "remaining": len(opened) - 1, "similar": same_kind}


def cmd_conflicts(a):
    from hg import checks

    return {"conflicts": [i for i in checks.collect(_run_dir(a), load_mirror_for(a)) if i["kind"] == "conflict"]}


def cmd_decide(a):
    from hg import review

    out = review.decide(_run_dir(a), a.issue, a.option, note=a.note, channel=a.channel, dry_run=a.dry_run,
                        mirror=load_mirror_for(a))
    return out if a.dry_run else {**out, "next_step": f"hg next {a.run} (then `hg run {a.run}` to apply)"}


def cmd_undo(a):
    from hg import decisions

    reverted = decisions.revert(_run_dir(a), a.decision)
    if not reverted:
        raise ValueError("Nothing to undo")
    return {"reverted": reverted, "next_step": f"hg run {a.run}"}


def cmd_edit(a):
    from hg import review

    value = a.value
    if value is not None:
        try:
            value = json.loads(value)
        except ValueError:
            pass
    return review.edit(_run_dir(a), a.entity, field=a.field or "", value=value, delete=a.delete,
                       remove_entity=a.remove_entity, note=a.note, dry_run=a.dry_run)


def cmd_check(a):
    from hg import checks

    run = _run_dir(a)
    errors = ""
    if (run / "01_extracted.json").is_file():
        script = REPO / "skills" / "01_heritage-extract" / "scripts" / "validate_extraction.py"
        done = subprocess.run([sys.executable, str(script), "--run-dir", str(run)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        if done.returncode != 0:
            errors = (done.stdout + done.stderr).strip()
    issues = checks.collect(run, load_mirror_for(a))
    blocking = [i for i in issues if i["state"] == "open" and i["severity"] == "blocking"]
    return {"ok": not errors and not blocking, "schema_errors": errors, "issues": issues}


def cmd_explain(a):
    from hg import review

    return review.explain(_run_dir(a), a.entity, a.field or "")


def cmd_find(a):
    mirror = load_mirror_for(a)
    if mirror is None:
        raise ValueError("No mirror. Run `hg sync` or pass --mirror.")
    hits = mirror.find_candidate_entities(a.name, entity_type=a.kind, limit=a.limit)
    for h in hits:
        h["why"] = ("same name" if h["match_type"] == "exact" else
                    "same name in another spelling or script" if h.get("key_match") else "similar name")
    return {"query": a.name, "matches": hits,
            "note": "" if hits else "Not found by name. That does not show it is absent from the graph."}


def cmd_schema(a):
    from hg import schema_help

    return schema_help.describe(a.name)


def cmd_date(a):
    import calendar_convert as cc

    found = cc.convert(a.date)
    if found is None:
        raise ValueError("Date not understood. Give an era, e.g. 'NS 822', 'VS 2045', '1702 CE'.")
    first, last = (int(found[k][:5 if found[k].startswith("-") else 4]) for k in ("date_earliest", "date_latest"))
    return {**found, "as_written": a.date, "other_eras": [cc.from_ce(y) for y in sorted({first, last}) if y > 0]}


def cmd_gaps(a):
    from hg import explore

    return explore.gaps(load_mirror_for(a), Path(a.run) if a.run else None, a.limit)


def cmd_links(a):
    from hg import explore

    run = _run_dir(a)
    others = [p for p in run.resolve().parent.iterdir() if (p / "01_extracted.json").is_file()]
    return explore.connections(run, others, load_mirror_for(a))


def cmd_runs(a):
    from hg import explore

    return {"runs": explore.runs(Path(a.root))}


def cmd_merge(a):
    from hg import explore

    return explore.merge([Path(r) for r in a.runs], Path(a.out), allow_unsigned=a.allow_unsigned, dry_run=a.dry_run)


def cmd_recheck(a):
    script = REPO / "skills" / "04_heritage-shacl-validate" / "scripts" / "validate.py"
    results = {}
    for run in sorted(Path(a.root).glob("*")):
        if (run / "03_graph.ttl").is_file():
            done = subprocess.run([sys.executable, str(script), "--run-dir", str(run)], capture_output=True)
            results[run.name] = {0: "conforms", 1: "violations"}.get(done.returncode, "could not run")
    return {"ok": all(v == "conforms" for v in results.values()), "runs": results}


def cmd_complete(a):
    from hg import review

    return review.complete(_run_dir(a), a.sign or "", load_mirror_for(a))


def cmd_impact(a):
    from hg import review

    return review.impact(_run_dir(a), load_mirror_for(a))


def cmd_ingest(a):
    source = Path(a.source)
    if not source.exists():
        raise ValueError(f"No such file or folder: {source}")
    from hg import ingest

    if source.is_dir() or source.suffix.lower() in ingest.IMAGE_SUFFIXES:
        run = ingest.ingest(source)
    else:
        script = REPO / "skills" / "01_heritage-extract" / "scripts" / "ingest_raw.py"
        code = subprocess.run([sys.executable, str(script), str(source)]).returncode
        return {"ok": code == 0}
    return {"run": str(run), "next_step": "Author 01_extracted.json with the heritage-extract skill"}


def cmd_ui(a):
    from hg import ui

    ui.serve(_run_dir(a), a.port, load_mirror_for(a))


def cmd_mcp(a):
    from hg import mcp_server

    mcp_server.serve()


def _dispatch(func):
    def run(args) -> int:
        try:
            out = func(args)
        except (ValueError, RuntimeError, OSError) as exc:
            print(json.dumps({"error": str(exc)}) if args.json else f"Error: {exc}", file=sys.stderr)
            return 2
        if out is None:
            return 0
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(out, ensure_ascii=False, default=str) if args.json else render(out))
        return 1 if isinstance(out, dict) and (out.get("ok") is False or out.get("blocked_by")) else 0

    return run


def render(value, indent: int = 0) -> str:
    """Indented plain text for people; machines use --json."""
    pad = "  " * indent
    if isinstance(value, dict):
        lines = []
        for k, v in value.items():
            if v in (None, "", [], {}):
                continue
            if isinstance(v, (dict, list)):
                lines.append(f"{pad}{k}:\n{render(v, indent + 1)}")
            else:
                lines.append(f"{pad}{k}: {v}")
        return "\n".join(lines)
    if isinstance(value, list):
        return "\n".join(f"{pad}- {render(v, indent + 1).lstrip()}" if isinstance(v, (dict, list)) else f"{pad}- {v}"
                         for v in value)
    return f"{pad}{value}"


def register(sub) -> None:
    def add(name, func, help_, *arguments, mirror=False):
        p = sub.add_parser(name, help=help_)
        for flags, options in arguments:
            p.add_argument(*flags, **options)
        if mirror:
            p.add_argument("--mirror", default=None, help="KG snapshot (default: the synced one)")
            p.add_argument("--cache-dir", default=None)
        p.add_argument("--json", action="store_true", help="Machine-readable output")
        p.set_defaults(func=_dispatch(func))

    def arg(*flags, **options):
        return flags, options

    run = arg("run", help="Run directory")
    dry = arg("--dry-run", action="store_true", help="Show what would change")
    add("status", cmd_status, "Where a run stands and what to do next", run, mirror=True)
    add("next", cmd_next, "The next question to ask", run, mirror=True)
    add("decide", cmd_decide, "Record an answer", run, arg("issue"), arg("option"), arg("--note", default=""),
        arg("--channel", choices=["agent", "ui", "terminal"], default="agent"), dry, mirror=True)
    add("undo", cmd_undo, "Revert a decision", run, arg("decision", nargs="?"))
    add("edit", cmd_edit, "Change one fact, logged", run, arg("entity"), arg("field", nargs="?"),
        arg("value", nargs="?"), arg("--delete", action="store_true"), arg("--remove-entity", action="store_true"),
        arg("--note", default=""), dry)
    add("check", cmd_check, "Schema, SHACL, evidence, date and identity checks", run, mirror=True)
    add("conflicts", cmd_conflicts, "Where sources disagree", run, mirror=True)
    add("explain", cmd_explain, "Source and decisions behind a fact", run, arg("entity"), arg("field", nargs="?"))
    add("find", cmd_find, "Find an entity across spellings and scripts", arg("name"), arg("--kind", default=None),
        arg("--limit", type=int, default=5), mirror=True)
    add("schema", cmd_schema, "Allowed fields of a class or collection", arg("name"))
    add("date", cmd_date, "Convert between NS, VS, Shaka and CE", arg("date"))
    add("gaps", cmd_gaps, "What the graph is missing", arg("--for", dest="run", default=None),
        arg("--limit", type=int, default=50), mirror=True)
    add("links", cmd_links, "Connections to other runs and the graph", run, mirror=True)
    add("runs", cmd_runs, "All runs with status", arg("root", nargs="?", default=str(REPO / "runs")))
    add("merge", cmd_merge, "Combine signed-off runs into one graph", arg("runs", nargs="+"),
        arg("--out", required=True), arg("--allow-unsigned", action="store_true"), dry)
    add("recheck", cmd_recheck, "Re-validate earlier runs", arg("root", nargs="?", default=str(REPO / "runs")))
    add("complete", cmd_complete, "Completion checklist; --sign records your sign-off", run,
        arg("--sign", default=None, metavar="NAME"), mirror=True)
    add("impact", cmd_impact, "What a contribution adds", run, mirror=True)
    add("ingest", cmd_ingest, "Start a run from a file, scan or field packet folder", arg("source"))
    add("ui", cmd_ui, "Local review page", run, arg("--port", type=int, default=8765), mirror=True)
    add("mcp", cmd_mcp, "Local MCP server (stdio)")
