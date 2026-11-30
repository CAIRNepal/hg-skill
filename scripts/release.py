#!/usr/bin/env python3
"""Cut a release: set the contributor skill's VERSION marker to TAG, commit and tag it.

Usage: python scripts/release.py vX.Y.Z[-suffix]

Refuses a malformed tag, a dirty working tree, or a tag that already exists.
It does not push; push the commit and the tag yourself:
    git push origin HEAD && git push origin vX.Y.Z
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

MARKER = Path("skills/heritagegraph-contribute/VERSION")
TAG_RE = re.compile(r"v\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?")


class ReleaseError(Exception):
    pass


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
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
    marker = repo / MARKER
    if marker.read_bytes() != f"{tag}\n".encode():
        marker.write_bytes(f"{tag}\n".encode())  # bytes: always LF
        _git(repo, "add", MARKER.as_posix())
        _git(repo, "commit", "-m", f"chore(release): {tag}")
    _git(repo, "tag", "-a", tag, "-m", f"Release {tag}")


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
    print(f"Tagged {args[0]}. Next: git push origin HEAD && git push origin {args[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
