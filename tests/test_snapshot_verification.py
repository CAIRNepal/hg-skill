"""Snapshot verification and shared cache location (#47, spec #45).

Driven through the hg CLI (hg.cli.main) with mocked HTTP; no network.
"""
import hashlib
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
for d in (REPO_ROOT / "src", REPO_ROOT / "skills" / "common",
          REPO_ROOT / "skills" / "00_heritage-to-rdf" / "scripts",
          REPO_ROOT / "skills" / "05_heritage-diff" / "scripts"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

from hg.cli import main as cli_main

GOOD = b"<http://example.org/s> <http://example.org/p> <http://example.org/o> .\n"
GOOD_SHA = hashlib.sha256(GOOD).hexdigest()


def seed_cache(cache: Path, snapshot_bytes=GOOD, name="kg-2026-11-01.nt", sha=GOOD_SHA, etag="e1"):
    snaps = cache / "snapshots"
    snaps.mkdir(parents=True)
    (snaps / name).write_bytes(snapshot_bytes)
    (snaps / "latest-manifest.json").write_text(json.dumps({
        "timestamp": "2026-11-01T00:00:00Z", "entity_count": 1,
        "checksum": f"sha256:{sha}", "snapshot_file": name,
    }), encoding="utf-8")
    for fn in (name, "latest-manifest.json"):
        (snaps / f".{fn}.meta.json").write_text(json.dumps({"etag": etag}), encoding="utf-8")
    return snaps / name


def _304(url, headers=None, stream=False, timeout=None):
    resp = requests.Response()
    resp.status_code = 304
    return resp


def test_offline_sync_with_corrupted_snapshot_fails(tmp_path, capsys):
    cache = tmp_path / "cache"
    seed_cache(cache, snapshot_bytes=b"corrupted\n")
    rc = cli_main(["sync", "--offline", "--snapshots-only", "--cache-dir", str(cache)])
    out = capsys.readouterr()
    assert rc != 0
    assert "success" not in out.out.lower()


def test_304_with_corrupted_cached_snapshot_fails(tmp_path):
    cache = tmp_path / "cache"
    seed_cache(cache, snapshot_bytes=b"corrupted\n")
    with patch("requests.get", side_effect=_304):
        rc = cli_main(["sync", "--snapshots-only", "--cache-dir", str(cache)])
    assert rc != 0


def test_304_with_intact_cached_snapshot_succeeds(tmp_path):
    cache = tmp_path / "cache"
    seed_cache(cache)
    with patch("requests.get", side_effect=_304):
        rc = cli_main(["sync", "--snapshots-only", "--cache-dir", str(cache)])
    assert rc == 0


def test_network_failure_with_corrupted_cached_snapshot_fails(tmp_path):
    cache = tmp_path / "cache"
    seed_cache(cache, snapshot_bytes=b"corrupted\n")
    with patch("requests.get", side_effect=requests.ConnectionError("down")):
        rc = cli_main(["sync", "--snapshots-only", "--cache-dir", str(cache)])
    assert rc != 0


def test_cache_dir_resolution_order(tmp_path, monkeypatch):
    from hg.cache import resolve_cache_dir

    monkeypatch.delenv("HG_CACHE_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    default = resolve_cache_dir()
    assert default.is_absolute()
    assert default == Path.home() / ".cache" / "heritagegraph"

    monkeypatch.setenv("HG_CACHE_DIR", str(tmp_path / "env"))
    assert resolve_cache_dir() == tmp_path / "env"
    assert resolve_cache_dir(tmp_path / "arg") == tmp_path / "arg"


def test_sync_and_doctor_use_env_cache_dir(tmp_path, monkeypatch, capsys):
    cache = tmp_path / "envcache"
    seed_cache(cache)
    monkeypatch.setenv("HG_CACHE_DIR", str(cache))
    monkeypatch.chdir(tmp_path)
    assert cli_main(["sync", "--offline", "--snapshots-only"]) == 0
    assert not (tmp_path / ".cache").exists()
    cli_main(["doctor", "--no-network"])
    assert str(cache) in capsys.readouterr().out


def _seed_run(tmp_path):
    from run_workspace import RunWorkspace

    run_dir = tmp_path / "run"
    ws = RunWorkspace.init(source_path="survey.pdf", run_dir=run_dir)
    ws.artifact_path(1).write_text(json.dumps({
        "id": "heritageGraph:batch-1",
        "structures": [{"id": "heritageGraph:struct-1", "name": "Krishna Mandir"}],
    }), encoding="utf-8")
    return run_dir


def test_run_uses_snapshot_named_in_manifest(tmp_path, monkeypatch):
    import diff_graph

    cache = tmp_path / "cache"
    named = seed_cache(cache, name="kg-2026-01-01.nt")
    decoy = cache / "snapshots" / "kg-2026-12-31.nt"  # sorts last by name
    decoy.write_bytes(b"<http://x/a> <http://x/b> <http://x/c> .\n")
    run_dir = _seed_run(tmp_path)

    seen = {}

    def fake_diff(argv):
        seen["mirror"] = argv[argv.index("--mirror") + 1]
        return 0

    monkeypatch.setattr(diff_graph, "main", fake_diff)
    cli_main(["run", "--run-dir", str(run_dir), "--cache-dir", str(cache)])
    assert Path(seen["mirror"]) == named


def test_run_refuses_snapshot_failing_manifest_sha(tmp_path, monkeypatch):
    import diff_graph

    cache = tmp_path / "cache"
    seed_cache(cache, snapshot_bytes=b"corrupted\n")
    run_dir = _seed_run(tmp_path)
    called = []
    monkeypatch.setattr(diff_graph, "main", lambda argv: called.append(argv) or 0)
    rc = cli_main(["run", "--run-dir", str(run_dir), "--cache-dir", str(cache)])
    assert rc != 0
    assert not called
