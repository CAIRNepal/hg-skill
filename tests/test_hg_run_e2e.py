"""End-to-end tests for `hg run` carrying one run through diff and bundle (#50)."""
import hashlib
import json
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
STAGE_KEYS = ("stage_02_resolve", "stage_03_map", "stage_04_validate",
              "stage_05_diff", "stage_06_bundle")


def _container(slug: str, name: str) -> dict:
    return {
        "id": f"heritageGraph:batch-{slug}",
        "places": [{"id": f"heritageGraph:place-{slug}", "name": f"Place {name}"}],
        "guthis": [{"id": f"heritageGraph:guthi-{slug}", "name": f"Guthi {name}"}],
        "structures": [{
            "id": f"heritageGraph:struct-{slug}", "name": name,
            "existence_status": "Extant",
            "has_current_location": f"heritageGraph:place-{slug}",
            "managed_by_guthi": [f"heritageGraph:guthi-{slug}"],
        }],
    }


@pytest.fixture
def mirror(tmp_path):
    snap = tmp_path / "mirror.nt"
    snap.write_text(
        f'<{HG}struct-unrelated> <http://www.w3.org/2000/01/rdf-schema#label> "Unrelated Shrine" .\n',
        encoding="utf-8",
    )
    return snap


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_hg_run_carries_run_to_verified_bundle(tmp_path, mirror):
    run_dir = tmp_path / "run-a"
    ws = RunWorkspace.init(source_path="survey.pdf", run_dir=run_dir)
    ws.artifact_path(1).write_text(json.dumps(_container("alpha", "Alpha Mandir")), encoding="utf-8")

    rc = cli_main(["run", "--run-dir", str(run_dir), "--mirror", str(mirror)])
    assert rc == 0

    m = ws.load_manifest()
    for key in STAGE_KEYS:
        assert m["stages"][key]["status"] == "success", key
    assert ws.artifact_path(5).exists()
    assert ws.artifact_path(6).is_dir()

    bundle = ws.artifact_path(6)
    meta = json.loads((bundle / "bundle.json").read_text(encoding="utf-8"))
    assert meta["run_id"] == run_dir.name
    assert meta["source_path"].endswith("survey.pdf")
    for name, digest in meta["checksums"].items():
        assert _sha(bundle / name) == digest
    assert json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))["run_id"] == run_dir.name


def test_back_to_back_runs_bundle_only_their_own_graph(tmp_path, mirror, monkeypatch):
    runs = tmp_path / "runs"
    dirs = []
    for slug in ("first", "second"):
        src = tmp_path / f"{slug}.pdf"
        src.write_text("x", encoding="utf-8")
        ws = RunWorkspace.init(source_path=src, base_dir=runs)
        ws.artifact_path(1).write_text(json.dumps(_container(slug, slug.title())), encoding="utf-8")
        assert cli_main(["run", "--run-dir", str(ws.run_dir), "--mirror", str(mirror)]) == 0
        dirs.append(ws.run_dir)

    for d, mine, other in ((dirs[0], "struct-first", "struct-second"),
                           (dirs[1], "struct-second", "struct-first")):
        nq = (d / "06_contribution_bundle" / "contribution-graph.nq").read_text(encoding="utf-8")
        assert mine in nq and other not in nq


def test_raw_source_without_stage1_exits_with_clear_message(tmp_path, mirror, capsys):
    src = tmp_path / "raw.csv"
    src.write_text("name\nFoo\n", encoding="utf-8")
    run_dir = tmp_path / "run-raw"
    rc = cli_main(["run", str(src), "--run-dir", str(run_dir), "--mirror", str(mirror)])
    assert rc != 0
    assert "Stage 1 extraction required" in capsys.readouterr().err
    assert not (run_dir / "03_graph.ttl").exists()
