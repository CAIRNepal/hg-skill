"""Atomic writes for Stage Artifacts and bundle files (ticket #48, spec #45)."""
import subprocess
import sys
from pathlib import Path

import pytest

COMMON = Path(__file__).resolve().parents[1] / "skills" / "common"
sys.path.insert(0, str(COMMON))

from run_workspace import RunWorkspace, atomic_write, atomic_write_text  # noqa: E402


@pytest.fixture
def sample_file(tmp_path):
    p = tmp_path / "sample_doc.pdf"
    p.write_bytes(b"%PDF-1.4 test heritage content")
    return p


def test_manifest_save_failure_keeps_previous_and_leaves_no_temp(sample_file, tmp_path):
    ws = RunWorkspace.init(sample_file, run_dir=tmp_path / "run")
    before = ws.manifest_path.read_bytes()
    bad = ws.load_manifest()
    bad["unserializable"] = {"ok": 1, "boom": object()}  # json raises mid-write
    with pytest.raises(TypeError):
        ws.save_manifest(bad)
    assert ws.manifest_path.read_bytes() == before
    assert sorted(p.name for p in ws.run_dir.iterdir()) == ["manifest.json"]


def test_atomic_write_failure_keeps_previous_file(tmp_path):
    target = tmp_path / "01_extracted.json"
    atomic_write_text(target, "complete")

    def writer(f):
        f.write("trunc")
        raise RuntimeError("killed mid-write")

    with pytest.raises(RuntimeError):
        atomic_write(target, writer)
    assert target.read_text(encoding="utf-8") == "complete"
    assert [p.name for p in tmp_path.iterdir()] == ["01_extracted.json"]


def test_atomic_write_failure_without_previous_leaves_no_file(tmp_path):
    def writer(f):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        atomic_write(tmp_path / "new.json", writer)
    assert list(tmp_path.iterdir()) == []


def test_temp_names_do_not_collide_across_processes(tmp_path):
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]);"
        "from run_workspace import atomic_write;"
        "atomic_write(sys.argv[2], lambda f: print(f.name))"
    )
    names = [
        subprocess.run(
            [sys.executable, "-c", code, str(COMMON), str(tmp_path / "manifest.json")],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        for _ in range(2)
    ]
    assert names[0] != names[1]
    assert all(Path(n).parent == tmp_path for n in names)
    assert all(Path(n).name != "manifest.tmp" for n in names)
