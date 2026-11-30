#!/usr/bin/env python3
"""Bootstrap the HeritageGraph toolchain for the contributor skill.

Clones the hg-skill repository at the ref named in the skill's ``VERSION``
marker into a per-user folder, creates a virtual environment next to it and
runs ``pip install -e .`` there (so PEP 668 "externally managed" systems work).
Safe to re-run: an existing clone is reused and moved to the requested ref;
local changes are never discarded.

Output contract: status text first, the exact ``hg`` invocation next, and the
bare clone path as the very last line of stdout.

Overrides (for tests and mirrors):
  --repo / HG_SKILL_REPO   repository URL or local path
  --dest / HG_SKILL_DIR    clone folder (default ~/.heritagegraph/hg-skill)
  --ref  / HG_SKILL_REF    ref to check out (default: contents of VERSION)
  --no-venv                install into the running interpreter instead of a venv

Standard library only; works on Windows, macOS and Linux.
"""
from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

DEFAULT_REPO = "https://github.com/CAIRNepal/hg-skill.git"
MARKER = Path(__file__).resolve().parent.parent / "VERSION"


class BootstrapError(Exception):
    pass


def read_marker() -> str:
    try:
        ref = MARKER.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise BootstrapError(f"cannot read version marker {MARKER}: {exc}")
    return ref or "main"


def git(*args: str, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise BootstrapError(f"git {' '.join(args)} failed:\n{proc.stderr.strip()}")
    return proc


def default_dest() -> Path:
    try:
        return Path.home() / ".heritagegraph" / "hg-skill"
    except RuntimeError:
        raise BootstrapError("cannot determine your home directory; pass --dest or set HG_SKILL_DIR.")


def check_prerequisites(install: bool) -> None:
    if shutil.which("git") is None:
        raise BootstrapError(
            "git was not found on PATH. Install git (https://git-scm.com/downloads) and re-run."
        )
    if sys.version_info < (3, 10):
        raise BootstrapError(
            f"Python 3.10 or newer is required (found {sys.version.split()[0]}). "
            "Install a newer Python and re-run."
        )
    if install:
        probe = subprocess.run([sys.executable, "-m", "pip", "--version"], capture_output=True, text=True)
        if probe.returncode != 0:
            raise BootstrapError(
                "pip is not available for this Python. Install it with "
                f"`{sys.executable} -m ensurepip --upgrade` (or your package manager) and re-run."
            )


def _unsafe(dest: Path, ref: str, what: str, proc: subprocess.CompletedProcess) -> BootstrapError:
    return BootstrapError(
        f"the existing clone at {dest} {what}, so it cannot be moved to '{ref}'. "
        "Nothing was discarded. Commit or stash your changes (or push them elsewhere) and re-run, "
        f"or use a fresh clone with --dest <new folder>.\ngit said: {proc.stderr.strip()}"
    )


def checkout(dest: Path, ref: str) -> None:
    """Move an existing clone to ``ref`` (branch, tag or commit) without discarding local work."""
    git("fetch", "--tags", "--force", "origin", cwd=dest)
    if git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{ref}", cwd=dest, check=False).returncode == 0:
        if git("rev-parse", "--verify", "--quiet", f"refs/heads/{ref}", cwd=dest, check=False).returncode == 0:
            co = git("checkout", ref, cwd=dest, check=False)
            if co.returncode != 0:
                raise _unsafe(dest, ref, "has local changes that conflict with it", co)
            merge = git("merge", "--ff-only", f"origin/{ref}", cwd=dest, check=False)
            if merge.returncode != 0:
                raise _unsafe(dest, ref, f"has diverged from origin/{ref} (local commits or changes)", merge)
        else:
            git("checkout", "-b", ref, "--track", f"origin/{ref}", cwd=dest)
        return
    if git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", cwd=dest, check=False).returncode != 0:
        raise BootstrapError(f"ref '{ref}' not found in {dest} (not a branch, tag or commit of the repository).")
    co = git("checkout", "--detach", ref, cwd=dest, check=False)
    if co.returncode != 0:
        raise _unsafe(dest, ref, "has local changes that conflict with it", co)


def ensure_clone(repo: str, dest: Path, ref: str) -> None:
    if (dest / ".git").exists():
        print(f"Reusing clone at {dest}")
    else:
        if dest.exists() and any(dest.iterdir()):
            raise BootstrapError(f"{dest} exists and is not a git clone; choose another folder with --dest.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        print(f"Cloning {repo} into {dest}")
        git("clone", "--quiet", repo, str(dest))
    checkout(dest, ref)


def venv_python(venv_dir: Path) -> str:
    scripts = venv_dir / ("Scripts" if os.name == "nt" else "bin")
    return str(scripts / ("python.exe" if os.name == "nt" else "python"))


class PythonPlan(NamedTuple):
    python: str
    venv_dir: Path | None  # None: install into ``python`` as it is


def in_virtualenv() -> bool:
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix)


def plan_python(dest: Path, no_venv: bool, in_venv: bool) -> PythonPlan:
    """Decide where to install: a venv beside the clone, or the running interpreter.

    The venv lives outside the clone (``<dest parent>/<dest name>-venv``) so it never
    dirties the git working tree. If we already run inside a venv, use it as is.
    """
    if no_venv or in_venv:
        return PythonPlan(sys.executable, None)
    venv_dir = dest.parent / f"{dest.name}-venv"
    return PythonPlan(venv_python(venv_dir), venv_dir)


def ensure_venv(venv_dir: Path) -> None:
    if Path(venv_python(venv_dir)).exists():
        print(f"Reusing virtual environment at {venv_dir}")
        return
    print(f"Creating virtual environment at {venv_dir}")
    proc = subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], capture_output=True, text=True)
    if proc.returncode != 0:
        raise BootstrapError(
            f"could not create a virtual environment at {venv_dir}: {proc.stderr.strip()}\n"
            "On Debian/Ubuntu install `python3-venv`; or re-run with --no-venv to install into the "
            "current interpreter."
        )


