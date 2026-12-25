"""Replay the decision log onto a Container. Used by Stage 2, so a rerun asks nothing twice."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

HG_BASE = "https://w3id.org/heritagegraph/"
# IRIs under these prefixes are entities HeritageGraph itself holds; they are reused as subjects.
PROJECT_PREFIXES = (HG_BASE, "https://api.heritagegraph.cair-nepal.org/")


def expand(ident: str) -> str:
    for prefix in ("heritageGraph:", "hg:"):
        if str(ident).startswith(prefix):
            return HG_BASE + str(ident)[len(prefix):]
    return str(ident)


def iter_entities(data: Dict[str, Any]):
    for col, items in data.items():
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and item.get("id"):
                    yield col, item


def find(data: Dict[str, Any], ident: str) -> Optional[tuple]:
    want = expand(ident)
    for col, item in iter_entities(data):
        res = item.get("resolution") or {}
        if expand(item["id"]) == want or (res.get("original_id") and expand(res["original_id"]) == want):
            return col, item
    return None


def rewrite_refs(data: Dict[str, Any], renames: Dict[str, str]) -> None:
    """Replace every string equal to a renamed id, in any form. Exact equality only; prose is untouched."""
    lookup = {}
    for old, new in renames.items():
        lookup[old] = lookup[expand(old)] = new

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ("resolution", "evidence", "id"):
                    continue
                if isinstance(v, str):
                    node[k] = lookup.get(v, v)
                else:
                    walk(v)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                if isinstance(v, str):
                    node[i] = lookup.get(v, v)
                elif isinstance(v, dict) and set(v) == {"id"}:
                    v["id"] = lookup.get(v["id"], v["id"])
                else:
                    walk(v)

    for items in data.values():
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    walk(item)


def apply_edits(data: Dict[str, Any], decisions: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Corrections that happen before resolution: field edits, removals, merges, dates, conflict answers."""
    for d in decisions:
        p, option, kind = d.get("payload") or {}, d.get("option"), d.get("kind")
        found = find(data, d.get("entity") or "")
        if kind == "date_era" and p.get("fields"):
            for span in data.get("time_spans", []):
                if span.get("id") == d.get("entity"):
                    span.update(p["fields"])
                    calendar = p["fields"].get("calendar_system")
                    known = data.setdefault("calendar_systems", [])
                    if calendar and not any(c.get("id") == calendar for c in known):
                        names = {"vs": "Vikram Sambat", "ns": "Nepal Sambat", "ce": "Common Era"}
                        known.append({"id": calendar, "name": names[calendar.rsplit("-", 1)[-1]]})
        elif not found:
            continue
        elif kind == "quote" and option == "remove":
            found[1].pop(p.get("field"), None)
        elif kind == "edit":
            col, item = found
            if option == "remove_entity":
                data[col].remove(item)
            elif option == "delete":
                item.pop(p["field"], None)
            elif option == "set":
                item[p["field"]] = p["value"]
        elif kind == "run_duplicate" and option == "same":
            other = find(data, p.get("other", ""))
            if other and other[1] is not found[1]:
                keep, drop = found[1], other[1]
                for k, v in drop.items():
                    keep.setdefault(k, v)
                data[other[0]].remove(drop)
                rewrite_refs(data, {drop["id"]: keep["id"]})
        elif kind == "conflict":
            _apply_conflict(data, found[1], d)
    return data


def _apply_conflict(data: Dict[str, Any], item: Dict[str, Any], d: Dict[str, Any]) -> None:
    p, option = d.get("payload") or {}, d.get("option")
    field, values = p.get("field"), p.get("values") or []
    if option in ("first", "second") and field and len(values) == 2:
        item[field] = values[0 if option == "first" else 1]["value"]
    elif option == "keep_both":
        if field:
            item.pop(field, None)
        sources = data.setdefault("data_sources", [])
        assertions = data.setdefault("assertions", [])
        for n, v in enumerate(values, 1):
            sid = f"heritageGraph:source-{d['issue']}-{n}"
            aid = f"heritageGraph:assertion-{d['issue']}-{n}"
            if any(a.get("id") == aid for a in assertions):
                continue
            sources.append({"id": sid, "name": str(v.get("source") or f"Source {n}")})
            assertions.append({
                "id": aid, "asserts_about": [item["id"]], "was_derived_from": [sid],
                "assertion_content": f"{field or 'construction date'}: {v.get('value')}", "reconciliation_status": "conflicting",
            })


def apply_identity(data: Dict[str, Any], review_queue: List[Dict[str, Any]],
                   decisions: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Apply "same entity" / "different entity" answers after resolution. Returns the queue still open."""
    closed = set()
    for d in decisions:
        if d.get("kind") not in ("possible_duplicate", "confirm_link"):
            continue
        found = find(data, d.get("entity") or "")
        if not found:
            continue
        item, option = found[1], str(d.get("option")).split(":")[0]
        res = item.setdefault("resolution", {})
        if option == "same":
            res.update(uri=(d.get("payload") or {}).get("uri"), source="human-curator (kg_mirror)",
                       status="linked", match_type="exact")
        elif option == "different":
            res.update(uri=expand(res.get("original_id") or item["id"]), source="human-curator (new)",
                       status="local", match_type=None)
        else:
            continue
        res.update(confidence=1.0, confidence_basis="human",
                   rationale=f"Decision {d['id']} by {d.get('curator')}")
        closed.add(expand(d.get("entity")))
    return [q for q in review_queue if expand(q.get("id") or "") not in closed]
