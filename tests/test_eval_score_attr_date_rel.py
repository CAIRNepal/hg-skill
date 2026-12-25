"""hg eval score: attribute accuracy, date scoring and relation P/R/F1 (issue #66). Seam: `hg eval score`."""
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from hg.cli import main  # noqa: E402

FIXTURE = REPO_ROOT / "eval" / "fixtures" / "tiny_benchmark"


@pytest.fixture(scope="module")
def metrics(tmp_path_factory):
    out = tmp_path_factory.mktemp("m") / "metrics.json"
    assert main(["eval", "score", "--gold", str(FIXTURE), "--system", str(FIXTURE), "--out", str(out)]) == 0
    return json.loads(out.read_text(encoding="utf-8"))


def approx(x):
    return pytest.approx(x, abs=1e-4)


def test_all_three_families_reported_per_document(metrics):
    for doc in metrics["documents"].values():
        for fam in ("attribute", "date", "relation"):
            assert fam in doc


def test_attribute_accuracy_micro(metrics):
    a = metrics["attribute"]["micro"]
    # gold attributes on aligned entities: 3 (doc-001) + 2 (doc-002) + 3 (doc-003); only the partial name is wrong
    assert (a["correct"], a["total"]) == (6, 8)  # ontology 2.0.0: doc-003's predicted structure carries no existence_status (an Extant structure must have a current location, and this fixture uses the wrong slot on purpose)
    assert a["accuracy"] == approx(6 / 8)


def test_attribute_accuracy_per_document(metrics):
    d = metrics["documents"]
    assert d["doc-001"]["attribute"]["accuracy"] == approx(2 / 3)
    assert d["doc-002"]["attribute"]["accuracy"] == approx(1.0)


def test_not_stated_slot_with_value_is_hallucination(metrics):
    d = metrics["documents"]
    h1 = d["doc-001"]["attribute"]["hallucinated"]
    assert [(h["entity"], h["slot"]) for h in h1] == [("heritageGraph:struct-krishna-mandir", "has_architectural_style")]
    assert metrics["attribute"]["micro"]["hallucinated"] == 2


def test_date_verbatim_and_bounds(metrics):
    dt = metrics["documents"]["doc-001"]["date"]
    assert dt["gold_dates"] == 1
    assert dt["verbatim_correct"] == 1
    assert (dt["bounds_exact_correct"], dt["bounds_total"]) == (1, 2)
    assert dt["overlap_mean"] == approx(0.25)    # gold [1702,1703) vs predicted [1702,1706)


def test_invented_bounds_counted_separately(metrics):
    assert metrics["documents"]["doc-003"]["date"]["invented_bounds"] == 2
    assert metrics["documents"]["doc-001"]["date"]["invented_bounds"] == 0
    assert metrics["date"]["micro"]["invented_bounds"] == 2
    assert metrics["date"]["micro"]["verbatim_accuracy"] == approx(1.0)


def test_relation_prf(metrics):
    d = metrics["documents"]
    assert (d["doc-001"]["relation"]["tp"], d["doc-001"]["relation"]["fp"], d["doc-001"]["relation"]["fn"]) == (1, 0, 0)
    assert (d["doc-002"]["relation"]["tp"], d["doc-002"]["relation"]["fn"]) == (0, 1)
    # wrong slot name on aligned head and tail: one FP and one FN
    assert (d["doc-003"]["relation"]["fp"], d["doc-003"]["relation"]["fn"]) == (1, 1)
    mi = metrics["relation"]["micro"]
    assert (mi["tp"], mi["fp"], mi["fn"]) == (1, 1, 2)
    assert mi["precision"] == approx(0.5)
    assert mi["recall"] == approx(1 / 3)


