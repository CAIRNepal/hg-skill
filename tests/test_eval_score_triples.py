"""hg eval score: triple P/R/F1, class/property accuracy and the validity-correctness gap (issue #65).
Seam: the `hg eval score` command on eval/fixtures/tiny_benchmark.

Expected numbers are derived by hand from the fixture (see known_errors.json), not from the scorer.
Headline triple P/R/F1 is end-to-end: TP = matched content triples, FN = every unmatched gold content triple
(including those of missed entities), FP = every unmatched system content triple (including invented entities
and time-spans, which are matched by content). Triples about an optional gold entity count neither way.
`conditional_on_alignment` keeps the older number, over aligned subjects only. Per document (type triples included):
  doc-001: e2e 5 tp / 7 fp (partial label, invented style, Kathmandu x2, time-span x3 with the wrong 1705 bound)
           / 5 fn (label, note, gold time-span x3); conditional 5 / 2 / 2. Conforms.
  doc-002: e2e 4 / 0 / 4 (Bhimsen Temple's 4 triples missed; the optional festival counts neither way);
           conditional 5 / 1 (festival typed as a structure) / 1 (the type). Conforms.
  doc-003: e2e 5 / 3 (invented time-span 1500/1600) / 1 (the wrong relation slot is dropped by the mapper, so the
           location triple is missing); conditional 5 / 0 / 1. Conforms.
All three documents conform to the SHACL shapes yet two of them carry wrong or invented triples: the
"SHACL-valid but wrong graph" demonstration of the validity-correctness gap. (The predicted bounds were once bare
years, ill-typed xsd:dateTime, which made doc-001 and doc-003 non-conformant and hid this gap.)
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from hg.cli import main  # noqa: E402

FIXTURE = REPO_ROOT / "eval" / "fixtures" / "tiny_benchmark"


def score(tmp_path, gold=FIXTURE, system=FIXTURE, name="metrics.json"):
    out = tmp_path / name
    assert main(["eval", "score", "--gold", str(gold), "--system", str(system), "--out", str(out)]) == 0
    return json.loads(out.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def metrics(tmp_path_factory):
    return score(tmp_path_factory.mktemp("m"))


def approx(x):
    return pytest.approx(x, abs=1e-4)


def prf_tuple(m):
    return (m["tp"], m["fp"], m["fn"])


def test_triple_prf_with_and_without_type_triples(metrics):
    t = metrics["triples"]
    assert prf_tuple(t["with_types"]["micro"]) == (13, 10, 11)
    assert t["with_types"]["micro"]["precision"] == approx(13 / 23)
    assert t["with_types"]["micro"]["recall"] == approx(13 / 24)
    assert prf_tuple(t["without_types"]["micro"]) == (7, 7, 9)
    docs = metrics["documents"]
    assert prf_tuple(docs["doc-001"]["triples"]["with_types"]) == (5, 7, 5)
    assert prf_tuple(docs["doc-002"]["triples"]["with_types"]) == (4, 0, 4)
    assert prf_tuple(docs["doc-002"]["triples"]["without_types"]) == (2, 0, 3)
    assert prf_tuple(docs["doc-003"]["triples"]["with_types"]) == (4, 3, 2)      # different URIs; location and status dropped


def test_conditional_on_alignment_keeps_the_aligned_subject_number(metrics):
    t = metrics["triples"]
    assert prf_tuple(t["with_types"]["conditional_on_alignment"]["micro"]) == (14, 3, 5)
    assert prf_tuple(t["without_types"]["conditional_on_alignment"]["micro"]) == (8, 2, 4)
    docs = metrics["documents"]
    assert prf_tuple(docs["doc-001"]["triples"]["with_types"]["conditional_on_alignment"]) == (5, 2, 2)
    assert prf_tuple(docs["doc-002"]["triples"]["without_types"]["conditional_on_alignment"]) == (3, 0, 0)


def test_dropping_an_entity_costs_end_to_end_recall(tmp_path):
    """A system that copies the gold but leaves out one entity is perfect on aligned subjects only."""
    sysdir = tmp_path / "sys"
    shutil.copytree(FIXTURE, sysdir)
    gold = json.loads((FIXTURE / "doc-002" / "gold.json").read_text(encoding="utf-8"))
    gold["structures"] = []                                            # Bhimsen Temple not extracted
    (sysdir / "doc-002" / "predicted.json").write_text(json.dumps(gold), encoding="utf-8")
    d2 = score(tmp_path, system=sysdir)["documents"]["doc-002"]["triples"]["with_types"]
    assert d2["conditional_on_alignment"]["f1"] == 1.0
    assert prf_tuple(d2) == (4, 0, 4) and d2["recall"] == approx(0.5)


def _graph(ttl):
    from rdflib import Graph
    g = Graph()
    g.parse(data=ttl, format="turtle")
    return g


TTL_HEAD = """@prefix hg: <https://w3id.org/heritagegraph/> .
@prefix crm: <http://www.cidoc-crm.org/cidoc-crm/> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""


