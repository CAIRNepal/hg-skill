"""Safeguards applied before anything leaves the contributor's computer.

The contributor decides; these are the defaults until they do:
- exact locations of movable sacred objects are withheld (theft risk), including links to their temple;
- oral histories without a consent record are left out;
- entities the contributor excluded, or whose identity is still "not sure", are left out.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from hg import apply as ap
from hg import decisions as dl

VULNERABLE_COLLECTIONS = ("iconographic_objects", "human_made_objects")
SITE_COLLECTIONS = ("structures", "places", "physical_heritage_things")
COORDINATE_RE = re.compile(r"POINT\s*\(|\b\d{2}\.\d{3,}\b")
# A place may be published for a vulnerable object only when it is this coarse.
PUBLIC_AREA_RE = re.compile(
    r"municipality|district|nagarpalika|metropolitan|नगरपालिका|जिल्ला|"
    r"^(kathmandu|lalitpur|patan|bhaktapur|kirtipur|काठमाडौं|ललितपुर|भक्तपुर)$", re.IGNORECASE)
CONSENT_FILE = "consent.json"


def _read(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def load_extracted(run_dir: Path) -> Dict[str, Any]:
    run_dir = Path(run_dir)
    for name in ("02_resolved.json", "01_extracted.json"):
        if (run_dir / name).is_file():
            return _read(run_dir / name, {})
    return {}


def location_findings(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Vulnerable entities whose record gives away where they are."""
    sites = {}
    for col, item in ap.iter_entities(data):
        if col in SITE_COLLECTIONS:
            sites[ap.expand(item["id"])] = str(item.get("name") or "")
    site_names = [n for n in sites.values() if n and not PUBLIC_AREA_RE.search(n)]
    out = []
    for col, item in ap.iter_entities(data):
        if col not in VULNERABLE_COLLECTIONS:
            continue
        clues = []
        for field, value in item.items():
            if field in ("id", "resolution", "name"):
                continue
            for v in value if isinstance(value, list) else [value]:
                if not isinstance(v, str):
                    continue
                ref = ap.expand(v)
                if ref in sites and not PUBLIC_AREA_RE.search(sites[ref]):
                    clues.append(f"{field}: {sites[ref] or v}")
                elif COORDINATE_RE.search(v) or any(n.casefold() in v.casefold() for n in site_names):
                    clues.append(f"{field}: text names a location")
        if clues:
            out.append({"id": item["id"], "name": item.get("name") or item["id"], "clues": clues})
    return out


def consent_covers(run_dir: Path, entity: str, chunk_ids: List[str]) -> bool:
    for rec in _read(Path(run_dir) / CONSENT_FILE, {}).get("records", []):
        if "publication" not in rec.get("permits", []) or rec.get("withdrawn"):
            continue
        if ap.expand(entity) in {ap.expand(e) for e in rec.get("entities", [])}:
            return True
        if chunk_ids and set(chunk_ids) <= set(rec.get("chunk_ids", [])):
            return True
    return False


def oral_history_entities(run_dir: Path, data: Dict[str, Any]) -> Dict[str, List[str]]:
    """{entity id: chunk ids} for entities drawn from oral-history material."""
    import evidence as ev

    chunks = ev.load_chunks(Path(run_dir))
    oral = {cid for cid, c in chunks.items() if c.get("oral_history")}
    links = ev.load_links(Path(run_dir))
    out = {}
    for _, item in ap.iter_entities(data):
        res = item.get("resolution") or {}
        ids = links.get(item["id"]) or links.get(res.get("original_id")) or []
        if oral & set(ids):
            out[item["id"]] = ids
    return out


def plan(run_dir: Path, data: Dict[str, Any]) -> Dict[str, Any]:
    """What to leave out of a bundle, and why."""
    live = dl.active(run_dir)
    choice = {(d["kind"], ap.expand(d.get("entity") or "")): d for d in live}
    excluded: Dict[str, str] = {}
    withheld, shown = [], []

    oral = oral_history_entities(run_dir, data)
    for eid, cids in oral.items():
        d = choice.get(("consent", ap.expand(eid)))
        if consent_covers(run_dir, eid, cids) or (d and d["option"] == "include"):
            continue
        excluded[ap.expand(eid)] = "no consent record"
    for (kind, eid), d in choice.items():
        if kind == "rights" and d["option"] == "exclude":
            excluded[eid] = "excluded by contributor"
        elif kind in ("possible_duplicate", "confirm_link") and d["option"] == "unsure":
            excluded[eid] = "identity not decided"
        elif kind == "consent" and d["option"] == "exclude":
            excluded[eid] = "no consent"

    for finding in location_findings(data):
        d = choice.get(("location", ap.expand(finding["id"])))
        (shown if d and d["option"] == "show" else withheld).append(ap.expand(finding["id"]))
    return {"excluded": excluded, "withheld_locations": withheld, "shown_locations": shown}


def filter_graph(graph, data: Dict[str, Any], safety: Dict[str, Any]):
    """Remove excluded entities and location clues of withheld objects from an rdflib graph, in place.
    Returns the number of triples removed."""
    from rdflib import Literal, URIRef

    before = len(graph)
    for eid in safety["excluded"]:
        for t in list(graph.triples((URIRef(eid), None, None))) + list(graph.triples((None, None, URIRef(eid)))):
            graph.remove(t)

    sites, public, site_names = set(), set(), []
    for col, item in ap.iter_entities(data):
        if col in SITE_COLLECTIONS:
            node, name = URIRef(ap.expand(item["id"])), str(item.get("name") or "")
            sites.add(node)
            if PUBLIC_AREA_RE.search(name):
                public.add(node)
            elif name:
                site_names.append(name.casefold())
    private = sites - public
    for eid in safety["withheld_locations"]:
        obj = URIRef(eid)
        # the object and the events directly attached to it (production, custody, ...)
        near = {obj} | {n for n in list(graph.objects(obj, None)) + list(graph.subjects(None, obj))
                        if isinstance(n, URIRef) and n not in sites}
        for node in near:
            for s, p, o in list(graph.triples((node, None, None))):
                leaks = o in private or (isinstance(o, Literal) and (
                    COORDINATE_RE.search(str(o)) or any(n in str(o).casefold() for n in site_names)))
                if leaks and not str(p).endswith("#label"):
                    graph.remove((s, p, o))
            for s, p, o in list(graph.triples((None, None, node))):
                if s in private:
                    graph.remove((s, p, o))
    return before - len(graph)
