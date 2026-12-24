"""Evidence links (01_evidence.json), rights inheritance, public-only bundles and the dataset description."""
import json
import sys
from pathlib import Path

import pytest
from rdflib import Dataset, Graph, Literal, URIRef
from rdflib.namespace import DCTERMS as DCT, RDF

REPO_ROOT = Path(__file__).resolve().parents[1]
for d in (REPO_ROOT / "skills" / "common", REPO_ROOT / "skills" / "06_heritage-contribute" / "scripts",
          REPO_ROOT / "skills" / "01_heritage-extract" / "scripts"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

import evidence as ev  # noqa: E402
from package_bundle import package_bundle  # noqa: E402
from validate_extraction import evidence_errors  # noqa: E402

HG = "https://w3id.org/heritagegraph/"


def make_run(tmp_path, links=None, chunk_tiers=("public", "restricted-sacred")):
    rd = tmp_path / "run-ev"
    rd.mkdir()
    items = [{"chunk_id": f"chunk-{i+1:03d}", "text": "x", "evidence_span": {"paragraph_span": [i + 1, i + 1]},
              "sensitivity": t, "license": "CC-BY-4.0"} for i, t in enumerate(chunk_tiers)]
    (rd / "00_preprocessed.json").write_text(json.dumps({"items": items}), encoding="utf-8")
    (rd / "01_extracted.json").write_text(json.dumps({
        "id": "heritageGraph:batch",
        "metadata": {"dataset_name": "Test set", "license": "https://creativecommons.org/licenses/by/4.0/"},
        "structures": [{"id": "heritageGraph:struct-open", "name": "Open Temple"},
                       {"id": "heritageGraph:struct-secret", "name": "Secret Shrine"},
                       {"id": "heritageGraph:struct-unlinked", "name": "Unlinked Shrine"}],
    }), encoding="utf-8")
    if links is not None:
        (rd / "01_evidence.json").write_text(json.dumps({"links": links}), encoding="utf-8")
    (rd / "03_graph.ttl").write_text(f"""@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix hg: <{HG}> .
hg:struct-open rdfs:label "Open Temple" ; hg:near hg:struct-secret .
hg:struct-secret rdfs:label "Secret Shrine" .
hg:struct-unlinked rdfs:label "Unlinked Shrine" .
""", encoding="utf-8")
    (rd / "manifest.json").write_text(json.dumps({"run_id": "run-ev", "environment": {"schema_version": "1.0.1"},
                                                  "source": {"sha256": "ab" * 32}}), encoding="utf-8")
    return rd


LINKS = {"heritageGraph:struct-open": ["chunk-001"],
         "heritageGraph:struct-secret": [{"chunk_id": "chunk-002", "quote": "..."}]}


def test_tier_order_and_most_restrictive():
    assert ev.most_restrictive(["public", "guthi-internal"]) == "guthi-internal"
    assert ev.most_restrictive(["guthi-internal", "restricted-sacred", "public"]) == "restricted-sacred"
    assert ev.most_restrictive([]) == "public"
    with pytest.raises(ValueError):
        ev.tier_rank("secret")


def test_rights_follow_the_linked_chunks(tmp_path):
    rd = make_run(tmp_path, LINKS)
    out = ev.resolve(rd, json.loads((rd / "01_extracted.json").read_text(encoding="utf-8")))
    by_id = {r["id"]: r for r in out["rights"]}
    assert by_id["heritageGraph:struct-secret"]["sensitivity"] == "restricted-sacred"
    assert by_id["heritageGraph:struct-secret"]["basis"] == "linked"
    assert by_id["heritageGraph:struct-open"]["sensitivity"] == "public"
    assert out["restricted_distribution"] is True
    spans = {e["id"]: e["evidence_span"] for e in out["evidence"]}
    assert spans["heritageGraph:struct-open"] == {"paragraph_span": [1, 1]}


def test_unlinked_entity_is_not_assumed_public_when_the_source_is_restricted(tmp_path):
    rd = make_run(tmp_path, LINKS)
    out = ev.resolve(rd, json.loads((rd / "01_extracted.json").read_text(encoding="utf-8")))
    r = {x["id"]: x for x in out["rights"]}["heritageGraph:struct-unlinked"]
    assert (r["sensitivity"], r["basis"]) == ("restricted-sacred", "inferred-from-run")
    assert out["unlinked"] == ["heritageGraph:struct-unlinked"]


def test_unlinked_entity_in_an_all_public_source_stays_public(tmp_path):
    rd = make_run(tmp_path, {}, chunk_tiers=("public", "public"))
    out = ev.resolve(rd, json.loads((rd / "01_extracted.json").read_text(encoding="utf-8")))
    assert out["restricted_distribution"] is False and out["rights"] == []


def test_validator_flags_bad_links_and_notes_missing_ones(tmp_path):
    rd = make_run(tmp_path, {"heritageGraph:nope": ["chunk-001"], "heritageGraph:struct-open": ["chunk-099"]})
    data = json.loads((rd / "01_extracted.json").read_text(encoding="utf-8"))
    errs, notes = evidence_errors(rd, data, ["structures"])
    assert any("undeclared entity 'heritageGraph:nope'" in e for e in errs)
    assert any("unknown chunk 'chunk-099'" in e for e in errs)
    assert notes and "treated as 'restricted-sacred'" in notes[0]


def test_malformed_sidecar_is_an_error_not_a_crash(tmp_path):
    rd = make_run(tmp_path)
    (rd / "01_evidence.json").write_text('{"links": [1, 2]}', encoding="utf-8")
    errs, _ = evidence_errors(rd, {"structures": []}, ["structures"])
    assert errs and "must be" in errs[0]


def test_bundle_flags_restricted_distribution(tmp_path):
    rd = make_run(tmp_path, LINKS)
    meta = package_bundle(rd, tmp_path / "b", run_id="run-ev")
    rights = json.loads((tmp_path / "b" / "rights.json").read_text(encoding="utf-8"))
    assert meta["distribution"] == "restricted" and rights["restricted_distribution"] is True
    assert {e["id"] for e in rights["entities"] if e["sensitivity"] != "public"} == {
        "heritageGraph:struct-secret", "heritageGraph:struct-unlinked"}
    nq = (tmp_path / "b" / "contribution-graph.nq").read_text(encoding="utf-8")
    assert "struct-secret" in nq                       # default: included, but flagged below
    ds = Dataset()
    ds.parse(data=nq, format="nquads")
    meta_g = ds.graph(URIRef(meta["named_graph"] + "/meta"))
    assert (URIRef(HG + "struct-secret"), DCT.accessRights, Literal("restricted-sacred")) in meta_g


def test_public_only_leaves_out_restricted_entities_and_references_to_them(tmp_path):
    rd = make_run(tmp_path, LINKS)
    meta = package_bundle(rd, tmp_path / "b", run_id="run-ev", public_only=True)
    nq = (tmp_path / "b" / "contribution-graph.nq").read_text(encoding="utf-8")
    assert "struct-secret" not in nq and "struct-unlinked" not in nq    # neither its facts nor the link to it
    assert "struct-open" in nq
    assert meta["distribution"] == "public" and meta["excluded_triples"] == 3   # secret's label, open->secret link, unlinked's label
    rights = json.loads((tmp_path / "b" / "rights.json").read_text(encoding="utf-8"))
    assert rights["public_only"] is True and not any(e["sensitivity"] != "public" for e in rights["entities"])


def test_dataset_description_is_dcat_void_and_deterministic(tmp_path):
    rd = make_run(tmp_path, {}, chunk_tiers=("public", "public"))
    m1 = package_bundle(rd, tmp_path / "b1", run_id="run-ev")
    package_bundle(rd, tmp_path / "b2", run_id="run-ev")
    nq1 = (tmp_path / "b1" / "contribution-graph.nq").read_bytes()
    assert nq1 == (tmp_path / "b2" / "contribution-graph.nq").read_bytes()     # no timestamps in the .nq
    ds = Dataset()
    ds.parse(data=nq1.decode("utf-8"), format="nquads")
    g = ds.graph(URIRef(m1["named_graph"] + "/meta"))
    me = URIRef(m1["named_graph"])
    DCAT = "http://www.w3.org/ns/dcat#Dataset"
    VOID = "http://rdfs.org/ns/void#"
    assert (me, RDF.type, URIRef(DCAT)) in g and (me, RDF.type, URIRef(VOID + "Dataset")) in g
    assert (me, DCT.title, Literal("Test set")) in g
    assert (me, DCT.license, URIRef("https://creativecommons.org/licenses/by/4.0/")) in g
    assert (me, DCT.conformsTo, URIRef(HG + "ontology/1.0.1")) in g
    assert (me, URIRef(VOID + "triples"), Literal(4)) in g
    assert (me, DCT.accessRights, Literal("public")) in g


def test_extraction_model_is_recorded_in_provenance(tmp_path):
    rd = make_run(tmp_path, {}, chunk_tiers=("public",))
    (rd / "01_extraction_provenance.json").write_text(
        json.dumps({"model_id": "claude-x", "model_version": "1", "agent": "a"}), encoding="utf-8")
    package_bundle(rd, tmp_path / "b", run_id="run-ev")
    prov = Graph().parse(str(tmp_path / "b" / "provenance.ttl"), format="turtle")
    labels = {str(o) for o in prov.objects(None, URIRef("http://www.w3.org/2000/01/rdf-schema#label"))}
    assert "claude-x 1" in labels
