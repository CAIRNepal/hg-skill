"""What a contributor does with a run: see status, answer, correct, explain, check completeness, sign off."""
from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from hg import apply as ap
from hg import checks, safety
from hg import decisions as dl

SIGNOFF = "signoff.json"
SAMPLE_SIZE = 59  # 59 correct facts out of 59 bound the error rate below 5% (95% confidence)
HIDDEN_FIELDS = ("id", "resolution")
SIGNED_FILES = ("02_resolved.json", "03_graph.ttl", dl.DECISIONS)


def _read(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def open_issues(run_dir: Path, mirror=None) -> List[Dict[str, Any]]:
    return [i for i in checks.collect(run_dir, mirror) if i["state"] == "open"]


def status(run_dir: Path, mirror=None) -> Dict[str, Any]:
    run_dir = Path(run_dir)
    manifest = _read(run_dir / "manifest.json", {})
    issues = checks.collect(run_dir, mirror)
    stages = {s.get("stage_name"): s.get("status") for s in manifest.get("stages", {}).values()}
    opened = [i for i in issues if i["state"] == "open"]
    if not (run_dir / "01_extracted.json").is_file():
        step = "Author 01_extracted.json with the heritage-extract skill"
    elif opened and any(i["severity"] == "blocking" for i in opened):
        step = f"hg next {run_dir}"
    elif not (run_dir / "03_graph.ttl").is_file() or stale(run_dir):
        step = f"hg run {run_dir}"
    elif opened:
        step = f"hg next {run_dir}"
    else:
        step = f"hg complete {run_dir}"
    return {"run": run_dir.name, "stages": stages, "open": len(opened),
            "blocking": sum(i["severity"] == "blocking" for i in opened),
            "decided": sum(i["state"] == "decided" for i in issues),
            "deferred": sum(i["state"] == "deferred" for i in issues),
            "signed_off": signoff_valid(run_dir), "stale": stale(run_dir), "next_step": step}


def stale(run_dir: Path) -> bool:
    """True when a decision was made after Stage 2 last ran."""
    log, resolved = Path(run_dir) / dl.DECISIONS, Path(run_dir) / "02_resolved.json"
    return log.is_file() and resolved.is_file() and log.stat().st_mtime_ns > resolved.stat().st_mtime_ns


def decide(run_dir: Path, issue_id: str, option: str, *, note: str = "", channel: str = "agent",
           curator: Optional[str] = None, mirror=None, dry_run: bool = False) -> Dict[str, Any]:
    issues = checks.collect(run_dir, mirror)
    found = next((i for i in issues if i["id"] == issue_id), None)
    if issue_id.startswith("fact:"):
        if option not in ("correct", "wrong"):
            raise ValueError("A sampled fact is 'correct' or 'wrong'")
        entity = issue_id[len("fact:"):].rsplit("|", 1)[0]
        kind, chosen = "fact_check", {}
    else:
        if found is None:
            raise ValueError(f"No issue '{issue_id}' in this run. See `hg next`.")
        chosen = next((o for o in found["options"] if o["key"] == option), None)
        if chosen is None:
            raise ValueError(f"Unknown option '{option}'. Choose one of: "
                             + ", ".join(o["key"] for o in found["options"]))
        kind, entity = found["kind"], found["entity"]
    preview = {"issue": issue_id, "option": option, "kind": kind, "entity": entity,
               "effect": chosen.get("effect", ""), "recommended": (found or {}).get("recommended")}
    if dry_run:
        return {**preview, "dry_run": True}
    payload = dict(chosen.get("payload", {}))
    if preview["recommended"]:
        payload["recommended"] = preview["recommended"]
    return dl.record(run_dir, issue_id, option, kind=kind, entity=entity, payload=payload, note=note,
                     channel=channel, curator=curator)


def edit(run_dir: Path, entity: str, *, field: str = "", value: Any = None, delete: bool = False,
         remove_entity: bool = False, note: str = "", channel: str = "agent", dry_run: bool = False) -> Dict[str, Any]:
    """Change one fact. 01_extracted.json is not rewritten; the change is a decision replayed by Stage 2."""
    data = _read(Path(run_dir) / "01_extracted.json", {})
    found = ap.find(data, entity)
    if not found:
        raise ValueError(f"No entity '{entity}' in this run")
    if not remove_entity:
        if not field or field in HIDDEN_FIELDS:
            raise ValueError("Give a field to change (id cannot be edited)")
        if not delete and value is None:
            raise ValueError("Give a value, or delete the field")
    option = "remove_entity" if remove_entity else ("delete" if delete else "set")
    before = None if remove_entity else found[1].get(field)
    change = {"entity": found[1]["id"], "field": field, "before": before, "after": None if delete else value}
    if dry_run:
        return {**change, "action": option, "dry_run": True}
    dl.record(run_dir, f"edit-{found[1]['id']}-{field or 'entity'}", option, kind="edit", entity=found[1]["id"],
              payload=change | {"value": value}, note=note, channel=channel)
    return {**change, "action": option}


def facts(run_dir: Path) -> List[Dict[str, Any]]:
    """Every (entity, field, value) of the run with who stands behind it."""
    run = checks.Run(run_dir)
    live = dl.active(run_dir)
    corrected = set()
    for d in live:
        p = d.get("payload") or {}
        if d["kind"] in ("edit", "conflict") and p.get("field"):
            corrected.add((ap.expand(d["entity"]), p["field"]))
    sampled = {d["issue"]: d["option"] for d in live if d["kind"] == "fact_check"}
    out = []
    for col, item in ap.iter_entities(run.data):
        eid = (item.get("resolution") or {}).get("original_id") or item["id"]
        for field, value in item.items():
            if field in HIDDEN_FIELDS:
                continue
            key = f"fact:{eid}|{field}"
            if sampled.get(key) == "correct":
                state = "human_confirmed"
            elif sampled.get(key) == "wrong":
                state = "human_rejected"
            elif (ap.expand(eid), field) in corrected:
                state = "human_corrected"
            else:
                state = "ai_suggested"
            out.append({"key": key, "entity": eid, "collection": col, "field": field, "value": value,
                        "status": state, "sourced": bool(run.sources(item))})
    return out


def explain(run_dir: Path, entity: str, field: str = "") -> Dict[str, Any]:
    run = checks.Run(run_dir)
    found = ap.find(run.data, entity)
    if not found:
        raise ValueError(f"No entity '{entity}' in this run")
    item = found[1]
    sources = run.sources(item)
    for s in sources:
        if s.get("quote"):
            chunk = run.chunks.get(s.get("chunk_id"), {}).get("text", "")
            s["quote_found"] = checks.quote_found(s["quote"], chunk)
            s["char_offset"] = chunk.find(s["quote"])
    if field:
        sources = [s for s in sources if s.get("field") in (None, field)]
    ids = {item["id"], (item.get("resolution") or {}).get("original_id")}
    return {"entity": item["id"], "collection": found[0],
            "value": item.get(field) if field else {k: v for k, v in item.items() if k != "resolution"},
            "sources": sources, "match": item.get("resolution"),
            "decisions": [d for d in dl.active(run_dir) if d.get("entity") in ids]}


def sample(run_dir: Path, size: int = SAMPLE_SIZE) -> List[Dict[str, Any]]:
    """Facts to check by hand. Seeded by the run name, so the same sample comes back every time."""
    pool = sorted((f for f in facts(run_dir) if f["field"] != "name"), key=lambda f: f["key"])
    rng = random.Random(hashlib.sha256(Path(run_dir).name.encode()).hexdigest())
    return pool if len(pool) <= size else rng.sample(pool, size)


def _hashes(run_dir: Path) -> Dict[str, str]:
    return {n: hashlib.sha256((Path(run_dir) / n).read_bytes()).hexdigest()
            for n in SIGNED_FILES if (Path(run_dir) / n).is_file()}


def checklist(run_dir: Path, mirror=None) -> List[Dict[str, Any]]:
    run_dir = Path(run_dir)
    run = checks.Run(run_dir)
    report = _read(run_dir / "04_shacl_report.json", {})
    issues = checks.collect(run_dir, mirror)
    every = facts(run_dir)
    cited = {(r if isinstance(r, str) else r.get("chunk_id")) for refs in run.refs.values() for r in refs}
    skipped = _read(run_dir / "skipped_chunks.json", {})
    unprocessed = [c for c in run.chunks if c not in cited and c not in skipped]
    # Records the tool writes itself (calendars, conflicting claims) have no source passage of their own.
    unsourced = sorted({f["entity"] for f in every if not f["sourced"]
                        and f["collection"] not in ("calendar_systems", "data_sources", "assertions")})
    checked = [f for f in sample(run_dir) if f["status"] == "ai_suggested"]

    def item(key, ok, detail, blocking=False):
        return {"check": key, "ok": bool(ok), "detail": detail, "blocking": blocking}

    return [
        item("shacl", report.get("conforms"), "SHACL passes and is not vacuous", blocking=True),
        item("current", not stale(run_dir), "Artifacts include every decision", blocking=True),
        item("chunks", not unprocessed, f"{len(unprocessed)} chunk(s) not used or skipped with a reason"),
        item("sources", not unsourced, f"{len(unsourced)} entit(ies) without a source"),
        item("issues", not any(i["state"] == "open" and i["severity"] == "blocking" for i in issues),
             "No blocking issue is open"),
        item("duplicates", (run_dir / "05_diff_report.json").is_file(), "Duplicate check ran against a snapshot"),
        item("sample", not checked, f"{len(checked)} sampled fact(s) still unchecked"),
    ]


def complete(run_dir: Path, signer: str = "", mirror=None) -> Dict[str, Any]:
    """The contributor decides. Unmet items are recorded for the reviewer; only blocking ones refuse."""
    items = checklist(run_dir, mirror)
    blocked = [i for i in items if i["blocking"] and not i["ok"]]
    result = {"checklist": items, "signed": False, "blocked_by": [i["check"] for i in blocked]}
    if signer and not blocked:
        from run_workspace import atomic_write_json

        atomic_write_json(Path(run_dir) / SIGNOFF, {
            "signed_by": signer, "at": dl.now(), "files": _hashes(run_dir),
            "unmet": [i for i in items if not i["ok"]]})
        dl.log_event(run_dir, f"Signed off by {signer}")
        result["signed"] = True
    return result


def signoff_valid(run_dir: Path) -> bool:
    record = _read(Path(run_dir) / SIGNOFF, None)
    return bool(record) and record.get("files") == _hashes(run_dir)


def review_summary(run_dir: Path, safety_plan: Dict[str, Any]) -> Dict[str, Any]:
    """What the platform reviewer should see first."""
    run_dir = Path(run_dir)
    issues = checks.collect(run_dir)
    live = dl.active(run_dir)
    states: Dict[str, int] = {}
    for f in facts(run_dir):
        states[f["status"]] = states.get(f["status"], 0) + 1
    run = checks.Run(run_dir)
    new = [i["id"] for _, i in ap.iter_entities(run.data) if (i.get("resolution") or {}).get("status") != "linked"]
    return {
        "decisions": [{k: d.get(k) for k in ("id", "issue", "kind", "entity", "option", "note", "channel",
                                             "curator", "at")} for d in live],
        "overridden_warnings": [d["issue"] for d in live if (d.get("payload") or {}).get("recommended")
                                not in (None, d["option"])],
        "open_issues": [{**{k: i[k] for k in ("id", "kind", "severity", "entity", "question")},
                         # quotes are source text and stay on the contributor's computer
                         **({"question": "A quote was not found in its source."} if i["kind"] == "quote" else {})}
                        for i in issues if i["state"] != "decided" and i["kind"] != "location"],
        "fact_status": states,
        "temporary_ids": new,
        "excluded": safety_plan["excluded"],
        "locations_withheld": safety_plan["withheld_locations"],
        "locations_shown": safety_plan["shown_locations"],
        "signoff": _read(run_dir / SIGNOFF, None) if signoff_valid(run_dir) else None,
    }


def impact(run_dir: Path, mirror=None, queries: Optional[Path] = None) -> Dict[str, Any]:
    """What a contribution adds. Numbers are proposals until a reviewer accepts it."""
    import rdflib

    run_dir = Path(run_dir)
    graph = rdflib.Graph()
    if (run_dir / "03_graph.ttl").is_file():
        graph.parse(run_dir / "03_graph.ttl", format="turtle")
    labels = (rdflib.RDFS.label, rdflib.RDF.type, rdflib.URIRef("http://purl.org/dc/terms/identifier"))
    added = sum(1 for _, p, _ in graph if p not in labels)
    run = checks.Run(run_dir)
    linked = sum((i.get("resolution") or {}).get("status") == "linked" for _, i in ap.iter_entities(run.data))
    resolved = sum(d["kind"] == "conflict" for d in dl.active(run_dir))
    answered = None
    queries = queries or Path(__file__).resolve().parents[2] / "tests" / "competency"
    if mirror is not None and queries.is_dir():
        base = rdflib.Graph()
        for s in mirror.store.quads_for_pattern(None, None, None):
            base.parse(data=f"{s.subject} {s.predicate} {s.object} .", format="nt")
        both = base + graph
        answered = sum(len(list(both.query(q.read_text(encoding="utf-8")))) > len(
            list(base.query(q.read_text(encoding="utf-8")))) for q in sorted(queries.glob("*.rq")))
    text = f"Proposed: {added} facts, {linked} linked entities, {resolved} conflicts resolved"
    if answered is not None:
        text += f"; {answered} more competency question(s) get answers"
    return {"facts": added, "linked": linked, "conflicts_resolved": resolved,
            "questions_improved": answered, "summary": text + "."}


def citation(run_dir: Path, signer: str) -> str:
    title = f"HeritageGraph contribution {Path(run_dir).name}"
    name = re.sub(r'["\n]', "", signer or "Anonymous contributor")
    return (f'cff-version: 1.2.0\nmessage: "Cite this dataset if you use it."\ntype: dataset\n'
            f'title: "{title}"\nauthors:\n  - name: "{name}"\ndate-released: "{dl.now()[:10]}"\n')
