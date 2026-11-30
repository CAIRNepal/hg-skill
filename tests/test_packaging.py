"""Packaging, doctor and CI contract tests (ticket #46)."""
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from hg import cli  # noqa: E402
from hg.sync import DEFAULT_BUCKET  # noqa: E402

PIPELINE_PACKAGES = ("pypdf", "openpyxl", "jsonschema", "pyyaml", "pyoxigraph", "rdflib", "pyshacl")


def test_doctor_requires_the_packages_the_pipeline_imports(capsys):
    assert cli.main(["doctor", "--no-network"]) == 0
    out = capsys.readouterr().out
    required = out.split("Required Packages:")[1].split("Optional Packages:")[0]
    for name in PIPELINE_PACKAGES:
        assert name in required
    assert "linkml" not in out


def test_doctor_probes_the_bucket_that_sync_uses(monkeypatch):
    from hg import doctor

    probed = []

    def fake(name, url, timeout=2.0):
        probed.append(url)
        return True, "HTTP 200"

    monkeypatch.setattr(doctor, "check_endpoint", fake)
    assert cli.main(["doctor"]) == 0
    assert any(DEFAULT_BUCKET in u for u in probed)


def test_pyproject_declares_hg_console_script_and_pinned_deps():
    tomllib = pytest.importorskip("tomllib")
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["scripts"]["hg"] == "hg.cli:main"
    deps = data["project"]["dependencies"]
    joined = " ".join(deps).lower()
    for name in PIPELINE_PACKAGES:
        assert name in joined
    assert "linkml" not in joined
    assert all("==" in d for d in deps)
    pkgs = data["tool"]["setuptools"]["package-dir"]
    assert pkgs["hg"] == "src/hg"
    assert (REPO_ROOT / pkgs["hg_common"] / "run_workspace.py").exists()


def test_golden_files_are_forced_to_lf():
    out = subprocess.run(
        ["git", "check-attr", "eol", "text", "--", "tests/golden/stage3_structure.ttl"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    ).stdout
    assert "eol: lf" in out


def test_ci_runs_matrix_with_install_drift_check_and_tests():
    yaml = pytest.importorskip("yaml")
    wf = yaml.safe_load((REPO_ROOT / ".github/workflows/contributions-ci.yml").read_text(encoding="utf-8"))
    job = next(iter(wf["jobs"].values()))
    assert set(job["strategy"]["matrix"]["os"]) == {"ubuntu-latest", "windows-latest"}
    runs = "\n".join(s.get("run", "") for s in job["steps"])
    assert "pip install -e" in runs
    assert "doctor --no-network" in runs
    assert "generate_mapping.py --check" in runs
    assert runs.index("generate_mapping.py --check") < runs.index("pytest")


def test_gitattributes_has_no_bom():
    from pathlib import Path

    data = (Path(__file__).resolve().parents[1] / ".gitattributes").read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf"), "BOM makes older git ignore the first rule"


def test_doctor_reports_missing_requests_without_traceback(monkeypatch, capsys):
    for mod in ("hg.doctor", "hg.sync", "requests"):
        monkeypatch.delitem(sys.modules, mod, raising=False)
    monkeypatch.setitem(sys.modules, "requests", None)  # import requests -> ImportError
    from hg import doctor

    rc = doctor.run_doctor(check_network=False, verbose=True)["healthy"]
    out = capsys.readouterr().out
    assert rc is False
    assert "requests" in out