def pip_install(python: str, dest: Path, extra: list[str]) -> None:
    cmd = [python, "-m", "pip", "install", "-e", ".", *extra]
    print("Running: " + " ".join(cmd))
    # keep stdout reserved for our own contract: pip's output goes to stderr
    if subprocess.run(cmd, cwd=dest, stdout=sys.stderr).returncode != 0:
        raise BootstrapError("pip install -e . failed; see the output above.")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", default=os.environ.get("HG_SKILL_REPO", DEFAULT_REPO))
    p.add_argument("--dest", default=os.environ.get("HG_SKILL_DIR"), help="default: ~/.heritagegraph/hg-skill")
    p.add_argument("--ref", default=os.environ.get("HG_SKILL_REF"), help="default: contents of VERSION")
    p.add_argument("--no-install", action="store_true", help="clone/checkout only; skip pip install")
    p.add_argument("--no-venv", action="store_true",
                   help="install into the running interpreter instead of a venv beside the clone")
    p.add_argument("--pip-args", default="", help="extra arguments for pip install (shell-quoted string)")
    args = p.parse_args(argv)

    try:
        check_prerequisites(install=not args.no_install)
        ref = args.ref or read_marker()
        dest = Path(args.dest).expanduser() if args.dest else default_dest()
        dest = dest.resolve()
        ensure_clone(args.repo, dest, ref)
        python = None
        if not args.no_install:
            plan = plan_python(dest, args.no_venv, in_virtualenv())
            if plan.venv_dir is not None:
                ensure_venv(plan.venv_dir)
            pip_install(plan.python, dest, shlex.split(args.pip_args))
            python = plan.python
    except BootstrapError as exc:
        print(f"bootstrap error: {exc}", file=sys.stderr)
        return 1
    print(f"HeritageGraph toolchain ready (ref: {ref})")
    if python is not None:
        exe = f'"{python}"' if " " in python else python
        print(f"Run hg from the clone as: {exe} -m hg.cli <command>   (for example: {exe} -m hg.cli doctor)")
    print(dest)  # contract: the bare clone path is the very last stdout line
    return 0


if __name__ == "__main__":
    sys.exit(main())
