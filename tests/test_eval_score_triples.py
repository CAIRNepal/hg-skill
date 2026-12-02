"""hg eval score: triple P/R/F1, class/property accuracy and the validity-correctness gap (issue #65).
Seam: the `hg eval score` command on eval/fixtures/tiny_benchmark.

Expected numbers are derived by hand from the fixture (see known_errors.json), not from the scorer:
doc-001 invents Kathmandu and has a partial structure label; doc-002 types the festival as a structure and
misses Bhimsen Temple; doc-003 is correct. All three graphs conform to SHACL.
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
    assert prf_tuple(t["with_types"]["micro"]) == (16, 2, 3)
    assert t["with_types"]["micro"]["precision"] == approx(16 / 18)
    assert t["with_types"]["micro"]["recall"] == approx(16 / 19)
    assert prf_tuple(t["without_types"]["micro"]) == (10, 1, 2)
    docs = metrics["documents"]
    assert prf_tuple(docs["doc-001"]["triples"]["with_types"]) == (5, 1, 2)
    assert prf_tuple(docs["doc-002"]["triples"]["with_types"]) == (5, 1, 1)
    assert prf_tuple(docs["doc-002"]["triples"]["without_types"]) == (3, 0, 0)   # only the type was wrong
    assert prf_tuple(docs["doc-003"]["triples"]["with_types"]) == (6, 0, 0)      # different URIs, same content


def test_class_accuracy_counts_wrong_collection_entities(metrics):
    c = metrics["triples"]["class_accuracy"]
    assert (c["aligned"], c["exact"], c["superclass"]) == (7, 6, 0)
    assert c["accuracy"] == approx(6 / 7)
    rows = metrics["documents"]["doc-002"]["triples"]["class_accuracy"]["rows"]
    assert [r["verdict"] for r in rows].count("wrong") == 1


def test_property_accuracy(metrics):
    p = metrics["triples"]["property_accuracy"]
    assert (p["pairs"], p["correct"]) == (2, 2)


def test_structural_validity(metrics):
    v = metrics["triples"]["validity"]
    assert v["conformance_rate"] == 1.0
    assert v["violations_per_100_triples"] == 0.0
    assert metrics["documents"]["doc-001"]["triples"]["validity"]["shapes_matched"] == 2


def test_gap_detects_shacl_valid_but_wrong_graphs(metrics):
    g = metrics["triples"]["gap"]
    assert g["conformant_documents"] == 3
    assert g["share_conformant_graphs_with_error"] == approx(2 / 3)
    assert g["conformant_triples"] == 20
    assert g["conformant_wrong_or_unsupported_triples"] == 4
    assert g["share_conformant_triples_wrong"] == approx(0.2)
    d1 = metrics["documents"]["doc-001"]["triples"]["gap"]
    assert (d1["wrong_triples"], d1["unsupported_triples"]) == (1, 2)   # partial label; invented Kathmandu
    d2 = metrics["documents"]["doc-002"]["triples"]["gap"]
    assert (d2["wrong_triples"], d2["unsupported_triples"]) == (1, 0)   # wrong class
    assert metrics["documents"]["doc-003"]["triples"]["gap"]["has_error"] is False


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
    assert prf_tuple(d1["with_types"]) == (6, 0, 1)
    assert d1["gap"]["wrong_triples"] == 0


def test_non_conformant_graph_is_excluded_from_the_gap(tmp_path):
    sysdir = tmp_path / "sys"
    shutil.copytree(FIXTURE, sysdir)
    p = sysdir / "doc-003" / "predicted.json"
    p.write_text(p.read_text(encoding="utf-8").replace(
        '"has_current_location": "heritageGraph:place-kathmandu"',
        '"has_current_location": "heritageGraph:struct-pashupati-ghat"'), encoding="utf-8")   # a structure is not a place
    m = score(tmp_path, system=sysdir)
    assert m["documents"]["doc-003"]["triples"]["validity"]["conformant"] is False
    assert m["triples"]["validity"]["conformance_rate"] == approx(2 / 3)
    assert m["triples"]["gap"]["conformant_documents"] == 2


def test_missing_system_document_is_non_conformant_and_all_missed(tmp_path):
    sysdir = tmp_path / "sys"
    shutil.copytree(FIXTURE, sysdir)
    shutil.rmtree(sysdir / "doc-003")
    d3 = score(tmp_path, system=sysdir)["documents"]["doc-003"]["triples"]
    assert d3["validity"]["conformant"] is False
    assert prf_tuple(d3["with_types"]) == (0, 0, 0)