def test_literals_compare_by_lexical_form_ignoring_lang_and_xsd_string():
    sys.path.insert(0, str(REPO_ROOT))
    from eval.triples import _lit
    from rdflib import Literal, XSD
    assert _lit(Literal("Patan")) == _lit(Literal("Patan", datatype=XSD.string)) == _lit(Literal("Patan", lang="en"))
    assert _lit(Literal("1702", datatype=XSD.gYear)) != _lit(Literal("1702"))


def test_blank_nodes_are_skolemized_stably_not_dropped():
    sys.path.insert(0, str(REPO_ROOT))
    from eval.system import skolemize
    ttl = TTL_HEAD + """hg:s a hg:ArchitecturalStructure ; rdfs:label "S" ;
        crm:P108i_was_produced_by [ a crm:E12_Production ; rdfs:label "building of S" ] .
"""
    a, b = skolemize(_graph(ttl)), skolemize(_graph(ttl))
    assert len(a) == 5
    assert set(a) == set(b)                                  # stable ids across parses
    assert not any(type(x).__name__ == "BNode" for t in a for x in t)


def test_language_tagged_system_literals_still_match(tmp_path):
    sysdir = tmp_path / "sys"
    shutil.copytree(FIXTURE, sysdir)
    shutil.rmtree(sysdir / "doc-003")
    (sysdir / "doc-003.ttl").write_text(TTL_HEAD + """
hg:k a crm:E53_Place ; rdfs:label "Kathmandu"@en .
hg:p a hg:ArchitecturalStructure ; rdfs:label "Pashupatinath Temple"^^xsd:string ;
    hg:existenceStatus <https://w3id.org/heritagegraph/ExistenceStatus#Extant> ;
    crm:P55_has_current_location hg:k .
""", encoding="utf-8")
    d3 = score(tmp_path, system=sysdir)["documents"]["doc-003"]["triples"]
    assert prf_tuple(d3["with_types"]) == (6, 0, 0)
    assert d3["validity"]["literal_language_tags"] == 1


def test_class_accuracy_counts_wrong_collection_entities(metrics):
    c = metrics["triples"]["class_accuracy"]
    assert (c["aligned"], c["exact"], c["superclass"]) == (7, 6, 0)
    assert c["accuracy"] == approx(6 / 7)
    rows = metrics["documents"]["doc-002"]["triples"]["class_accuracy"]["rows"]
    assert [r["verdict"] for r in rows].count("wrong") == 1


def test_property_accuracy(metrics):
    p = metrics["triples"]["property_accuracy"]
    assert (p["pairs"], p["correct"]) == (1, 1)   # doc-003 lost its head-tail pair with the wrong slot


def test_structural_validity(metrics):
    v = metrics["triples"]["validity"]
    assert v["conformant_documents"] == 3 and v["conformance_rate"] == 1.0   # all bounds are valid xsd:dateTime now
    assert v["violations_per_100_triples"] == 0.0
    # 6, not 3: Stage 4 now types nodes with their ontology superclasses, so superclass shapes match too
    assert metrics["documents"]["doc-001"]["triples"]["validity"]["shapes_matched"] == 6
    assert metrics["documents"]["doc-001"]["triples"]["validity"]["unmapped_fields"] == 11


