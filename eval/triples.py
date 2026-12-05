"""Triple-level scoring and the validity-correctness gap (E2). Registers metrics["triples"].

Public API (reusable by later tickets):
  align_ignoring_collection(gold_items, pred_items) -> Alignment   cross-collection fallback alignment
  extended_pairs(alignment) -> list[Pair]    primary pairs plus cross-collection pairs of the leftovers
  reference_graph(gold_doc) -> rdflib.Graph  gold Container mapped by the deterministic mapper
  system_graph(system_doc) -> (Graph, mapper_report | None)
  shacl_report(graph) -> dict                validate.py report for an in-memory graph
  graph_entities(graph) -> {node: Item}      typed, labelled core entities of a graph
  score_triples(gold, system, alignment) -> dict   the per-document "triples" metrics
  aggregate_triples(results) -> dict               registered in score.AGGREGATORS["triples"]

Headline triple P/R/F1 is end-to-end: TP = gold content triples the system reproduced, FN = every other gold
content triple (missed entities included), FP = every other system content triple (invented entities included).
Triples whose subject is an optional gold entity (or a system entity aligned to one) count neither way.
`<mode>.conditional_on_alignment` is the secondary number over aligned subjects only (it ignores missed and
invented entities). Literals are compared by lexical form (NFC, whitespace-collapsed) and datatype, with
xsd:string, rdf:langString and plain literals equivalent and language tags ignored. Blank nodes are skolemized
to stable IRIs (eval.system.skolemize) before scoring.

Alignment never reads URI strings. Node URIs are used only to find an aligned entity's node in its graph,
and dcterms:identifier (a URI-derived literal) is never compared.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import replace
from pathlib import Path

from eval.align import THRESHOLD, Alignment, Item, align, fold
from eval.gold import MAPPER, MAPPING, REPO_ROOT, SHAPES, VALIDATOR, GoldDocument, build_reference_graph
from eval.system import SystemDocument, _class_to_collection, skolemize

XSD_ANYURI = "http://www.w3.org/2001/XMLSchema#anyURI"
XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"
RDF_LANGSTRING = "http://www.w3.org/1999/02/22-rdf-syntax-ns#langString"
DCT_IDENTIFIER = "http://purl.org/dc/terms/identifier"
RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
RDFS_LABEL = "http://www.w3.org/2000/01/rdf-schema#label"
UNALIGNED = "urn:eval:unaligned:"
ONTOLOGY = REPO_ROOT / "schemas" / "HeritageGraph.ttl"


# ---- alignment fallback -------------------------------------------------------------------------

def align_ignoring_collection(gold: list, pred: list, threshold: float = THRESHOLD) -> Alignment:
    """Align by label and span only, so a wrongly-typed system entity still pairs with its gold entity."""
    g = [replace(x, collection="*") for x in gold]
    p = [replace(x, collection="*") for x in pred]
    al = align(g, p, threshold)
    by_g = {id(a): o for a, o in zip(g, gold)}
    by_p = {id(a): o for a, o in zip(p, pred)}
    for pr in al.pairs:
        pr.gold, pr.pred = by_g[id(pr.gold)], by_p[id(pr.pred)]
    return Alignment(al.pairs, [by_g[id(x)] for x in al.unmatched_gold], [by_p[id(x)] for x in al.unmatched_pred])


def extended_pairs(al: Alignment) -> list:
    """Primary pairs plus cross-collection pairs among the entities the primary alignment left over."""
    return list(al.pairs) + align_ignoring_collection(al.unmatched_gold, al.unmatched_pred).pairs


# ---- graphs -------------------------------------------------------------------------------------

def _run(cmd):
    return subprocess.run([sys.executable, *map(str, cmd)], capture_output=True, text=True, encoding="utf-8")


def reference_graph(gold: GoldDocument):
    from rdflib import Graph
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "gold.ttl"
        build_reference_graph(gold, out)
        g = Graph()
        g.parse(str(out), format="turtle")
    return skolemize(g)


def system_graph(system: SystemDocument | None):
    """(graph, mapper_report). A missing system output is an empty graph."""
    from rdflib import Graph
    if system is None:
        return Graph(), None
    if system.kind == "turtle":
        return skolemize(system.graph), None
    g, report = Graph(), None
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "sys.ttl"
        r = _run([MAPPER, system.path, "--mapping", MAPPING, "--out", out])
        if r.returncode == 0 and out.exists():
            g.parse(str(out), format="turtle")
            try:
                report = json.loads(r.stdout)
            except ValueError:
                report = None
    return skolemize(g), report


def shacl_report(graph) -> dict:
    with tempfile.TemporaryDirectory() as td:
        ttl, rep = Path(td) / "g.ttl", Path(td) / "r.json"
        graph.serialize(destination=str(ttl), format="turtle")
        _run([VALIDATOR, ttl, "--shapes", SHAPES, "--report", rep])
        if rep.exists():
            return json.loads(rep.read_text(encoding="utf-8"))
    return {"conforms": False, "vacuous": True, "violations": [], "shape_coverage": {}}


def graph_entities(graph) -> dict:
    """rdflib node -> Item for every typed, labelled core entity (label and collection only; no spans)."""
    from rdflib import RDF, RDFS
    cmap = _class_to_collection()
    out = {}
    for s in sorted(set(graph.subjects(RDF.type, None)), key=str):
        label = graph.value(s, RDFS.label)
        col = next((cmap[str(t)] for t in graph.objects(s, RDF.type) if str(t) in cmap), None)
        if col and label is not None:
            out[s] = Item(ref=str(s), collection=col, label=str(label))
    return out


def _prefixes() -> dict:
    import yaml
    return yaml.safe_load(Path(MAPPING).read_text(encoding="utf-8")).get("prefixes", {})


def _node_for(item: Item, nodes: dict, prefixes: dict):
    """Graph node of an alignment Item: its CURIE/IRI id if present, else a unique label+collection match."""
    from rdflib import URIRef
    cands = [item.ref]
    if ":" in item.ref:
        pfx, local = item.ref.split(":", 1)
        if pfx in prefixes:
            cands.insert(0, prefixes[pfx] + local)
    for c in cands:
        if URIRef(c) in nodes:
            return URIRef(c)
    same = [n for n, it in nodes.items() if it.collection == item.collection and fold(it.label) == fold(item.label)]
    return same[0] if len(same) == 1 else None


# ---- triple sets --------------------------------------------------------------------------------

def _lex(text) -> str:
    return unicodedata.normalize("NFC", " ".join(str(text).split()))


def _dt(o) -> str:
    dt = str(o.datatype or "")
    return "" if dt in (XSD_STRING, RDF_LANGSTRING) else dt


def _lit(o) -> tuple:
    """Match key of a literal: lexical form and datatype; xsd:string == plain == lang-tagged, tags ignored."""
    return ("lit", _lex(o), _dt(o))


def _skip(p, o) -> bool:
    from rdflib import Literal
    return str(p) == DCT_IDENTIFIER or (isinstance(o, Literal) and str(o.datatype) == XSD_ANYURI)


def _content_key(graph, node):
    """URI-free identity of a non-core typed node (a time-span, say): its types and literal properties."""
    from rdflib import Literal, RDF
    parts = [("t", str(t)) for t in graph.objects(node, RDF.type)]
    parts += [("l", str(p), _lit(o)) for p, o in graph.predicate_objects(node)
              if isinstance(o, Literal) and not _skip(p, o)]
    return "content:" + repr(sorted(parts, key=repr))


def _content_triples(graph, node_map: dict, entity_nodes: set, rewrite: bool, accepted=None, gold_label=None):
    """{(s, p, o): subject_is_aligned}. Aligned entity URIs are rewritten to their gold nodes when `rewrite`;
    unaligned system entities are namespaced so they can never collide with a gold URI; other typed nodes
    (time-spans) are keyed by content on both sides, so a correct time-span matches whatever its URI."""
    from rdflib import RDF, URIRef
    typed = set(graph.subjects(RDF.type, None))
    keys = {}

    def node_key(n):
        if n in node_map:
            return str(node_map[n])
        if n in entity_nodes:
            return UNALIGNED + str(n) if rewrite else str(n)
        if n in typed:
            if n not in keys:
                keys[n] = _content_key(graph, n)
            return keys[n]
        return str(n)

    rows = {}
    for s, p, o in graph:
        if _skip(p, o) or not isinstance(s, URIRef):
            continue
        aligned = (s in node_map) if rewrite else (s in entity_nodes)
        sk = node_key(s)
        if isinstance(o, URIRef):
            ok = ("uri", node_key(o))
        else:
            ok = _lit(o)
            if rewrite and str(p) == RDFS_LABEL and s in node_map and fold(str(o)) in accepted[s]:
                ok = ("lit", _lex(gold_label[s]), _dt(o))
        rows[(sk, str(p), ok)] = aligned
    return rows


def _prf(tp, fp, fn):
    from eval.score import prf
    return prf(tp, fp, fn)


def _types(graph, node):
    from rdflib import RDF
    return frozenset(str(t) for t in graph.objects(node, RDF.type))


def _superclasses() -> dict:
    from rdflib import RDFS, Graph
    g = Graph()
    g.parse(str(ONTOLOGY), format="turtle")
    direct = {}
    for a, b in g.subject_objects(RDFS.subClassOf):
        direct.setdefault(str(a), set()).add(str(b))
    out = {}
    for c, parents in direct.items():
        seen, stack = set(), list(parents)
        while stack:
            x = stack.pop()
            if x not in seen:
                seen.add(x)
                stack.extend(direct.get(x, ()))
        out[c] = seen
    return out


def _fmt(t):
    return {"subject": t[0], "predicate": t[1], "object": t[2][1]}


def score_triples(gold: GoldDocument, system: SystemDocument | None, alignment: Alignment) -> dict:
    from rdflib import URIRef
    ggraph = reference_graph(gold)
    sgraph, mreport = system_graph(system)
    gnodes, snodes = graph_entities(ggraph), graph_entities(sgraph)
    prefixes = _prefixes()

    node_map, accepted, gold_label = {}, {}, {}
    for pr in extended_pairs(alignment):
        gn, sn = _node_for(pr.gold, gnodes, prefixes), _node_for(pr.pred, snodes, prefixes)
        if gn is not None and sn is not None:
            node_map[sn] = gn
            accepted[sn] = {fold(x) for x in (pr.gold.label, *pr.gold.alt_labels)}
            gold_label[sn] = pr.gold.label

    # class accuracy over aligned entities (exact, plus separately reported superclass credit)
    supers, exact, partial, class_rows = _superclasses(), 0, 0, []
    for sn, gn in node_map.items():
        g_t, s_t = _types(ggraph, gn), _types(sgraph, sn)
        if g_t == s_t:
            exact, verdict = exact + 1, "exact"
        elif any(s in supers.get(g, ()) for g in g_t for s in s_t):
            partial, verdict = partial + 1, "superclass"
        else:
            verdict = "wrong"
        class_rows.append({"gold": str(gn), "predicted": str(sn), "gold_class": sorted(g_t),
                           "predicted_class": sorted(s_t), "verdict": verdict})
    n = len(node_map)

    gold_all = _content_triples(ggraph, {}, set(gnodes), False)
    sys_all = _content_triples(sgraph, node_map, set(snodes), True, accepted, gold_label)
    aligned_subj = {str(g) for g in node_map.values()}
    g_al = {t for t in gold_all if t[0] in aligned_subj}
    s_al = {t for t, a in sys_all.items() if a}
    optional = set()
    for e in gold.entities:
        if e.optional:
            n_ = _node_for(Item(ref=e.id, collection=e.collection, label=e.label), gnodes, prefixes)
            if n_ is not None:
                optional.add(str(n_))
    g_e2e = {t for t in gold_all if t[0] not in optional}
    s_e2e = {t for t in sys_all if t[0] not in optional}

    def mode(with_types):
        keep = (lambda t: True) if with_types else (lambda t: t[1] != RDF_TYPE)
        G, S = {t for t in g_e2e if keep(t)}, {t for t in s_e2e if keep(t)}
        out = _prf(len(G & S), len(S - G), len(G - S))
        out["missing"] = [_fmt(t) for t in sorted(G - S, key=str)]
        out["wrong"] = [_fmt(t) for t in sorted(S - G, key=str)]
        Ga, Sa = {t for t in g_al if keep(t)}, {t for t in s_al if keep(t)}
        out["conditional_on_alignment"] = _prf(len(Ga & Sa), len(Sa - Ga), len(Ga - Sa))
        return out

    # property accuracy over aligned head-tail pairs: the gold predicate(s) must be used
    def by_pair(triples):
        d = {}
        for s, p, o in triples:
            if p != RDF_TYPE and o[0] == "uri" and s in aligned_subj and o[1] in aligned_subj:
                d.setdefault((s, o[1]), set()).add(p)
        return d
    gp, sp = by_pair(g_al), by_pair(s_al)
    pairs = [(g, sp[k]) for k, g in gp.items() if k in sp]
    prop_ok = sum(1 for g, s in pairs if g <= s)

    # validity and the validity-correctness gap
    errors = [t for t in sys_all if t not in gold_all]
    unsupported = [t for t in errors if not sys_all[t]]
    rep = shacl_report(sgraph) if system is not None else {"conforms": False, "vacuous": True}
    conformant = bool(rep.get("conforms")) and not rep.get("vacuous")
    ntrip = len(sys_all)
    viol = len(rep.get("violations", []))
    um = mreport.get("unmapped_fields") if mreport else None
    from rdflib import Literal
    lang_tags = sum(1 for o in sgraph.objects() if isinstance(o, Literal) and o.language)
    return {
        "with_types": mode(True),
        "without_types": mode(False),
        "class_accuracy": {"aligned": n, "exact": exact, "superclass": partial,
                           "accuracy": exact / n if n else 0.0,
                           "accuracy_with_superclass_credit": (exact + partial) / n if n else 0.0,
                           "rows": class_rows},
        "property_accuracy": {"pairs": len(pairs), "correct": prop_ok,
                              "accuracy": prop_ok / len(pairs) if pairs else 0.0},
        "validity": {"conformant": conformant, "conforms": bool(rep.get("conforms")),
                     "vacuous": bool(rep.get("vacuous")), "triples": ntrip, "violations": viol,
                     "violations_per_100_triples": 100 * viol / ntrip if ntrip else 0.0,
                     "shapes_matched": int(rep.get("shape_coverage", {}).get("shapes_matched", 0)),
                     "unmapped_fields": sum(um.values()) if isinstance(um, dict) else None,
                     "literal_language_tags": lang_tags},
        "gap": {"conformant": conformant, "triples": ntrip,
                "wrong_triples": len(errors) - len(unsupported), "unsupported_triples": len(unsupported),
                "has_error": bool(errors), "errors": [_fmt(t) for t in sorted(errors, key=str)]},
    }


def aggregate_triples(results: list) -> dict:
    rows = [r.metrics["triples"] for r in results]
    n = len(rows) or 1
    out = {}

    def pooled(ms):
        return {"micro": _prf(sum(m["tp"] for m in ms), sum(m["fp"] for m in ms), sum(m["fn"] for m in ms)),
                "macro": {k: sum(m[k] for m in ms) / n for k in ("precision", "recall", "f1")}}
    for mode in ("with_types", "without_types"):
        ms = [x[mode] for x in rows]
        out[mode] = {**pooled(ms), "conditional_on_alignment": pooled([m["conditional_on_alignment"] for m in ms])}
    ca = [x["class_accuracy"] for x in rows]
    tot, ex, sc = (sum(c[k] for c in ca) for k in ("aligned", "exact", "superclass"))
    out["class_accuracy"] = {"aligned": tot, "exact": ex, "superclass": sc,
                             "accuracy": ex / tot if tot else 0.0,
                             "accuracy_with_superclass_credit": (ex + sc) / tot if tot else 0.0}
    pa = [x["property_accuracy"] for x in rows]
    pt, pc = sum(p["pairs"] for p in pa), sum(p["correct"] for p in pa)
    out["property_accuracy"] = {"pairs": pt, "correct": pc, "accuracy": pc / pt if pt else 0.0}
    v = [x["validity"] for x in rows]
    tt = sum(x["triples"] for x in v)
    cd = sum(x["conformant"] for x in v)
    out["validity"] = {"documents": len(rows), "conformant_documents": cd,
                       "conformance_rate": cd / len(rows) if rows else 0.0,
                       "violations_per_100_triples": 100 * sum(x["violations"] for x in v) / tt if tt else 0.0,
                       "shapes_matched": sum(x["shapes_matched"] for x in v),
                       "unmapped_fields": sum(x["unmapped_fields"] or 0 for x in v)}
    conf = [x["gap"] for x in rows if x["gap"]["conformant"]]
    ctrip = sum(g["triples"] for g in conf)
    bad = sum(g["wrong_triples"] + g["unsupported_triples"] for g in conf)
    bad_docs = sum(g["has_error"] for g in conf)
    out["gap"] = {"conformant_documents": len(conf), "conformant_with_wrong_or_unsupported": bad_docs,
                  "share_conformant_graphs_with_error": bad_docs / len(conf) if conf else 0.0,
                  "conformant_triples": ctrip, "conformant_wrong_or_unsupported_triples": bad,
                  "share_conformant_triples_wrong": bad / ctrip if ctrip else 0.0}
    return out
