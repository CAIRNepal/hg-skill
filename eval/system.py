"""Load a system output (run directory, Container JSON or bare Turtle) as predicted Items.

Public API: load_system_document(path) -> SystemDocument; find_document_output(system_root, doc_id); span_of(record).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from eval.align import Item
from eval.gold import CORE_COLLECTIONS, MAPPING

# Container JSON candidates inside a run directory / document directory, best first.
CONTAINER_FILES = ("02_resolved.json", "01_extracted.json", "predicted.json")
TURTLE_FILES = ("03_graph.ttl",)


@dataclass
class SystemDocument:
    path: Path
    kind: str                       # "container" or "turtle"
    items: list = field(default_factory=list)
    graph: object = None            # rdflib.Graph for turtle (for later triple scoring)
    container: dict | None = None   # parsed Container for json


def span_of(rec):
    s = rec.get("evidence_span") if isinstance(rec, dict) else None
    try:
        return (int(s["page_number"]), int(s["paragraph_span"][0]), int(s["paragraph_span"][1]))
    except (KeyError, TypeError, ValueError, IndexError):
        return None


def _items_from_container(container: dict) -> list:
    items = []
    for col in CORE_COLLECTIONS:
        for rec in container.get(col) or []:
            if isinstance(rec, dict) and rec.get("name"):
                items.append(Item(ref=str(rec.get("id", "")), collection=col, label=str(rec["name"]),
                                  span=span_of(rec), record=rec))
    return items


def _class_to_collection() -> dict:
    import yaml
    spec = yaml.safe_load(MAPPING.read_text(encoding="utf-8"))
    prefixes = spec.get("prefixes", {})
    out = {}
    for col, body in spec["container"]["collections"].items():
        cls = body.get("class")
        if col in CORE_COLLECTIONS and cls and ":" in cls:
            pfx, local = cls.split(":", 1)
            out.setdefault(prefixes.get(pfx, pfx + ":") + local, col)
    return out


def _items_from_turtle(graph) -> list:
    from rdflib import RDF, RDFS
    cmap = _class_to_collection()
    items = []
    for s in sorted(set(graph.subjects(RDF.type, None)), key=str):
        label = graph.value(s, RDFS.label)
        col = next((cmap[str(t)] for t in graph.objects(s, RDF.type) if str(t) in cmap), None)
        if col and label is not None:
            items.append(Item(ref=str(s), collection=col, label=str(label)))   # Turtle carries no evidence spans
    return items


def load_system_document(path) -> SystemDocument:
    """`path` is a run/document directory, a Container .json, or a bare .ttl file."""
    path = Path(path)
    if path.is_dir():
        for name in CONTAINER_FILES:
            if (path / name).is_file():
                path = path / name
                break
        else:
            for name in (*TURTLE_FILES, *(p.name for p in sorted(path.glob("*.ttl")))):
                if (path / name).is_file():
                    path = path / name
                    break
            else:
                raise FileNotFoundError(f"no Container JSON or Turtle found in {path}")
    if path.suffix == ".ttl":
        from rdflib import Graph
        g = Graph()
        g.parse(str(path), format="turtle")
        return SystemDocument(path=path, kind="turtle", items=_items_from_turtle(g), graph=g)
    container = json.loads(path.read_text(encoding="utf-8"))
    return SystemDocument(path=path, kind="container", items=_items_from_container(container), container=container)


def find_document_output(system_root, doc_id: str):
    """Locate the output for one benchmark document under a system root, or None."""
    root = Path(system_root)
    for cand in (root / doc_id, root / f"{doc_id}.ttl", root / f"{doc_id}.json"):
        if cand.exists():
            return cand
    return None
