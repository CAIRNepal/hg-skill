"""Behaviour of the contributor skill's bootstrap (clone at marker ref, pip install -e).

Everything clones from a local path; nothing touches the network.
"""
import os
import subprocess
import sys
import venv
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SKILL = REPO / "skills" / "heritagegraph-contribute"
BOOTSTRAP = SKILL / "scripts" / "bootstrap.py"
MARKER = SKILL / "VERSION"


def git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.strip()


def run_bootstrap(*args, env_extra=None, python=sys.executable, clean_env=False):
    env = {} if clean_env else dict(os.environ)
    env.update(env_extra or {})
    return subprocess.run(
        [python, str(BOOTSTRAP), *args],
        capture_output=True, text=True, env=env,
    )


def venv_python(env_dir):
    scripts = Path(env_dir) / ("Scripts" if os.name == "nt" else "bin")
    return str(scripts / ("python.exe" if os.name == "nt" else "python"))


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    """A local origin with branch main, branch `other` and tag `v9.9.9`."""
    src = tmp_path_factory.mktemp("origin") / "src"
    subprocess.run(["git", "clone", "-q", str(REPO), str(src)], check=True)
    git(src, "checkout", "-q", "-B", "main")
    git(src, "tag", "v9.9.9")
    git(src, "checkout", "-q", "-b", "other")
    (src / "OTHER.txt").write_text("other\n")
    git(src, "add", "OTHER.txt")
    git(src, "commit", "-q", "-m", "other branch")
    git(src, "checkout", "-q", "main")
    return src


def test_marker_defaults_to_main_and_is_a_single_ref():
    assert MARKER.read_text().strip() == "main"
    assert len(MARKER.read_text().split()) == 1