def test_gap_detects_shacl_valid_but_wrong_graphs(metrics):
    g = metrics["triples"]["gap"]
    assert g["conformant_documents"] == 3            # every document conforms, and every one of them is wrong
    assert g["share_conformant_graphs_with_error"] == 1.0
    assert g["conformant_triples"] == 25             # 12 + 6 + 7 (doc-003 has no existence_status, see test_eval_score_attr_date_rel)
    assert g["conformant_wrong_or_unsupported_triples"] == 11   # (2 + 5) + 1 + (0 + 3)
    assert g["share_conformant_triples_wrong"] == approx(11 / 25)
    docs = metrics["documents"]
    d1, d2, d3 = (docs[d]["triples"]["gap"] for d in ("doc-001", "doc-002", "doc-003"))
    assert (d1["triples"], d1["wrong_triples"], d1["unsupported_triples"]) == (12, 2, 5)  # label, style; Kathmandu x2, time-span x3
    assert (d2["wrong_triples"], d2["unsupported_triples"]) == (1, 0)                    # wrong class
    assert (d3["triples"], d3["wrong_triples"], d3["unsupported_triples"]) == (7, 0, 3)  # invented time-span
    assert d1["conformant"] and d2["conformant"] and d3["conformant"]


def test_correct_timespan_matches_by_content_and_makes_graph_conformant(tmp_path):
    sysdir = tmp_path / "sys"
    shutil.copytree(FIXTURE, sysdir)
    p = sysdir / "doc-001" / "predicted.json"
    p.write_text(p.read_text(encoding="utf-8").replace('"date_latest": "1705-12-31T23:59:59"', '"date_latest": "1702-12-31T23:59:59"'), encoding="utf-8")
    g = score(tmp_path, system=sysdir)["documents"]["doc-001"]["triples"]
    assert g["validity"]["conformant"] is True
    assert (g["gap"]["wrong_triples"], g["gap"]["unsupported_triples"]) == (2, 2)   # time-span triples now match gold


def test_triples_ignore_uri_strings(tmp_path):
    sysdir = tmp_path / "sys"
    shutil.copytree(FIXTURE, sysdir)
    for p in sysdir.glob("doc-*/predicted.json"):
        p.write_text(p.read_text(encoding="utf-8").replace("heritageGraph:", "https://example.org/other/"),
                     encoding="utf-8")
    assert score(tmp_path, name="a.json")["triples"] == score(tmp_path, system=sysdir, name="b.json")["triples"]


def test_acceptable_alternative_label_is_not_a_wrong_triple(tmp_path):
    sysdir = tmp_path / "sys"
    shutil.copytree(FIXTURE, sysdir)
    p = sysdir / "doc-001" / "predicted.json"
    p.write_text(p.read_text(encoding="utf-8").replace("Krishna Mandir, Patan", "Krishna Temple"), encoding="utf-8")
    d1 = score(tmp_path, system=sysdir)["documents"]["doc-001"]["triples"]
    assert prf_tuple(d1["with_types"]["conditional_on_alignment"]) == (6, 1, 1)   # only the invented style remains wrong
    assert prf_tuple(d1["with_types"]) == (6, 6, 4)   # end-to-end still charges Kathmandu, the time-spans, the note
    assert d1["gap"]["wrong_triples"] == 1


def test_non_conformant_graph_is_excluded_from_the_gap(tmp_path):
    sysdir = tmp_path / "sys"
    shutil.copytree(FIXTURE, sysdir)
    p = sysdir / "doc-002" / "predicted.json"
    p.write_text(p.read_text(encoding="utf-8").replace(
        '"name": "Indra Jatra",', '"name": "Indra Jatra", "has_current_location": "heritageGraph:struct-indra-jatra",'),
        encoding="utf-8")   # a structure is not a place
    m = score(tmp_path, system=sysdir)
    assert m["documents"]["doc-002"]["triples"]["validity"]["conformant"] is False
    assert m["triples"]["validity"]["conformance_rate"] == approx(2 / 3)    # doc-001 and doc-003 still conform
    assert m["triples"]["gap"]["conformant_documents"] == 2
    assert m["triples"]["gap"]["conformant_triples"] == 19                 # doc-002's 6 triples are excluded
    assert m["triples"]["gap"]["conformant_wrong_or_unsupported_triples"] == 10   # 7 + 3, no doc-002 error counted


def test_missing_system_document_is_non_conformant_and_all_missed(tmp_path):
    sysdir = tmp_path / "sys"
    shutil.copytree(FIXTURE, sysdir)
    shutil.rmtree(sysdir / "doc-003")
    d3 = score(tmp_path, system=sysdir)["documents"]["doc-003"]["triples"]
    assert d3["validity"]["conformant"] is False
    assert prf_tuple(d3["with_types"]) == (0, 0, 6)                         # end-to-end: every gold triple missed
    assert prf_tuple(d3["with_types"]["conditional_on_alignment"]) == (0, 0, 0)
