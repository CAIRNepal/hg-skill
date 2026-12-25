"""Turn every check into one kind of record: an issue with evidence and concrete options.

Issues are recomputed from the run's artifacts, so they are never stale. An issue id is a hash of its
kind, entity and the values in question: the same problem keeps its id across reruns.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional
import sys

from hg import apply as ap
from hg import decisions as dl
from hg import safety
from hg.matching import match_key, names_in

_SKILLS = Path(__file__).resolve().parents[2] / "skills"
for _dir in (_SKILLS / "common", _SKILLS / "01_heritage-extract" / "scripts"):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))

ISSUES_FILE = "issues.json"
SINGLE_VALUED = ("existence_status", "has_architectural_style", "has_current_location", "guthi_type",
                 "place_coordinates")
UNSURE = {"key": "unsure", "label": "Not sure", "effect": "Leave open for an expert; identity questions keep it out of the bundle"}


def _read(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def opt(key: str, label: str, effect: str, **payload: Any) -> Dict[str, Any]:
    return {"key": key, "label": label, "effect": effect, **({"payload": payload} if payload else {})}


def issue(kind: str, entity: str, question: str, options: List[Dict[str, Any]], *, values: Any = None,
          severity: str = "warning", evidence: Optional[List[Dict[str, Any]]] = None,
          recommended: Optional[str] = None, reason: str = "") -> Dict[str, Any]:
    digest = hashlib.sha256(json.dumps([kind, ap.expand(entity), values], sort_keys=True,
                                       ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:8]
    return {"id": f"{kind}-{digest}", "kind": kind, "severity": severity, "entity": entity, "question": question,
            "evidence": evidence or [], "options": options + [UNSURE], "recommended": recommended, "reason": reason}


class Run:
    """Read-only view of one run directory."""

    def __init__(self, run_dir: Path):
        import evidence as ev

        self.dir = Path(run_dir)
        self.extracted = _read(self.dir / "01_extracted.json", {})
        self.resolved = _read(self.dir / "02_resolved.json", {})
        self.data = self.resolved or self.extracted
        self.chunks = ev.load_chunks(self.dir)
        self.links = ev.load_links(self.dir)
        self.refs = _read(self.dir / "01_evidence.json", {}).get("links", {})

    def sources(self, item: Dict[str, Any]) -> List[Dict[str, Any]]:
        res = item.get("resolution") or {}
        for key in (item.get("id"), res.get("original_id")):
            if key in self.refs:
                out = []
                for ref in self.refs[key]:
                    ref = ref if isinstance(ref, dict) else {"chunk_id": ref}
                    chunk = self.chunks.get(ref.get("chunk_id"), {})
                    out.append({"from": "source", **ref, "span": chunk.get("evidence_span"),
                                "text": str(chunk.get("text", ""))[:300]})
                return out
        return []


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().casefold()


def quote_found(quote: str, chunk_text: str) -> bool:
    return _squash(quote) in _squash(chunk_text)


def _identity_issues(run: Run, mirror) -> List[Dict[str, Any]]:
    out = []
    for q in _read(run.dir / "02_review_queue.json", []):
        cands = [c for c in q.get("candidates", []) if c.get("source") == "kg_mirror"][:3]
        if not cands:
            continue
        out.append(_duplicate_issue(run, q["id"], q["label"], cands))
    for _, item in ap.iter_entities(run.resolved):
        res = item.get("resolution") or {}
        if res.get("source") == "kg_mirror" and res.get("confidence_basis") == "rule-prior":
            eid = res.get("original_id") or item["id"]
            out.append(issue(
                "confirm_link", eid,
                f"'{names_in(item)}' was linked to {res['uri']} by its name alone. Is it the same one?",
                [opt("same", "Same", "Keep the link", uri=res["uri"]),
                 opt("different", "Different", "Create a new entity and stop asking about this pair", uri=res["uri"])],
                values=res["uri"], recommended="same", reason="Only the name agrees",
                evidence=run.sources(item) + [{"from": "kg", "iri": res["uri"]}]))
    for dup in _read(run.dir / "05_diff_report.json", {}).get("suspected_duplicates", []):
        found = ap.find(run.data, dup["uri"])
        eid = found[1]["id"] if found else dup["uri"]
        out.append(_duplicate_issue(run, eid, dup.get("label") or eid, dup.get("candidates", [])))
    return out


def _duplicate_issue(run: Run, eid: str, label: str, cands: List[Dict[str, Any]]) -> Dict[str, Any]:
    found = ap.find(run.data, eid)
    options = [opt("same" if n == 0 else f"same:{n + 1}", f"Same as '{c.get('label')}'",
                   f"Reuse {c['uri']} and add the new facts to it", uri=c["uri"]) for n, c in enumerate(cands)]
    options.append(opt("different", "Different", "Create a new entity and stop asking about this pair"))
    return issue(
        "possible_duplicate", eid, f"Is '{label}' already recorded in HeritageGraph?", options,
        values=sorted(c["uri"] for c in cands), severity="blocking",
        evidence=(run.sources(found[1]) if found else []) + [
            {"from": "kg", "iri": c["uri"], "label": c.get("label")} for c in cands])


def _run_duplicates(run: Run) -> List[Dict[str, Any]]:
    out, seen = [], {}
    for col, item in ap.iter_entities(run.extracted):
        if col not in ("structures", "places", "persons", "guthis", "festivals", "deities",
                       "iconographic_objects", "human_made_objects"):
            continue
        key = (col, match_key(names_in(item)))
        other = seen.setdefault(key, item)
        if other is item:
            continue
        out.append(issue(
            "run_duplicate", other["id"],
            f"Are '{names_in(other)}' and '{names_in(item)}' the same one?",
            [opt("same", "Same", "Merge them into one entity", other=item["id"]),
             opt("different", "Different", "Keep two entities", other=item["id"])],
            values=item["id"], severity="blocking", evidence=run.sources(other) + run.sources(item)))
        # Facts on which the two records disagree become their own question.
        for field in SINGLE_VALUED:
            a, b = other.get(field), item.get(field)
            if a and b and a != b:
                out.append(_conflict(other["id"], field, names_in(other), (a, f"record {other['id']}"),
                                     (b, f"record {item['id']}"), run.sources(other) + run.sources(item)))
    return out


def _conflict(eid, field, label, first, second, evidence) -> Dict[str, Any]:
    values = [{"value": first[0], "source": first[1]}, {"value": second[0], "source": second[1]}]
    payload = {"field": field, "values": values}
    return issue(
        "conflict", eid, f"Sources disagree on the {field.replace('_', ' ')} of '{label}'. Which applies?",
        [opt("first", f"{first[0]} ({first[1]})", "Keep this value", **payload),
         opt("second", f"{second[0]} ({second[1]})", "Keep this value", **payload),
         opt("keep_both", "Keep both", "Record both claims with their sources", **payload)],
        values=[field, first[0], second[0]], severity="blocking", evidence=evidence, recommended=None)


def _point(wkt: str):
    m = re.search(r"POINT\s*\(\s*(-?[\d.]+)\s+(-?[\d.]+)", str(wkt))
    return (float(m.group(1)), float(m.group(2))) if m else None


def metres(a, b) -> float:
    dx = (a[0] - b[0]) * 111320 * math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot(dx, (a[1] - b[1]) * 110540)


def _mirror_conflicts(run: Run, mirror) -> List[Dict[str, Any]]:
    if mirror is None:
        return []
    out = []
    for col, item in ap.iter_entities(run.resolved):
        res = item.get("resolution") or {}
        if res.get("status") != "linked" or not str(res.get("uri", "")).startswith(ap.PROJECT_PREFIXES):
            continue
        facts = mirror.facts(res["uri"])
        mine = item.get("existence_status")
        theirs = facts.get("existenceStatus")
        if mine and theirs and mine not in theirs:
            out.append(_conflict(item["id"], "existence_status", names_in(item), (mine, "your source"),
                                 (theirs[0], "HeritageGraph"), run.sources(item)))
        a, b = _point(item.get("place_coordinates")), None
        for w in facts.get("P168_place_is_defined_by", []) + facts.get("asWKT", []):
            b = b or _point(w)
        if a and b and metres(a, b) > 100:
            out.append(_conflict(item["id"], "place_coordinates", names_in(item),
                                 (item["place_coordinates"], "your source"),
                                 (f"POINT({b[0]} {b[1]})", "HeritageGraph"), run.sources(item)))
    return out


def _date_conflicts(run: Run) -> List[Dict[str, Any]]:
    spans = {t["id"]: t for t in run.data.get("time_spans", []) if isinstance(t, dict) and t.get("id")}
    by_object: Dict[str, List[Dict[str, Any]]] = {}
    for ev_ in run.data.get("production_events", []):
        span = ev_.get("has_timespan")
        span = spans.get(span) if isinstance(span, str) else span
        obj = ev_.get("produced_object")
        if span and obj and span.get("date_earliest") and span.get("date_latest"):
            by_object.setdefault(str(obj), []).append(span)
    out = []
    for obj, found in by_object.items():
        for other in found[1:]:
            first = found[0]
            if first["date_latest"] < other["date_earliest"] or other["date_latest"] < first["date_earliest"]:
                values = [{"value": f"{s['date_earliest'][:4]}-{s['date_latest'][:4]}",
                           "source": s.get("recorded_date") or s["id"]} for s in (first, other)]
                out.append(issue(
                    "conflict", obj, "Two construction dates do not overlap. Record both?",
                    [opt("keep_both", "Keep both", "Record both claims with their sources", values=values)],
                    values=[v["value"] for v in values], severity="blocking"))
    return out


def _date_issues(run: Run) -> List[Dict[str, Any]]:
    import calendar_convert as cc

    out = []
    for span in run.data.get("time_spans", []):
        written = str(span.get("recorded_date") or "").translate(cc.DEVANAGARI_DIGITS).strip()
        if span.get("date_earliest") or not re.fullmatch(r"(?:c\.\s*|circa\s*)?\d{1,4}", written):
            continue
        options = []
        for era, label in (("VS", "Bikram Sambat"), ("NS", "Nepal Sambat"), ("CE", "Common Era")):
            b = cc.convert(f"{era} {written.split()[-1]}")
            if int(b["date_earliest"][:4]) > date.today().year:
                continue  # e.g. 1621 read as Nepal Sambat would lie in the future
            fields = {k: b[k] for k in ("date_earliest", "date_latest", "date_precision")}
            fields["calendar_system"] = f"heritageGraph:calendar-{era.lower()}"
            options.append(opt(era, label, f"{b['date_earliest'][:4]} to {b['date_latest'][:4]} CE", fields=fields))
        out.append(issue("date_era", span["id"], f"'{span['recorded_date']}' has no era. Which calendar is it?",
                         options, values=written, severity="blocking"))
    return out


def _evidence_issues(run: Run) -> List[Dict[str, Any]]:
    out = []
    for eid, refs in run.refs.items():
        for ref in refs:
            if not isinstance(ref, dict) or not ref.get("quote"):
                continue
            chunk = run.chunks.get(ref.get("chunk_id"))
            if chunk and not quote_found(ref["quote"], chunk.get("text", "")):
                field = ref.get("field")
                options = [opt("keep", "Keep", "Keep the fact; the reviewer is told the quote was not found")]
                if field:
                    options.insert(0, opt("remove", "Remove the fact", f"Delete '{field}'", field=field))
                out.append(issue(
                    "quote", eid, f"This quote is not in {ref['chunk_id']}: \"{ref['quote']}\". Correct or drop the fact?",
                    options, values=ref, severity="blocking"))
    return out


def _safety_issues(run: Run) -> List[Dict[str, Any]]:
    import evidence as ev

    out = []
    for f in safety.location_findings(run.data):
        out.append(issue(
            "location", f["id"], f"'{f['name']}' is a movable object. Publish where it is?",
            [opt("withhold", "Withhold", "Publish no exact location (default)"),
             opt("show", "Show", "Publish the location; the reviewer is told")],
            values=f["clues"], recommended="withhold", reason="Theft risk",
            evidence=[{"from": "record", "text": c} for c in f["clues"]]))
    for eid, cids in safety.oral_history_entities(run.dir, run.data).items():
        if not safety.consent_covers(run.dir, eid, cids):
            out.append(issue(
                "consent", eid, f"{eid} comes from an oral history with no consent record. Publish it?",
                [opt("exclude", "Leave out", "Not included in the bundle (default)"),
                 opt("include", "Include", "I confirm consent; the reviewer is told")],
                values=cids, severity="blocking", recommended="exclude"))
    if run.data:
        for r in ev.resolve(run.dir, run.data)["rights"]:
            if r["sensitivity"] != "public":
                out.append(issue(
                    "rights", r["id"], f"{r['id']} comes from {r['sensitivity']} material. Include it?",
                    [opt("include", "Include", "Bundle it, marked restricted"),
                     opt("exclude", "Leave out", "Not included in the bundle")],
                    values=r["sensitivity"], severity="blocking"))
    return out


# Rule failures in words a heritage expert can act on: (text found in the SHACL message, explanation).
PLAIN_RULES = (
    (("calendarSystem", "recordedDate"), "has a date as written but no calendar. Say which calendar it uses."),
    (("existenceStatus", "P55_has_current_location"),
     "is recorded as still standing, so it needs a location. Add where it is."),
)


def _plain_rule(run: Run, violation: Dict[str, Any]) -> str:
    message = violation.get("message") or violation.get("constraint", "SHACL violation")
    found = ap.find(run.data, violation.get("focusNode", ""))
    name = f"'{names_in(found[1])}'" if found else violation.get("focusNode", "")
    for words, explanation in PLAIN_RULES:
        if all(w in message for w in words):
            return f"{name} {explanation}"
    return f"{name} does not meet a data rule: {message}"


def _shacl_issues(run: Run) -> List[Dict[str, Any]]:
    report = _read(run.dir / "04_shacl_report.json", {})
    out = [issue("shacl", v["focusNode"], _plain_rule(run, v), [],
                 values=[v.get("path"), v.get("constraint"), v.get("message")], severity="blocking",
                 reason="Correct the record; your AI assistant can do it with `hg edit`",
                 evidence=[{"from": "record", "text": v.get("message")}])
           for v in report.get("violations", [])]
    if report.get("vacuous"):
        out.append(issue("shacl", "graph", "SHACL validated nothing (vacuous graph).", [], severity="blocking"))
    return out


def collect(run_dir: Path, mirror=None) -> List[Dict[str, Any]]:
    """All issues of a run, each with state open, decided or deferred. Writes issues.json."""
    run = Run(run_dir)
    found: List[Dict[str, Any]] = []
    for check in (lambda: _identity_issues(run, mirror), lambda: _run_duplicates(run),
                  lambda: _mirror_conflicts(run, mirror), lambda: _date_conflicts(run), lambda: _date_issues(run),
                  lambda: _evidence_issues(run), lambda: _safety_issues(run), lambda: _shacl_issues(run)):
        found.extend(check())

    live = {d["issue"]: d for d in dl.active(run.dir)}
    by_id: Dict[str, Dict[str, Any]] = {}
    for i in found:
        d = live.get(i["id"])
        i["state"] = "open" if not d else ("deferred" if d["option"] == "unsure" else "decided")
        if d:
            i["decision"] = d["id"]
        by_id[i["id"]] = i
    result = sorted(by_id.values(), key=lambda i: (i["state"] != "open", i["severity"] != "blocking", i["kind"]))
    if run.dir.is_dir():
        from run_workspace import atomic_write_json

        atomic_write_json(run.dir / ISSUES_FILE, result)
    return result
