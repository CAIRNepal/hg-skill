"""Gold benchmark format and loader (issue #62). Seam: eval.gold public API."""
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from eval.gold import GoldError, build_reference_graph, load_benchmark, load_gold  # noqa: E402

FIXTURE = REPO_ROOT / "eval" / "fixtures" / "tiny_benchmark"


@pytest.fixture
def doc(tmp_path):
    dst = tmp_path / "doc-001"
    shutil.copytree(FIXTURE / "doc-001", dst)
    return dst


def _edit(path, fn):
    data = json.loads(path.read_text(encoding="utf-8"))
    fn(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_loads_tiny_benchmark_with_identity_and_flags():
    docs = load_benchmark(FIXTURE)
    assert [d.doc_id for d in docs] == ["doc-001", "doc-002", "doc-003"]
    d1 = docs[0]
    assert len(d1.entities) == 2
    km = d1.entity("heritageGraph:struct-krishna-mandir")
    assert km.collection == "structures"
    assert km.label == "Krishna Mandir"
    assert km.kg_uri == "https://example.org/heritage/struct-krishna-mandir"
    assert km.cluster_id == "cl-krishna-mandir"
    assert km.acceptable_alternatives == {"name": ["Krishna Temple"]}
    assert km.not_stated == ["has_architectural_style"]
    assert d1.entity("heritageGraph:place-patan").is_nil
    d2 = docs[1]
    assert d2.entity("heritageGraph:place-kathmandu").external_id == "wikidata:Q3037"
    assert d2.entity("heritageGraph:fest-indra-jatra").optional is True
    amb = d2.entity("heritageGraph:struct-bhimsen-temple").ambiguous
    assert amb["category"] == "identity"


def test_sidecar_entity_missing_from_container_is_reported(doc):
    _edit(doc / "sidecar.json", lambda d: d["entities"].update({"heritageGraph:ghost": {"identity": {"nil": True}}}))
    with pytest.raises(GoldError) as e:
        load_gold(doc)
    assert "heritageGraph:ghost" in str(e.value)
    assert "sidecar" in str(e.value)


def test_container_entity_without_identity_is_reported(doc):
    _edit(doc / "sidecar.json", lambda d: d["entities"].pop("heritageGraph:place-patan"))
    with pytest.raises(GoldError) as e:
        load_gold(doc)
    assert "heritageGraph:place-patan" in str(e.value)


def test_identity_must_be_exactly_one_of_kg_uri_external_id_nil(doc):
    _edit(doc / "sidecar.json", lambda d: d["entities"]["heritageGraph:place-patan"]["identity"].update(
        {"kg_uri": "https://example.org/x"}))
    with pytest.raises(GoldError) as e:
        load_gold(doc)
    assert "exactly one" in str(e.value)


def test_bad_ambiguity_category_and_unknown_keys_reported_together(doc):
    def mutate(d):
        ent = d["entities"]["heritageGraph:place-patan"]
        ent["ambiguous"] = {"category": "vibes"}
        ent["colour"] = "red"
    _edit(doc / "sidecar.json", mutate)
    with pytest.raises(GoldError) as e:
        load_gold(doc)
    msg = str(e.value)
    assert "vibes" in msg and "colour" in msg


def test_entity_without_evidence_span_is_reported(doc):
    _edit(doc / "gold.json", lambda d: d["places"][0].pop("evidence_span"))
    with pytest.raises(GoldError) as e:
        load_gold(doc)
    assert "evidence_span" in str(e.value)


def test_malformed_json_is_a_clear_error(doc):
    (doc / "gold.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(GoldError) as e:
        load_gold(doc)
    assert "gold.json" in str(e.value)


def test_reference_graph_is_generated_conformant_and_non_vacuous(tmp_path):
    d1 = load_gold(FIXTURE / "doc-001")
    ref = build_reference_graph(d1, tmp_path / "ref.ttl")
    assert ref.path.exists()
    assert ref.conforms is True and ref.vacuous is False
    assert ref.triples > 0 and ref.shapes_matched > 0


def test_reference_graph_failing_shacl_raises_with_violations(doc, tmp_path):
    _edit(doc / "gold.json", lambda d: d["structures"][0].update({"has_current_location": "heritageGraph:struct-krishna-mandir"}))
    d = load_gold(doc)
    with pytest.raises(GoldError) as e:
        build_reference_graph(d, tmp_path / "ref.ttl")
    assert "SHACL" in str(e.value)


def test_every_fixture_document_builds_a_conformant_reference_graph(tmp_path):
    for d in load_benchmark(FIXTURE):
        ref = build_reference_graph(d, tmp_path / f"{d.doc_id}.ttl")
        assert ref.conforms and not ref.vacuous


def test_fixture_documents_known_errors_and_format():
    assert (REPO_ROOT / "eval" / "GOLD_FORMAT.md").exists()
    for d in ("doc-001", "doc-002", "doc-003"):
        ke = json.loads((FIXTURE / d / "known_errors.json").read_text(encoding="utf-8"))
        assert ke["errors"] and (FIXTURE / d / ke["predicted"]).exists()


def test_eval_package_is_declared_for_packaging():
    tomllib = pytest.importorskip("tomllib")
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "eval" in data["tool"]["setuptools"]["packages"]


def test_production_events_are_a_core_collection():
    from eval.gold import CORE_COLLECTIONS
    from eval.system import _class_to_collection
    assert "production_events" in CORE_COLLECTIONS                       # the plan's core list (section 5.4)
    assert "production_events" in _class_to_collection().values()        # so Turtle outputs read them back too