def test_clones_at_marker_ref_by_default(source, tmp_path):
    dest = tmp_path / "clone"
    r = run_bootstrap("--repo", str(source), "--dest", str(dest), "--no-install")
    assert r.returncode == 0, r.stderr
    assert (dest / "pyproject.toml").exists()
    assert git(dest, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert str(dest) in r.stdout


def test_env_vars_override_repo_and_dest(source, tmp_path):
    dest = tmp_path / "envclone"
    r = run_bootstrap(
        "--no-install",
        env_extra={"HG_SKILL_REPO": str(source), "HG_SKILL_DIR": str(dest)},
    )
    assert r.returncode == 0, r.stderr
    assert (dest / "pyproject.toml").exists()


def test_rerun_is_idempotent_and_keeps_local_files(source, tmp_path):
    dest = tmp_path / "clone"
    args = ("--repo", str(source), "--dest", str(dest), "--no-install")
    assert run_bootstrap(*args).returncode == 0
    (dest / "my-notes.txt").write_text("keep me")
    r = run_bootstrap(*args)
    assert r.returncode == 0, r.stderr
    assert (dest / "my-notes.txt").read_text() == "keep me"


def test_existing_clone_moves_to_a_different_ref(source, tmp_path):
    dest = tmp_path / "clone"
    base = ("--repo", str(source), "--dest", str(dest), "--no-install")
    assert run_bootstrap(*base).returncode == 0
    assert not (dest / "OTHER.txt").exists()
    r = run_bootstrap(*base, "--ref", "other")
    assert r.returncode == 0, r.stderr
    assert (dest / "OTHER.txt").exists()
    r = run_bootstrap(*base, "--ref", "v9.9.9")  # a tag
    assert r.returncode == 0, r.stderr
    assert not (dest / "OTHER.txt").exists()


def test_unknown_ref_fails_clearly(source, tmp_path):
    r = run_bootstrap("--repo", str(source), "--dest", str(tmp_path / "c"),
                      "--ref", "no-such-ref", "--no-install")
    assert r.returncode != 0
    assert "no-such-ref" in r.stderr


def test_missing_git_gives_clear_message(tmp_path):
    r = run_bootstrap("--dest", str(tmp_path / "c"), clean_env=True,
                      env_extra={"PATH": str(tmp_path)})
    assert r.returncode != 0
    assert "git" in r.stderr.lower() and "install" in r.stderr.lower()


def test_missing_pip_gives_clear_message(source, tmp_path):
    env_dir = tmp_path / "nopip"
    venv.EnvBuilder(with_pip=False).create(env_dir)
    r = run_bootstrap("--repo", str(source), "--dest", str(tmp_path / "c"),
                      python=venv_python(env_dir))
    assert r.returncode != 0
    assert "pip" in r.stderr.lower()


def test_installs_editable_and_hg_doctor_passes(source, tmp_path):
    """Full path in an isolated venv that can see the already-installed deps."""
    env_dir = tmp_path / "venv"
    venv.EnvBuilder(with_pip=True, system_site_packages=True).create(env_dir)
    py = venv_python(env_dir)
    probe = subprocess.run(
        [py, "-c", "import wheel"], capture_output=True
    ).returncode == 0 or subprocess.run(
        [py, "-c", "import setuptools.command.bdist_wheel"], capture_output=True
    ).returncode == 0
    if not probe:
        pytest.skip("no offline build backend with bdist_wheel (needs wheel or setuptools>=70.1)")
    dest = tmp_path / "clone"
    r = run_bootstrap("--repo", str(source), "--dest", str(dest),
                      "--pip-args", "--no-deps --no-build-isolation", python=py)
    assert r.returncode == 0, r.stdout + r.stderr
    d = subprocess.run([py, "-m", "hg.cli", "doctor", "--no-network"],
                       cwd=dest, capture_output=True, text=True)
    assert d.returncode == 0, d.stdout + d.stderr


# --- stdout contract, venv decision, dirty/diverged clones -------------------


def _load_bootstrap():
    import importlib.util

    spec = importlib.util.spec_from_file_location("hg_bootstrap", BOOTSTRAP)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_last_stdout_line_is_the_bare_clone_path(source, tmp_path):
    dest = tmp_path / "clone"
    r = run_bootstrap("--repo", str(source), "--dest", str(dest), "--no-install")
    assert r.returncode == 0, r.stderr
    last = r.stdout.rstrip("\n").splitlines()[-1]
    assert Path(last) == dest.resolve()
    assert "ready" in r.stdout.lower() or "ready" in r.stderr.lower()


def test_venv_plan_defaults_to_a_venv_outside_the_clone(tmp_path):
    bs = _load_bootstrap()
    dest = tmp_path / "home" / "hg-skill"
    plan = bs.plan_python(dest, no_venv=False, in_venv=False)
    assert plan.venv_dir == dest.parent / "hg-skill-venv"
    assert dest not in plan.venv_dir.parents
    assert plan.python == bs.venv_python(plan.venv_dir)


def test_venv_plan_escape_hatch_and_existing_venv(tmp_path):
    bs = _load_bootstrap()
    dest = tmp_path / "hg-skill"
    assert bs.plan_python(dest, no_venv=True, in_venv=False).venv_dir is None
    assert bs.plan_python(dest, no_venv=True, in_venv=False).python == sys.executable
    # already inside a virtual environment: install there, do not nest another
    inside = bs.plan_python(dest, no_venv=False, in_venv=True)
    assert inside.venv_dir is None and inside.python == sys.executable


def test_dirty_clone_on_ref_change_reports_clearly_and_keeps_changes(source, tmp_path):
    dest = tmp_path / "clone"
    base = ("--repo", str(source), "--dest", str(dest), "--no-install")
    assert run_bootstrap(*base).returncode == 0
    # make a tracked file differ on both refs so switching conflicts
    git(dest, "checkout", "-q", "other")
    (dest / "OTHER.txt").write_text("my local edit\n")
    r = run_bootstrap(*base, "--ref", "main")
    assert r.returncode != 0
    assert "local changes" in r.stderr.lower() and "nothing was discarded" in r.stderr.lower()
    assert (dest / "OTHER.txt").read_text() == "my local edit\n"


def test_diverged_clone_reports_clearly_and_keeps_commits(source, tmp_path):
    dest = tmp_path / "clone"
    base = ("--repo", str(source), "--dest", str(dest), "--no-install")
    assert run_bootstrap(*base).returncode == 0
    (dest / "local.txt").write_text("mine\n")
    git(dest, "add", "local.txt")
    git(dest, "commit", "-q", "-m", "local work")
    # upstream moves on, so main and origin/main diverge
    (source / "UPSTREAM.txt").write_text("u\n")
    git(source, "add", "UPSTREAM.txt")
    git(source, "commit", "-q", "-m", "upstream")
    try:
        r = run_bootstrap(*base)
        assert r.returncode != 0
        err = r.stderr.lower()
        assert "diverged" in err or "local changes" in err
        assert "nothing was discarded" in err
        assert "git merge --ff-only" not in r.stderr.split("bootstrap error:")[0]
        assert (dest / "local.txt").exists()
    finally:
        git(source, "reset", "-q", "--hard", "HEAD~1")
