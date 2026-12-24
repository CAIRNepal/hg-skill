"""Stage 4 applies hand-written domain shapes, reports warnings without failing, and types nodes
with their ontology superclasses before checking sh:class."""
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
STAGE4_DIR = REPO_ROOT / "skills" / "04_heritage-shacl-validate" / "scripts"
COMMON_DIR = REPO_ROOT / "skills" / "common"
for d in (STAGE4_DIR, COMMON_DIR):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

from rdflib import Graph, RDF, URIRef  # noqa: E402

from validate import main as validate_main, superclass_closure, with_inherited_types  # noqa: E402

PREFIXES = """
@prefix crm: <http://www.cidoc-crm.org/cidoc-crm/> .
@prefix crminf: <http://www.cidoc-crm.org/extensions/crminf/> .
@prefix hg: <https://w3id.org/heritagegraph/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix geo: <http://www.opengis.net/ont/geosparql#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
"""
# A minimal graph that passes the generated shapes: one Guthi with a name.
BASE_GRAPH = 'hg:guthi-x a hg:Guthi ; rdfs:label "X Guthi" .\n'


def run(tmp_path, body):
    g = tmp_path / "g.ttl"
    g.write_text(PREFIXES + BASE_GRAPH + body, encoding="utf-8")
    report = tmp_path / "r.json"
    orig = sys.argv
    try:
        sys.argv = ["x", str(g), "--report", str(report)]
        rc = validate_main()
    finally:
        sys.argv = orig
    return rc, json.loads(report.read_text(encoding="utf-8"))


def test_inverted_time_span_fails_the_gate(tmp_path):
    rc, rep = run(tmp_path, """
hg:ts1 a crm:E52_Time-Span ;
    crm:P82a_begin_of_the_begin "1703-01-01T00:00:00"^^xsd:dateTime ;
    crm:P82b_end_of_the_end "1702-01-01T00:00:00"^^xsd:dateTime .
""")
    assert rc == 1 and rep["conforms"] is False
    assert any(v["focusNode"].endswith("ts1") and v["constraint"] == "LessThanOrEqualsConstraintComponent"
               for v in rep["violations"])


def test_swapped_coordinates_warn_but_do_not_fail(tmp_path):
    rc, rep = run(tmp_path, """
hg:place-patan a crm:E53_Place ; rdfs:label "Patan" ;
    crm:P168_place_is_defined_by "POINT(27.67 85.32)"^^geo:wktLiteral .
""")
    assert rep["violations"] == [] and rc == 0 and rep["conforms"] is True
    assert any(w["focusNode"].endswith("place-patan") for w in rep["warnings"])


def test_correct_coordinates_raise_nothing(tmp_path):
    rc, rep = run(tmp_path, """
hg:place-patan a crm:E53_Place ; rdfs:label "Patan" ;
    crm:P168_place_is_defined_by "POINT(85.32 27.67)"^^geo:wktLiteral .
""")
    assert rc == 0 and rep["warnings"] == []


def test_ontology_superclasses_are_added_before_validation():
    ont = Graph().parse(str(REPO_ROOT / "schemas" / "HeritageGraph.ttl"))
    closure = superclass_closure(ont)
    data = Graph()
    temple = URIRef("https://w3id.org/heritagegraph/t1")
    data.add((temple, RDF.type, URIRef("https://w3id.org/heritagegraph/Temple")))
    out, added = with_inherited_types(data, closure)
    types = set(out.objects(temple, RDF.type))
    assert URIRef("http://www.cidoc-crm.org/cidoc-crm/E22_Human-Made_Object") in types
    assert URIRef("https://w3id.org/heritagegraph/ArchitecturalStructure") in types
    assert added >= 3
    assert len(data) == 1  # the input graph is not modified
