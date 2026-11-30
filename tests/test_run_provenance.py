"""Run-level provenance hashes in the Run Manifest (#53), asserted through `hg run`."""
import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
for d in (REPO_ROOT / "src", REPO_ROOT / "skills" / "common"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

from hg.cli import main as cli_main
from run_workspace import RunWorkspace

HG = "https://cair-nepal.org/heritagegraph/"
GAZ_DIR = REPO_ROOT / "skills" / "02_heritage-entity-resolution" / "assets" / "gazetteers"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def completed_run(tmp_path):
    mirror = tmp_path / "mirror.nt"
    mirror.write_text(
        f'<{HG}struct-unrelated> <http://www.w3.org/2000/01/rdf-schema#label> "Unrelated" .\n',
        encoding="utf-8",
    )
    run_dir = tmp_path / "run"
    ws = RunWorkspace.init(source_path="survey.pdf", run_dir=run_dir)
    ws.artifact_path(1).write_text(json.dumps({
        "id": "heritageGraph:batch-a",
        "places": [{"id": "heritageGraph:place-a", "name": "Place A"}],
        "guthis": [{"id": "heritageGraph:guthi-a", "name": "Guthi A"}],
        "structures": [{
            "id": "heritageGraph:struct-a", "name": "A Mandir", "existence_status": "Extant",
            "has_current_location": "heritageGraph:place-a",
            "managed_by_guthi": ["heritageGraph:guthi-a"],
        }],
    }), encoding="utf-8")
    assert cli_main(["run", "--run-dir", str(run_dir), "--mirror", str(mirror)]) == 0
    return ws.load_manifest(), mirror


def test_manifest_records_mapping_shapes_and_gazetteer_hashes(completed_run):
    m, _ = completed_run
    prov = m["provenance"]
    mapping = REPO_ROOT / "skills" / "03_heritage-rdf-mapper" / "assets" / "mappings" / "heritagegraph.yaml"
    assert prov["mapping"]["sha256"] == _sha(mapping)
    assert prov["shapes"]["sha256"] == _sha(REPO_ROOT / "schemas" / "HeritageGraph.shacl.ttl")
    expected = {f.name: _sha(f) for f in GAZ_DIR.glob("*.csv")}
    assert expected
    assert {Path(g["path"]).name: g["sha256"] for g in prov["gazetteers"]} == expected
    for ref in (prov["mapping"], prov["shapes"], *prov["gazetteers"]):
        assert not Path(ref["path"]).is_absolute()


def test_manifest_records_mirror_sha_and_verification(completed_run):
    m, mirror = completed_run
    assert m["mirror"]["sha256"] == _sha(mirror)
    assert m["mirror"]["verification"] == "unverified"
    assert not Path(m["mirror"]["path"]).is_absolute()


def test_manifest_records_dirty_flag_and_schema_version_from_linkml(completed_run):
    m, _ = completed_run
    env = m["environment"]
    assert isinstance(env["git_dirty"], bool)
    text = (REPO_ROOT / "schemas" / "HeritageGraph.yaml").read_text(encoding="utf-8")
    declared = re.search(r"^version:\s*(\S+)", text, re.M).group(1)
    assert env["schema_version"] == declared


def test_cache_resolved_mirror_is_recorded_as_verified(tmp_path):
    snap_bytes = f'<{HG}struct-unrelated> <http://www.w3.org/2000/01/rdf-schema#label> "Unrelated" .\n'.encode()
    snaps = tmp_path / "cache" / "snapshots"
    snaps.mkdir(parents=True)
    (snaps / "kg.nt").write_bytes(snap_bytes)
    (snaps / "latest-manifest.json").write_text(json.dumps({
        "timestamp": "2026-11-01T00:00:00Z", "entity_count": 1,
        "checksum": f"sha256:{hashlib.sha256(snap_bytes).hexdigest()}", "snapshot_file": "kg.nt",
    }), encoding="utf-8")
    run_dir = tmp_path / "run"
    ws = RunWorkspace.init(source_path="survey.pdf", run_dir=run_dir)
    ws.artifact_path(1).write_text(json.dumps({
        "id": "heritageGraph:batch-b",
        "places": [{"id": "heritageGraph:place-b", "name": "Place B"}],
        "guthis": [{"id": "heritageGraph:guthi-b", "name": "Guthi B"}],
        "structures": [{
            "id": "heritageGraph:struct-b", "name": "B Mandir", "existence_status": "Extant",
            "has_current_location": "heritageGraph:place-b",
            "managed_by_guthi": ["heritageGraph:guthi-b"],
        }],
    }), encoding="utf-8")
    assert cli_main(["run", "--run-dir", str(run_dir), "--cache-dir", str(tmp_path / "cache")]) == 0
    mirror = ws.load_manifest()["mirror"]
    assert mirror["verification"] == "verified"
    assert mirror["sha256"] == hashlib.sha256(snap_bytes).hexdigest()
