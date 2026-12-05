"""Stage 2 owns entity identity: reuse-before-mint, real `ambiguous` status, homonym guard,
visible lookup failures and curated-link provenance."""
import csv
import sys
from pathlib import Path

import yaml
from rdflib import Graph, Namespace, URIRef
from rdflib.namespace import SKOS

REPO_ROOT = Path(__file__).resolve().parents[1]
for d in (REPO_ROOT / "skills" / "02_heritage-entity-resolution" / "scripts",
          REPO_ROOT / "skills" / "03_heritage-rdf-mapper" / "scripts",
          REPO_ROOT / "skills" / "common", REPO_ROOT / "src"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

import resolve_entities as re_mod  # noqa: E402
from resolve_entities import (  # noqa: E402
    adopt_canonical_ids, append_to_curated_gazetteer, fetch_candidates, gazetteer_decision,
    resolve_container_entities,
)
from hg.mirror import OxigraphMirror  # noqa: E402

BASE = "https://cair-nepal.org/heritagegraph/"
HG = Namespace(BASE)
MAPPING = REPO_ROOT / "skills" / "03_heritage-rdf-mapper" / "assets" / "mappings" / "heritagegraph.yaml"


def _snapshot(tmp_path):
    p = tmp_path / "snap.nt"
    p.write_text(
        f'<{BASE}struct-nyatapola> <http://www.w3.org/2000/01/rdf-schema#label> "Nyatapola Temple" .\n'
        f'<{BASE}struct-balkumari-patan> <http://www.w3.org/2000/01/rdf-schema#label> "Balkumari Temple" .\n'
        f'<{BASE}struct-balkumari-thimi> <http://www.w3.org/2000/01/rdf-schema#label> "Balkumari Temple" .\n',
        encoding="utf-8",
    )
    return p


def test_mirror_hit_reuses_canonical_iri_and_rewrites_references(tmp_path):
    data = {
        "id": "heritageGraph:batch-x",
        "structures": [{"id": "heritageGraph:struct-tmp-1", "name": "Nyatapola Temple",
                        "has_current_location": "heritageGraph:place-taumadhi"}],
        "places": [{"id": "heritageGraph:place-taumadhi", "name": "Taumadhi Square",
                    "contains_structure": ["heritageGraph:struct-tmp-1"]}],
    }
    mirror = OxigraphMirror(_snapshot(tmp_path))
    out = resolve_container_entities(data, gazetteers_dir=None, query_network=False, mirror=mirror)
    renames = adopt_canonical_ids(out["data"], BASE)

    canonical = f"{BASE}struct-nyatapola"
    struct = out["data"]["structures"][0]
    assert renames == {"heritageGraph:struct-tmp-1": canonical}
    assert struct["id"] == canonical
    assert struct["resolution"]["original_id"] == "heritageGraph:struct-tmp-1"
    assert out["data"]["places"][0]["contains_structure"] == [canonical]

    # The mapper then writes facts about the existing entity, not a new twin linked by exactMatch.
    from map_to_rdf import Mapper
    mapper = Mapper(yaml.safe_load(MAPPING.read_text(encoding="utf-8")), BASE)
    mapper.map_container(out["data"])
    g: Graph = mapper.g
    assert (URIRef(canonical), None, None) in g
    assert (HG["struct-tmp-1"], None, None) not in g
    assert not list(g.triples((None, SKOS.exactMatch, None)))


def test_external_link_never_replaces_id():
    data = {"structures": [{"id": "heritageGraph:s1", "name": "X",
                            "resolution": {"status": "linked", "uri": "http://www.wikidata.org/entity/Q1"}}]}
    assert adopt_canonical_ids(data, BASE) == {}
    assert data["structures"][0]["id"] == "heritageGraph:s1"


def test_several_mirror_candidates_are_ambiguous(tmp_path):
    data = {"structures": [{"id": "heritageGraph:s-b", "name": "Balkumari Temple"}]}
    mirror = OxigraphMirror(_snapshot(tmp_path))
    out = resolve_container_entities(data, gazetteers_dir=None, query_network=False, mirror=mirror)
    res = data["structures"][0]["resolution"]
    assert res["status"] == "ambiguous"
    assert res["confidence"] is None and res["confidence_basis"] == "none"
    assert out["counts"]["ambiguous"] == 1
    assert out["review_queue"][0]["status"] == "ambiguous"


def test_gazetteer_homonym_guard():
    row = {"uri": "https://example.org/narayan-1", "kind": "structure", "context": "Hadigaun, Kathmandu",
           "gazetteer": "monuments.csv"}
    # Same name, context shares only generic words -> not auto-linked.
    assert gazetteer_decision([row], "structure", "Temple in Kathmandu")["hit"] is None
    # A distinguishing context word agrees -> linked.
    assert gazetteer_decision([row], "structure", "Narayan temple in Hadigaun")["hit"] is row
    # Kind mismatch or missing kind -> never auto-linked.
    assert gazetteer_decision([{**row, "kind": ""}], "structure", "Hadigaun")["hit"] is None
    # Places are not homonym-prone in this rule set: a unique same-kind row suffices.
    place = {**row, "kind": "place", "context": ""}
    assert gazetteer_decision([place], "place", "")["hit"] is place
    # A human-curated row links even without context.
    curated = {**row, "gazetteer": "curated-links.csv"}
    assert gazetteer_decision([curated, row], "structure", "")["hit"] is curated


def test_lookup_failures_are_reported(monkeypatch):
    import types
    boom = types.ModuleType("lookup_wikidata")

    def query_wikidata(*a, **k):
        raise TimeoutError("timed out")

    boom.query_wikidata = query_wikidata
    monkeypatch.setitem(sys.modules, "lookup_wikidata", boom)
    for name, fn in (("lookup_getty", "query_getty"), ("lookup_lux", "query_lux")):
        m = types.ModuleType(name)
        setattr(m, fn, lambda *a, **k: [])
        monkeypatch.setitem(sys.modules, name, m)
    errors = []
    assert fetch_candidates("X", "structure", query_network=True, errors=errors) == []
    assert errors == [{"source": "wikidata", "error": "TimeoutError: timed out"}]


def test_curated_links_carry_provenance_and_upgrade_old_header(tmp_path):
    path = tmp_path / "curated-links.csv"
    path.write_text("uri,label,alt_labels,kind,context,match_type\n"
                    "https://e.org/a,A,,place,,exact\n", encoding="utf-8")
    append_to_curated_gazetteer(path, "https://e.org/b", "B", "place", curator="nabin", source_run="run-1")
    append_to_curated_gazetteer(path, "https://e.org/c", "C", "place", curator="nabin")
    rows = list(csv.DictReader(path.open(encoding="utf-8", newline="")))
    assert [r["label"] for r in rows] == ["A", "B", "C"]
    assert rows[1]["curator"] == "nabin" and rows[1]["source_run"] == "run-1"
    assert rows[1]["mapping_justification"] == "semapv:ManualMappingCuration"
    assert rows[1]["curated_at"].endswith("Z")
    assert set(re_mod.CURATED_COLUMNS) <= set(rows[0].keys())
