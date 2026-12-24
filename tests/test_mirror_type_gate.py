"""The KG mirror must never offer a wrong-type or fuzzy match as "exact": Stage 2 links automatically on
a single "exact" candidate, so "exact" has to mean same label AND compatible type."""
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for d in (REPO_ROOT / "src", REPO_ROOT / "skills" / "02_heritage-entity-resolution" / "scripts",
          REPO_ROOT / "skills" / "common"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

from hg.mirror import OxigraphMirror, _is_compatible_type  # noqa: E402
from resolve_entities import resolve_container_entities  # noqa: E402

HG = "https://w3id.org/heritagegraph/"
LABEL = "<http://www.w3.org/2000/01/rdf-schema#label>"
TYPE = "<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>"


def mirror(tmp_path, rows):
    p = tmp_path / "m.nt"
    p.write_text("".join(f'<{HG}{i}> {LABEL} "{lab}" .\n<{HG}{i}> {TYPE} <{HG}{typ}> .\n' for i, lab, typ in rows),
                 encoding="utf-8")
    return OxigraphMirror(p)


def test_same_label_wrong_type_is_not_exact(tmp_path):
    m = mirror(tmp_path, [("place-patan", "Patan", "Place")])
    cands = m.find_candidate_entities("Patan", entity_type="structure")
    assert [c["match_type"] for c in cands] == ["close"]          # a candidate for review, never an auto-link
    assert cands[0]["type_compatible"] is False


def test_same_label_right_type_is_exact(tmp_path):
    m = mirror(tmp_path, [("place-patan", "Patan", "Place")])
    cands = m.find_candidate_entities("Patan", entity_type="place")
    assert cands[0]["match_type"] == "exact" and cands[0]["type_compatible"] is True


def test_near_match_is_close_even_above_095(tmp_path):
    m = mirror(tmp_path, [("s1", "Krishna Mandir Patan Durbar", "ArchitecturalStructure")])
    cands = m.find_candidate_entities("Krishna Mandir Patan Durbar.", entity_type="structure")
    assert cands and all(c["match_type"] == "close" for c in cands)


def test_untyped_mirror_entity_stays_linkable(tmp_path):
    p = tmp_path / "m.nt"
    p.write_text(f'<{HG}x> {LABEL} "Nyatapola" .\n', encoding="utf-8")
    c = OxigraphMirror(p).find_candidate_entities("Nyatapola", entity_type="structure")
    assert c[0]["match_type"] == "exact"


def test_compatibility_compares_the_class_name_not_the_whole_iri():
    # "structure" is a substring of nothing here, but the base IRI contains "heritagegraph": a kind named
    # like part of the namespace must not match every class.
    assert _is_compatible_type(f"{HG}Place", "place")
    assert not _is_compatible_type(f"{HG}Place", "graph")
    assert not _is_compatible_type(f"{HG}Guthi", "place")
    assert _is_compatible_type(f"{HG}Temple", "structure")


def test_stage2_does_not_link_a_structure_to_a_place(tmp_path):
    m = mirror(tmp_path, [("place-patan", "Patan", "Place")])
    data = {"structures": [{"id": "heritageGraph:s-1", "name": "Patan"}]}
    out = resolve_container_entities(data, gazetteers_dir=None, query_network=False, mirror=m)
    res = data["structures"][0]["resolution"]
    assert res["status"] == "ambiguous" and res["uri"] != f"{HG}place-patan"
    assert out["counts"]["linked"] == 0
    assert any(c["uri"] == f"{HG}place-patan" for c in out["review_queue"][0]["candidates"])


def test_mirror_reads_a_legacy_namespace_snapshot_under_the_current_namespace(tmp_path):
    """Snapshots published before ontology 2.0.0 use the cair-nepal.org namespace; the mirror must still match."""
    from hg.mirror import HG_BASE_URI, HG_LEGACY_BASE_URI, OxigraphMirror

    snap = tmp_path / "legacy.nt"
    snap.write_text(
        f'<{HG_LEGACY_BASE_URI}struct-nyatapola> <http://www.w3.org/2000/01/rdf-schema#label> "Nyatapola" .\n',
        encoding="utf-8",
    )
    mirror = OxigraphMirror(snap)
    assert mirror.check_exact_uri(HG_BASE_URI + "struct-nyatapola")
    assert not mirror.check_exact_uri(HG_LEGACY_BASE_URI + "struct-nyatapola")


def test_namespace_rewriter_handles_a_match_split_across_chunks():
    import io

    from hg.mirror import HG_BASE_URI, HG_LEGACY_BASE_URI, _NamespaceRewriter

    data = (f"<{HG_LEGACY_BASE_URI}a> <http://x/p> <{HG_LEGACY_BASE_URI}b> .\n" * 3).encode()
    for chunk in (1, 2, 7, len(HG_LEGACY_BASE_URI) - 1, len(HG_LEGACY_BASE_URI), 64):
        reader = _NamespaceRewriter(io.BytesIO(data))
        reader._CHUNK = chunk
        out = b""
        while piece := reader.read(3):
            out += piece
        assert out == data.replace(HG_LEGACY_BASE_URI.encode(), HG_BASE_URI.encode()), chunk
        assert reader.replaced == 6
