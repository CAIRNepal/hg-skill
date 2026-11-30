"""Refuse re-initialising a run; archive on --force; locked manifest updates (#52, spec #45)."""
import json
import sys
import threading
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
for d in (REPO_ROOT / "src", REPO_ROOT / "skills" / "common"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

from hg.cli import main as cli_main
from run_workspace import RunExistsError, RunWorkspace


@pytest.fixture
def src(tmp_path):
    p = tmp_path / "survey.pdf"
    p.write_bytes(b"%PDF-1.4 x")
    return p


def test_init_on_existing_manifest_raises_and_leaves_it_untouched(src, tmp_path):
    ws = RunWorkspace.init(src, run_dir=tmp_path / "run")
    with ws.stage(0, "ingest"):
        pass
    before = ws.manifest_path.read_bytes()
    with pytest.raises(RunExistsError):
        RunWorkspace.init(src, run_dir=tmp_path / "run")
    assert ws.manifest_path.read_bytes() == before


def test_force_archives_previous_manifest_and_starts_fresh(src, tmp_path):
    ws = RunWorkspace.init(src, run_dir=tmp_path / "run")
    with ws.stage(0, "ingest"):
        pass
    old = ws.load_manifest()
    ws2 = RunWorkspace.init(src, run_dir=tmp_path / "run", force=True)
    assert ws2.load_manifest()["stages"] == {}
    archives = list((ws2.run_dir / "archive").glob("manifest.*.json"))
    assert len(archives) == 1
    assert json.loads(archives[0].read_text(encoding="utf-8")) == old
    # a second forced re-init keeps both histories
    RunWorkspace.init(src, run_dir=tmp_path / "run", force=True)
    assert len(list((ws2.run_dir / "archive").glob("manifest.*.json"))) == 2


def test_force_on_fresh_directory_is_harmless(src, tmp_path):
    ws = RunWorkspace.init(src, run_dir=tmp_path / "run", force=True)
    assert ws.manifest_path.exists()
    assert not (ws.run_dir / "archive").exists()


def test_concurrent_auto_inits_get_distinct_directories(src, tmp_path):
    runs = tmp_path / "runs"
    out, errs = [], []

    def go():
        try:
            out.append(RunWorkspace.init(src, base_dir=runs).run_dir)
        except Exception as e:  # pragma: no cover
            errs.append(e)

    ts = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs
    assert len(set(out)) == 8
    for d in out:
        assert json.loads((d / "manifest.json").read_text(encoding="utf-8"))["run_id"] == d.name


def test_concurrent_explicit_inits_one_wins_rest_refuse(src, tmp_path):
    target = tmp_path / "shared"
    wins, refused = [], []

    def go():
        try:
            wins.append(RunWorkspace.init(src, run_dir=target))
        except RunExistsError as e:
            refused.append(e)

    ts = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(wins) == 1 and len(refused) == 7


def test_concurrent_stage_updates_are_serialized(src, tmp_path):
    ws = RunWorkspace.init(src, run_dir=tmp_path / "run")
    n = 12

    def go(i):
        w = RunWorkspace.find(ws.run_dir)
        with w.stage(i % 7, f"s{i}"):
            pass

    ts = [threading.Thread(target=go, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    stages = ws.load_manifest()["stages"]
    assert len(stages) == n
    assert all(s["status"] == "success" for s in stages.values())
    assert not (ws.run_dir / "manifest.json.lock").exists()


def test_stale_lock_from_dead_run_is_broken(src, tmp_path, monkeypatch):
    ws = RunWorkspace.init(src, run_dir=tmp_path / "run")
    lock = ws.run_dir / "manifest.json.lock"
    lock.write_text("999999", encoding="utf-8")
    import os, time
    old = time.time() - 3600
    os.utime(lock, (old, old))
    with ws.stage(0, "ingest"):
        pass
    assert ws.load_manifest()["stages"]["stage_00_ingest"]["status"] == "success"


def _csv(tmp_path):
    p = tmp_path / "m.csv"
    p.write_text("id,name\n1,Nyatapola\n", encoding="utf-8")
    return p


def test_hg_run_without_force_keeps_existing_history(tmp_path, capsys):
    run_dir = tmp_path / "run"
    ws = RunWorkspace.init(_csv(tmp_path), run_dir=run_dir)
    with ws.stage(0, "ingest"):
        pass
    before = ws.manifest_path.read_bytes()
    cli_main(["run", str(_csv(tmp_path)), "--run-dir", str(run_dir), "--mirror", str(tmp_path / "none.nt")])
    m = ws.load_manifest()
    assert "stage_00_ingest" in m["stages"]
    assert not (run_dir / "archive").exists()


def test_hg_run_force_archives_prior_history(tmp_path):
    run_dir = tmp_path / "run"
    csv = _csv(tmp_path)
    ws = RunWorkspace.init(csv, run_dir=run_dir)
    with ws.stage(0, "ingest"):
        pass
    old = ws.load_manifest()
    rc = cli_main(["run", str(csv), "--run-dir", str(run_dir), "--force", "--mirror", str(tmp_path / "none.nt")])
    assert rc != 0  # stage 1 is still LLM-authored
    archives = list((run_dir / "archive").glob("manifest.*.json"))
    assert len(archives) == 1
    assert json.loads(archives[0].read_text(encoding="utf-8")) == old
    # fresh manifest re-ran ingestion
    assert ws.load_manifest()["stages"]["stage_00_ingest"]["status"] == "success"


def test_ingest_cli_refuses_existing_run_dir_unless_force(tmp_path):
    import subprocess
    run_dir = tmp_path / "run"
    csv = _csv(tmp_path)
    script = REPO_ROOT / "skills" / "01_heritage-extract" / "scripts" / "ingest_raw.py"
    cmd = [sys.executable, str(script), str(csv), "--run-dir", str(run_dir)]
    assert subprocess.run(cmd).returncode == 0
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode != 0 and "--force" in r.stderr
    assert subprocess.run(cmd + ["--force"]).returncode == 0
    assert len(list((run_dir / "archive").glob("manifest.*.json"))) == 1


def test_force_with_different_source_archives_stale_stage_artifacts(tmp_path):
    a = tmp_path / "a.csv"
    a.write_text("id,name\n1,A\n", encoding="utf-8")
    b = tmp_path / "b.csv"
    b.write_text("id,name\n2,B\n", encoding="utf-8")
    run_dir = tmp_path / "run"
    ws = RunWorkspace.init(a, run_dir=run_dir)
    for idx in (1, 2, 3):
        ws.artifact_path(idx).write_text("old", encoding="utf-8")
    ws2 = RunWorkspace.init(b, run_dir=run_dir, force=True)
    for idx in (1, 2, 3):
        assert not ws2.artifact_path(idx).exists()
    assert len(list((run_dir / "archive").glob("artifacts.*/01_extracted.json"))) == 1


def test_force_with_same_source_keeps_artifacts(tmp_path):
    a = _csv(tmp_path)
    run_dir = tmp_path / "run"
    ws = RunWorkspace.init(a, run_dir=run_dir)
    ws.artifact_path(1).write_text("keep", encoding="utf-8")
    RunWorkspace.init(a, run_dir=run_dir, force=True)
    assert ws.artifact_path(1).read_text(encoding="utf-8") == "keep"


def test_hg_run_force_with_new_source_does_not_reuse_old_extraction(tmp_path, capsys):
    a = _csv(tmp_path)
    b = tmp_path / "b.csv"
    b.write_text("id,name\n2,Other\n", encoding="utf-8")
    run_dir = tmp_path / "run"
    ws = RunWorkspace.init(a, run_dir=run_dir)
    ws.artifact_path(1).write_text("{}", encoding="utf-8")
    rc = cli_main(["run", str(b), "--run-dir", str(run_dir), "--force"])
    assert rc != 0
    assert not ws.artifact_path(1).exists()
    assert "Stage 1 extraction required" in capsys.readouterr().err
