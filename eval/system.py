"""Load a system output (run directory, Container JSON or bare Turtle) as predicted Items.

Public API: load_system_document(path) -> SystemDocument; find_document_output(system_root, doc_id); span_of(record);
skolemize(graph) -> graph with blank nodes replaced by stable IRIs; container_from_graph(graph) -> Container-shaped
records recovered from Turtle by inverting the Stage 3 Container mapping.

A Turtle output's records hold only what the mapper writes: slots the mapping has no predicate for (a time-span's
verbatim `text`, `sensitivity`, `license`, the date of a structure, which lives on its production event) and enum
values outside the permissible list are not in the graph, so they cannot be recovered.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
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
    container: dict | None = None   # parsed Container for json (None for turtle: identity scoring needs one)
    records: dict | None = None     # Container-shaped records for attribute/date/relation scoring: the parsed
                                    # Container for json, container_from_graph(graph) for turtle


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


@lru_cache(maxsize=1)
def _mapping_spec() -> dict:
    import yaml
    return yaml.safe_load(MAPPING.read_text(encoding="utf-8"))


def _expand(curie: str) -> str:
    prefixes = _mapping_spec().get("prefixes", {})
    pfx, _, local = curie.partition(":")
    return prefixes.get(pfx, pfx + ":") + local


def _class_to_collection(core_only: bool = True) -> dict:
    out = {}
    for col, body in _mapping_spec()["container"]["collections"].items():
        cls = body.get("class")
        if (col in CORE_COLLECTIONS or not core_only) and cls and ":" in cls:
            out.setdefault(_expand(cls), col)
    return out


@lru_cache(maxsize=1)
def _slots_by_predicate() -> dict:
    """{collection: {predicate IRI: (slot name, slot config)}} from the Container mapping."""
    out = {}
    for col, body in _mapping_spec()["container"]["collections"].items():
        d = out.setdefault(col, {})
        for name, cfg in (body.get("slots") or {}).items():
            d.setdefault(_expand(cfg["p"]), (name, cfg))
    return out


SKOLEM = "urn:eval:skolem:"


def skolemize(graph):
    """Replace blank nodes by IRIs under SKOLEM. The labels come from rdflib's canonical labelling, so they
    depend only on the graph's content: two parses of the same Turtle get the same IRIs."""
    from rdflib import BNode, Graph, URIRef
    if graph is None or not any(isinstance(x, BNode) for t in graph for x in (t[0], t[2])):
        return graph
    from rdflib.compare import to_canonical_graph
    out = Graph()
    for pfx, ns in graph.namespaces():
        out.bind(pfx, ns)

    def sk(n):
        return URIRef(SKOLEM + str(n)) if isinstance(n, BNode) else n

    for s_, p_, o_ in to_canonical_graph(graph):
        out.add((sk(s_), p_, sk(o_)))
    return out


def _slot_value(o, cfg):
    from rdflib import Literal, URIRef
    if cfg.get("enum") and isinstance(o, URIRef):
        iri, enum = str(o), _expand(cfg["enum"]) + "#"
        if iri.startswith(enum):
            return iri[len(enum):]
        return iri.rsplit("#", 1)[-1].rsplit("/", 1)[-1]          # an LLM's own enum IRI: take its local name
    if isinstance(o, Literal) and str(o.datatype or "").endswith("#boolean"):
        return str(o).strip().lower() in ("true", "1")
    return str(o)


def container_from_graph(graph) -> dict:
    """Invert the Stage 3 Container mapping: {collection: [record]}, one record per subject typed with a mapped
    class. Record ids (and ref values) are the node IRIs; enum IRIs `<enum>#<Value>` become `Value`; literals
    become their lexical form. A single value is a scalar, several are a sorted list."""
    from rdflib import RDF
    core, every, slots = _class_to_collection(), _class_to_collection(core_only=False), _slots_by_predicate()
    out: dict = {}
    for s in sorted(set(graph.subjects(RDF.type, None)), key=str):
        types = [str(t) for t in graph.objects(s, RDF.type)]
        col = next((core[t] for t in types if t in core), None) or next((every[t] for t in types if t in every), None)
        if col is None:
            continue
        rec: dict = {"id": str(s)}
        for p, o in graph.predicate_objects(s):
            hit = slots.get(col, {}).get(str(p))
            if hit is None or hit[1].get("identity") or hit[0] == "id":
                continue
            rec.setdefault(hit[0], []).append(_slot_value(o, hit[1]))
        for k, v in list(rec.items()):
            if isinstance(v, list):
                rec[k] = v[0] if len(v) == 1 else sorted(v, key=str)
        out.setdefault(col, []).append(rec)
    return out


def _items_from_turtle(graph, records: dict | None = None) -> list:
    from rdflib import RDF, RDFS
    cmap = _class_to_collection()
    by_id = {r["id"]: r for recs in (records or {}).values() for r in recs}
    items = []
    for s in sorted(set(graph.subjects(RDF.type, None)), key=str):
        label = graph.value(s, RDFS.label)
        col = next((cmap[str(t)] for t in graph.objects(s, RDF.type) if str(t) in cmap), None)
        if col and label is not None:     # Turtle carries no evidence spans
            items.append(Item(ref=str(s), collection=col, label=str(label), record=by_id.get(str(s), {})))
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
        g = skolemize(g)
        records = container_from_graph(g)
        return SystemDocument(path=path, kind="turtle", items=_items_from_turtle(g, records), graph=g, records=records)
    container = json.loads(path.read_text(encoding="utf-8"))
    return SystemDocument(path=path, kind="container", items=_items_from_container(container), container=container,
                          records=container)


def find_document_output(system_root, doc_id: str):
    """Locate the output for one benchmark document under a system root, or None."""
    root = Path(system_root)
    for cand in (root / doc_id, root / f"{doc_id}.ttl", root / f"{doc_id}.json"):
        if cand.exists():
            return cand
    return None
