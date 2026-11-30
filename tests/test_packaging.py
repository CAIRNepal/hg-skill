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


def test_doctor_and_run_fail_clearly_without_repo_layout(monkeypatch, tmp_path, capsys):
    from hg import doctor

    monkeypatch.setattr(doctor, "REPO_ROOT", tmp_path)
    rep = doctor.run_doctor(check_network=False, verbose=False)
    assert rep["healthy"] is False
    assert any("editable" in e for e in rep["errors"])
    assert cli.main(["run", str(tmp_path / "x.csv")]) == 1
    assert "pip install -e" in capsys.readouterr().err


def test_hg_run_rejects_missing_mirror_up_front(tmp_path, capsys):
    src = tmp_path / "m.csv"
    src.write_text("id,name\n1,A\n", encoding="utf-8")
    rc = cli.main(["run", str(src), "--run-dir", str(tmp_path / "run"), "--mirror", str(tmp_path / "typo.nt")])
    assert rc == 1
    assert "Mirror snapshot not found" in capsys.readouterr().err
    assert not (tmp_path / "run").exists()


def test_version_marker_is_forced_to_lf():
    attrs = (Path(__file__).resolve().parents[1] / ".gitattributes").read_text(encoding="utf-8")
    assert "skills/heritagegraph-contribute/VERSION text eol=lf" in attrs.splitlines()


def _workflow(name):
    import yaml

    path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / name
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc["on"] = doc.pop(True, doc.get("on"))  # YAML 1.1 parses a bare `on` as True
    return doc


def test_validation_workflow_covers_both_oses_and_all_three_checks():
    wf = _workflow("validate-skills.yml")
    assert {"push", "pull_request"} <= set(wf["on"])
    job = wf["jobs"]["validate"]
    assert set(job["strategy"]["matrix"]["os"]) == {"ubuntu-latest", "windows-latest"}
    text = str(job["steps"])
    assert "lint_skills.py" in text and "assert_listed_skills.py" in text
    assert "bootstrap.py" in text and "hg.cli doctor --no-network" in text and "HG_SKILL_REPO" in text
    import re

    assert re.search(r"npx --yes skills@\d+\.\d+\.\d+ add", text), "skills CLI must be pinned to an exact version"


def test_release_workflow_checks_marker_and_creates_release():
    wf = _workflow("release.yml")
    assert wf["on"]["push"]["tags"] == ["v*"]
    job = wf["jobs"]["release"]
    assert job["permissions"] == {"contents": "write"}
    text = str(job["steps"])
    assert "heritagegraph-contribute/VERSION" in text
    assert "gh release create" in text and "--generate-notes" in text
    assert "--prerelease" in text and "*-*" in text  # tags with a suffix are prereleases
    steps = [str(st) for st in job["steps"]]
    lint = next(i for i, st in enumerate(steps) if "lint_skills.py" in st)
    publish = next(i for i, st in enumerate(steps) if "gh release create" in st)
    assert lint < publish  # lint before publishing


def _readme_installation():
    text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    return text, text.split("## Installation")[1].split("\n## ")[0]


def test_readme_installation_documents_command_agents_and_pin():
    _, section = _readme_installation()
    assert "npx skills add CAIRNepal/hg-skill" in section
    for agent in ("claude-code", "gemini-cli", "codex"):
        assert f"-a {agent}" in section
    assert "CAIRNepal/hg-skill@v" in section
    for token in ("--global", "--list", "--yes", "--copy", "--skill", "22.20", "DISABLE_TELEMETRY", "DO_NOT_TRACK"):
        assert token in section


def test_readme_relative_links_resolve():
    import re

    text, _ = _readme_installation()
    for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", text):
        if "://" in target or target.startswith("mailto:"):
            continue
        assert (REPO_ROOT / target).exists(), target
