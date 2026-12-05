"""Gold benchmark format: a gold Container plus a sidecar, and its loader.

See eval/GOLD_FORMAT.md. Public API: load_gold, load_benchmark, build_reference_graph.
"""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MAPPER = REPO_ROOT / "skills" / "03_heritage-rdf-mapper" / "scripts" / "map_to_rdf.py"
MAPPING = REPO_ROOT / "skills" / "03_heritage-rdf-mapper" / "assets" / "mappings" / "heritagegraph.yaml"
VALIDATOR = REPO_ROOT / "skills" / "04_heritage-shacl-validate" / "scripts" / "validate.py"
SHAPES = REPO_ROOT / "schemas" / "HeritageGraph.shacl.ttl"

CORE_COLLECTIONS = (
    "structures", "places", "persons", "actors", "guthis", "festivals",
    "ritual_events", "deities", "human_made_objects", "production_events", "historical_events",
)
AMBIGUITY_CATEGORIES = ("identity", "type", "date reading", "attribution", "OCR")
IDENTITY_KEYS = ("kg_uri", "external_id", "nil")
ENTITY_KEYS = {"identity", "optional", "not_stated", "ambiguous", "acceptable_alternatives", "pooled"}


class GoldError(ValueError):
    """Invalid gold data. `problems` lists every issue found."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("\n".join(self.problems))


@dataclass
class GoldEntity:
    id: str
    collection: str
    label: str
    record: dict
    kg_uri: str | None = None
    external_id: str | None = None
    is_nil: bool = False
    cluster_id: str | None = None
    optional: bool = False
    not_stated: list = field(default_factory=list)
    ambiguous: dict | None = None
    acceptable_alternatives: dict = field(default_factory=dict)


@dataclass
class GoldDocument:
    doc_id: str
    path: Path
    container: dict
    sidecar: dict
    entities: list

    def entity(self, entity_id):
        for e in self.entities:
            if e.id == entity_id:
                return e
        raise KeyError(entity_id)


@dataclass
class ReferenceGraph:
    path: Path
    conforms: bool
    vacuous: bool
    triples: int
    shapes_matched: int


def _read_json(path: Path, problems: list):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        problems.append(f"{path.name}: file not found at {path}")
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        problems.append(f"{path.name}: not valid JSON ({exc})")
    return None


def _check_span(span):
    return (isinstance(span, dict) and isinstance(span.get("page_number"), int)
            and isinstance(span.get("paragraph_span"), list) and len(span["paragraph_span"]) == 2)


def _entities_from_container(container, problems):
    entities, seen = [], set()
    for col in CORE_COLLECTIONS:
        items = container.get(col, [])
        if not isinstance(items, list):
            problems.append(f"gold.json: collection '{col}' must be a list")
            continue
        for i, rec in enumerate(items):
            where = f"gold.json: {col}[{i}]"
            if not isinstance(rec, dict) or not rec.get("id"):
                problems.append(f"{where}: entity needs an 'id'")
                continue
            eid = rec["id"]
            if eid in seen:
                problems.append(f"gold.json: duplicate entity id '{eid}'")
            seen.add(eid)
            label = rec.get("name")
            if not label:
                problems.append(f"gold.json: {eid} has no 'name' (verbatim label)")
            if not _check_span(rec.get("evidence_span")):
                problems.append(f"gold.json: {eid} needs an evidence_span with page_number and a 2-item paragraph_span")
            entities.append(GoldEntity(id=eid, collection=col, label=label or "", record=rec))
    return entities


def _apply_sidecar(entities, sidecar, problems):
    by_id = {e.id: e for e in entities}
    side = sidecar.get("entities")
    if not isinstance(side, dict):
        problems.append("sidecar.json: 'entities' must be an object keyed by container entity id")
        return
    for eid in side:
        if eid not in by_id:
            problems.append(f"sidecar.json: entity '{eid}' is not in the gold container")
    for eid, ent in by_id.items():
        s = side.get(eid)
        if s is None:
            problems.append(f"sidecar.json: no identity entry for container entity '{eid}'")
            continue
        if not isinstance(s, dict):
            problems.append(f"sidecar.json: entry for '{eid}' must be an object")
            continue
        for k in sorted(set(s) - ENTITY_KEYS):
            problems.append(f"sidecar.json: {eid}: unknown key '{k}' (allowed: {sorted(ENTITY_KEYS)})")
        ident = s.get("identity")
        if not isinstance(ident, dict):
            problems.append(f"sidecar.json: {eid}: missing 'identity'")
        else:
            given = [k for k in IDENTITY_KEYS if ident.get(k) not in (None, False, "")]
            if len(given) != 1:
                problems.append(
                    f"sidecar.json: {eid}: identity must set exactly one of {list(IDENTITY_KEYS)}, got {given}")
            ent.kg_uri = ident.get("kg_uri") or None
            ent.external_id = ident.get("external_id") or None
            ent.is_nil = ident.get("nil") is True
            ent.cluster_id = ident.get("cluster_id")
            if not ent.cluster_id:
                problems.append(f"sidecar.json: {eid}: identity needs a 'cluster_id'")
        ent.optional = bool(s.get("optional", False))
        ns = s.get("not_stated", [])
        if not isinstance(ns, list):
            problems.append(f"sidecar.json: {eid}: 'not_stated' must be a list of slot names")
        else:
            ent.not_stated = list(ns)
        amb = s.get("ambiguous")
        if amb is not None:
            if not isinstance(amb, dict) or amb.get("category") not in AMBIGUITY_CATEGORIES:
                got = amb.get("category") if isinstance(amb, dict) else amb
                problems.append(
                    f"sidecar.json: {eid}: ambiguous.category '{got}' not in {list(AMBIGUITY_CATEGORIES)}")
            else:
                ent.ambiguous = amb
        alts = s.get("acceptable_alternatives", {})
        if not isinstance(alts, dict) or not all(isinstance(v, list) for v in alts.values()):
            problems.append(f"sidecar.json: {eid}: 'acceptable_alternatives' must map slot -> list of values")
        else:
            ent.acceptable_alternatives = alts


def load_gold(doc_dir) -> GoldDocument:
    """Load and validate `<doc_dir>/gold.json` + `<doc_dir>/sidecar.json`. Raises GoldError listing all problems."""
    doc_dir = Path(doc_dir)
    problems: list = []
    container = _read_json(doc_dir / "gold.json", problems)
    sidecar = _read_json(doc_dir / "sidecar.json", problems)
    if problems:
        raise GoldError(problems)
    if not isinstance(container, dict) or not container.get("id"):
        problems.append("gold.json: must be an object with an 'id'")
    if not isinstance(sidecar, dict):
        problems.append("sidecar.json: must be an object")
    if problems:
        raise GoldError(problems)
    entities = _entities_from_container(container, problems)
    _apply_sidecar(entities, sidecar, problems)
    if problems:
        raise GoldError(problems)
    return GoldDocument(doc_id=doc_dir.name, path=doc_dir, container=container, sidecar=sidecar, entities=entities)


def load_benchmark(root) -> list:
    """Load every document directory (those containing gold.json) under root, sorted by name."""
    root = Path(root)
    dirs = sorted(p for p in root.iterdir() if p.is_dir() and (p / "gold.json").exists())
    if not dirs:
        raise GoldError([f"{root}: no document directories containing gold.json"])
    return [load_gold(d) for d in dirs]


def build_reference_graph(doc: GoldDocument, out_ttl) -> ReferenceGraph:
    """Map the gold Container with the deterministic mapper and SHACL-check it (non-vacuous required)."""
    out_ttl = Path(out_ttl)
    out_ttl.parent.mkdir(parents=True, exist_ok=True)
    gold_json = doc.path / "gold.json"
    r = subprocess.run(
        [sys.executable, str(MAPPER), str(gold_json), "--mapping", str(MAPPING), "--out", str(out_ttl)],
        capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0 or not out_ttl.exists():
        raise GoldError([f"{doc.doc_id}: mapper failed: {(r.stderr or r.stdout).strip()}"])
    report_path = out_ttl.with_suffix(".shacl.json")
    subprocess.run(
        [sys.executable, str(VALIDATOR), str(out_ttl), "--shapes", str(SHAPES), "--report", str(report_path)],
        capture_output=True, text=True, encoding="utf-8")
    if not report_path.exists():
        raise GoldError([f"{doc.doc_id}: SHACL validation produced no report"])
    rep = json.loads(report_path.read_text(encoding="utf-8"))
    ref = ReferenceGraph(
        path=out_ttl, conforms=bool(rep["conforms"]), vacuous=bool(rep.get("vacuous")),
        triples=int(rep.get("triples", 0)),
        shapes_matched=int(rep.get("shape_coverage", {}).get("shapes_matched", 0)))
    if not ref.conforms:
        why = "vacuous (no shapes matched)" if ref.vacuous else "; ".join(
            f"{v['focusNode']} {v['path']}: {v['message']}" for v in rep.get("violations", [])[:5])
        raise GoldError([f"{doc.doc_id}: reference graph fails SHACL: {why}"])
    return ref
