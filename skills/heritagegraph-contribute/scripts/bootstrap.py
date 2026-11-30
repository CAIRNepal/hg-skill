#!/usr/bin/env python3
"""Bootstrap the HeritageGraph toolchain for the contributor skill.

Clones the hg-skill repository at the ref named in the skill's ``VERSION``
marker into a per-user folder, then runs ``pip install -e .`` there. Safe to
re-run: an existing clone is reused and moved to the requested ref.

Overrides (for tests and mirrors):
  --repo / HG_SKILL_REPO   repository URL or local path
  --dest / HG_SKILL_DIR    clone folder (default ~/.heritagegraph/hg-skill)
  --ref  / HG_SKILL_REF    ref to check out (default: contents of VERSION)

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


def checkout(dest: Path, ref: str) -> None:
    """Move an existing clone to ``ref`` (branch, tag or commit) without discarding local work."""
    git("fetch", "--tags", "--force", "origin", cwd=dest)
    if git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{ref}", cwd=dest, check=False).returncode == 0:
        if git("rev-parse", "--verify", "--quiet", f"refs/heads/{ref}", cwd=dest, check=False).returncode == 0:
            git("checkout", ref, cwd=dest)
            git("merge", "--ff-only", f"origin/{ref}", cwd=dest)
        else:
            git("checkout", "-b", ref, "--track", f"origin/{ref}", cwd=dest)
        return
    if git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", cwd=dest, check=False).returncode != 0:
        raise BootstrapError(f"ref '{ref}' not found in {dest} (not a branch, tag or commit of the repository).")
    git("checkout", "--detach", ref, cwd=dest)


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


def pip_install(dest: Path, extra: list[str]) -> None:
    cmd = [sys.executable, "-m", "pip", "install", "-e", ".", *extra]
    print("Running: " + " ".join(cmd))
    if subprocess.run(cmd, cwd=dest).returncode != 0:
        raise BootstrapError("pip install -e . failed; see the output above.")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", default=os.environ.get("HG_SKILL_REPO", DEFAULT_REPO))
    p.add_argument("--dest", default=os.environ.get("HG_SKILL_DIR"), help="default: ~/.heritagegraph/hg-skill")
    p.add_argument("--ref", default=os.environ.get("HG_SKILL_REF"), help="default: contents of VERSION")
    p.add_argument("--no-install", action="store_true", help="clone/checkout only; skip pip install")
    p.add_argument("--pip-args", default="", help="extra arguments for pip install (shell-quoted string)")
    args = p.parse_args(argv)

    try:
        check_prerequisites(install=not args.no_install)
        ref = args.ref or read_marker()
        dest = Path(args.dest).expanduser() if args.dest else default_dest()
        dest = dest.resolve()
        ensure_clone(args.repo, dest, ref)
        if not args.no_install:
            pip_install(dest, shlex.split(args.pip_args))
    except BootstrapError as exc:
        print(f"bootstrap error: {exc}", file=sys.stderr)
        return 1
    print(f"HeritageGraph toolchain ready at {dest} (ref: {ref})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
