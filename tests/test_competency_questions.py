"""Competency questions: what a curator wants to ask the graph, as SPARQL, run against the Stage 3 output of
a small fixture. A question that stops returning its answer means the model or the mapping changed in a way
that breaks a real use of the data. Each query is also checked against the ontology: every heritageGraph:
term it uses must be defined in schemas/HeritageGraph.ttl, so questions cannot drift from the model.

Add a question: drop a `cqNN-*.rq` file (first line `# CQ: <question>`) in tests/competency/ and its expected
rows below. Values are lexical forms, sorted.
"""
import json
import re
import sys
from pathlib import Path

import pytest
import yaml
from rdflib import Graph, URIRef

REPO_ROOT = Path(__file__).resolve().parents[1]
CQ_DIR = Path(__file__).resolve().parent / "competency"
for d in (REPO_ROOT / "skills" / "03_heritage-rdf-mapper" / "scripts", REPO_ROOT / "skills" / "common"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

from map_to_rdf import Mapper  # noqa: E402

HG = "https://w3id.org/heritagegraph/"
MAPPING = REPO_ROOT / "skills" / "03_heritage-rdf-mapper" / "assets" / "mappings" / "heritagegraph.yaml"

EXPECTED = {
    "cq01-structures-and-their-guthis.rq": [
        ("Krishna Mandir", "Krishna Mandir Guthi"),
        ("Kumbheshwar Temple", "Kumbheshwar Guthi"),
        ("Nyatapola Temple", "Siddhi Lakshmi Guthi"),
    ],
    "cq02-structures-in-place.rq": [("Krishna Mandir",), ("Kumbheshwar Temple",)],
    "cq03-guthis-of-pagodas-in-place.rq": [("Kumbheshwar Guthi",)],
    "cq04-rituals-of-structures.rq": [("Nyatapola Temple", "Bisket Jatra", "Siddhi Lakshmi Guthi")],
    "cq05-guthis-with-structures-and-rituals.rq": [("Siddhi Lakshmi Guthi",)],
    "cq06-construction-dates.rq": [
        ("Krishna Mandir", "1636-01-01T00:00:00", "1637-12-31T23:59:59"),
        ("Nyatapola Temple", "1701-10-01T00:00:00", "1702-11-30T23:59:59"),
    ],
    "cq07-structures-built-before-1700.rq": [("Krishna Mandir",)],
    "cq08-structures-without-guthi.rq": [("Unmanaged Pati",)],
}


@pytest.fixture(scope="module")
def graph():
    mapper = Mapper(yaml.safe_load(MAPPING.read_text(encoding="utf-8")), HG)
    mapper.map_container(json.loads((CQ_DIR / "container.json").read_text(encoding="utf-8")))
    return mapper.g


@pytest.fixture(scope="module")
def ontology():
    return Graph().parse(str(REPO_ROOT / "schemas" / "HeritageGraph.ttl"))


def test_every_query_file_has_expected_rows_and_a_question():
    files = {p.name for p in CQ_DIR.glob("cq*.rq")}
    assert files == set(EXPECTED), f"queries without expected rows or the reverse: {files ^ set(EXPECTED)}"
    for f in files:
        assert (CQ_DIR / f).read_text(encoding="utf-8").startswith("# CQ: "), f"{f} must start with '# CQ: <question>'"


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_competency_question_is_answered(graph, name):
    rows = sorted(tuple(str(v) for v in row) for row in graph.query((CQ_DIR / name).read_text(encoding="utf-8")))
    assert rows == sorted(EXPECTED[name])


CRM = "http://www.cidoc-crm.org/cidoc-crm/"


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_query_uses_only_terms_the_ontology_defines(ontology, name):
    """heritageGraph: and crm: terms in the query must be defined in schemas/HeritageGraph.ttl."""
    text = (CQ_DIR / name).read_text(encoding="utf-8")
    terms = {HG + t for t in re.findall(r"\bhg:([A-Za-z0-9_]+)", text)}
    terms |= {CRM + t for t in re.findall(r"\bcrm:([A-Za-z0-9_\-]+)", text)}
    terms |= set(re.findall(r"<(" + re.escape(HG) + r"[^>]+)>", text))
    assert terms, "a competency question should exercise the model"
    undefined = [t for t in sorted(terms) if (URIRef(t), None, None) not in ontology]
    assert not undefined, f"{name} uses terms that schemas/HeritageGraph.ttl does not define: {undefined}"


def test_fixture_is_a_valid_extraction():
    """The fixture must itself pass the Stage 1 gate, or the questions test an impossible input."""
    import subprocess
    r = subprocess.run([sys.executable, str(REPO_ROOT / "skills" / "01_heritage-extract" / "scripts" / "validate_extraction.py"),
                        str(CQ_DIR / "container.json")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
