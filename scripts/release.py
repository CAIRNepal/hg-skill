#!/usr/bin/env python3
"""Cut a release: tag a commit whose VERSION marker equals TAG.

Usage: python scripts/release.py vX.Y.Z[-suffix]

Refuses a malformed tag, a dirty working tree, or a tag that already exists.
The release commit is built off the current commit without touching your branch,
index or working tree, so the branch (main) keeps VERSION=main and later installs
from main do not pin an old tag. The commit is reachable only through the tag.
It does not push; push the tag yourself (this triggers the release workflow):
    git push origin vX.Y.Z
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

MARKER = Path("skills/heritagegraph-contribute/VERSION")
TAG_RE = re.compile(r"v\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?")


class ReleaseError(Exception):
    pass


NEXT_STEPS = "Tagged {tag}. Next: git push origin {tag}"


def _git(repo: Path, *args: str, env: dict | None = None) -> str:
    r = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True,
        env={**os.environ, **env} if env else None,
    )
    if r.returncode != 0:
        raise ReleaseError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def cut_release(tag: str, repo: Path) -> None:
    repo = Path(repo)
    if not TAG_RE.fullmatch(tag):
        raise ReleaseError(f"bad tag {tag!r}: expected vMAJOR.MINOR.PATCH (e.g. v1.2.3)")
    if _git(repo, "status", "--porcelain"):
        raise ReleaseError("working tree is not clean (uncommitted changes); commit or stash first")
    if _git(repo, "tag", "--list", tag):
        raise ReleaseError(f"tag {tag} already exists")
    target = "HEAD"
    if _git(repo, "show", f"HEAD:{MARKER.as_posix()}").strip() != tag:
        target = _release_commit(tag, repo)
    _git(repo, "tag", "-a", tag, "-m", f"Release {tag}", target)


def _release_commit(tag: str, repo: Path) -> str:
    """Commit HEAD's tree with the marker set to ``tag``, parented on HEAD; moves no ref."""
    # bytes in, so Windows text mode cannot turn the LF into CRLF
    r = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=repo, input=f"{tag}\n".encode(), capture_output=True)
    if r.returncode != 0:
        raise ReleaseError(f"git hash-object failed: {r.stderr.decode().strip()}")
    blob = r.stdout.decode().strip()
    with tempfile.TemporaryDirectory() as tmp:
        env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
        _git(repo, "read-tree", "HEAD", env=env)
        _git(repo, "update-index", "--cacheinfo", f"100644,{blob},{MARKER.as_posix()}", env=env)
        tree = _git(repo, "write-tree", env=env)
    return _git(repo, "commit-tree", tree, "-p", "HEAD", "-m", f"chore(release): {tag}")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__)
        return 2
    repo = Path(__file__).resolve().parent.parent
    try:
        cut_release(args[0], repo)
    except ReleaseError as e:
        print(f"ERROR {e}", file=sys.stderr)
        return 1
    print(NEXT_STEPS.format(tag=args[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