SPAN = {"page_number": 1, "paragraph_span": [1, 1]}
EQ_GOLD = {
    "id": "heritageGraph:batch-eq",
    "places": [{"id": "heritageGraph:place-patan", "name": "Patan", "evidence_span": SPAN}],
    "structures": [{"id": "heritageGraph:struct-km", "name": "Krishna Mandir", "existence_status": "Extant",
                    "has_architectural_style": "Shikhara", "has_current_location": "heritageGraph:place-patan",
                    "evidence_span": SPAN}],
    "historical_events": [{"id": "heritageGraph:ev-cons", "name": "Consecration of Krishna Mandir",
                           "took_place_at": "heritageGraph:place-patan",
                           "architectural_structures": "heritageGraph:struct-km",
                           "has_timespan": "heritageGraph:ts-cons", "evidence_span": SPAN}],
    "time_spans": [{"id": "heritageGraph:ts-cons", "date_earliest": "1637-01-01T00:00:00",
                    "date_latest": "1637-12-31T23:59:59"}],
}
EQ_PRED = {   # different ids; wrong style; one relation on the wrong slot; latest bound off by a year
    "id": "heritageGraph:batch-eq-pred",
    "places": [{"id": "heritageGraph:p1", "name": "Patan", "evidence_span": SPAN}],
    "structures": [{"id": "heritageGraph:s1", "name": "Krishna Mandir", "existence_status": "Extant",
                    "has_architectural_style": "Pagoda", "has_current_location": "heritageGraph:p1",
                    "evidence_span": SPAN}],
    "historical_events": [{"id": "heritageGraph:e1", "name": "Consecration of Krishna Mandir",
                           "used": "heritageGraph:p1", "architectural_structures": "heritageGraph:s1",
                           "has_timespan": "heritageGraph:t1", "evidence_span": SPAN}],
    "time_spans": [{"id": "heritageGraph:t1", "date_earliest": "1637-01-01T00:00:00",
                    "date_latest": "1638-12-31T23:59:59"}],
}


def test_container_json_and_its_mapped_turtle_score_the_same(tmp_path):
    """Attribute, relation and date scores must not depend on whether a prediction arrives as Container JSON or as
    the Turtle the Stage 3 mapper makes of it (records are rebuilt from the graph by inverting the mapping)."""
    import yaml
    sys.path.insert(0, str(REPO_ROOT / "skills" / "03_heritage-rdf-mapper" / "scripts"))
    from map_to_rdf import Mapper

    bench = tmp_path / "bench" / "doc-eq"
    bench.mkdir(parents=True)
    (bench / "gold.json").write_text(json.dumps(EQ_GOLD), encoding="utf-8")
    ents = ["heritageGraph:place-patan", "heritageGraph:struct-km", "heritageGraph:ev-cons"]
    (bench / "sidecar.json").write_text(json.dumps({"doc_id": "doc-eq", "entities": {
        e: {"identity": {"nil": True, "cluster_id": e}} for e in ents}}), encoding="utf-8")
    js = tmp_path / "pred.json"
    js.write_text(json.dumps(EQ_PRED), encoding="utf-8")
    mapping = yaml.safe_load((REPO_ROOT / "skills" / "03_heritage-rdf-mapper" / "assets" / "mappings"
                              / "heritagegraph.yaml").read_text(encoding="utf-8"))
    m = Mapper(mapping, "https://example.org/heritage/")
    m.map_container(EQ_PRED)
    ttl = tmp_path / "pred.ttl"
    m.g.serialize(destination=str(ttl), format="turtle")

    def run(system, name):
        out = tmp_path / name
        assert main(["eval", "score", "--gold", str(bench), "--system", str(system), "--out", str(out)]) == 0
        return json.loads(out.read_text(encoding="utf-8"))

    a, b = run(js, "json.json"), run(ttl, "ttl.json")
    for fam in ("attribute", "relation", "date"):
        assert a[fam] == b[fam], fam
    assert (a["attribute"]["micro"]["correct"], a["attribute"]["micro"]["total"]) == (4, 5)   # names x3, status; style wrong
    rel = a["relation"]["micro"]
    assert (rel["tp"], rel["fp"], rel["fn"]) == (2, 1, 1)        # took_place_at emitted on the wrong slot (`used`)
    d = a["date"]["micro"]
    assert (d["gold_dates"], d["bounds_exact_correct"], d["bounds_total"]) == (1, 1, 2)
