#!/usr/bin/env python3
"""Assert that `npx skills add <src> --list` output (stdin) lists exactly the given skills.

Usage: npx --yes skills@<pinned> add . --list | python scripts/assert_listed_skills.py heritagegraph-contribute

The CLI prints a box-drawing "Available Skills" list; this scrapes it. The workflow pins the
CLI version so the format only changes when someone bumps the pin deliberately.
"""
from __future__ import annotations

import re
import sys

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# One content line of the "Available Skills" box: a "│" (or ASCII "|") gutter, then indented text.
# Skill names are the least-indented lines and descriptions sit deeper, so the check does not
# depend on the exact indent widths of the CLI output.
LINE = re.compile(r"^[│|](\s*)(\S.*?)\s*$")


def listed_skills(output: str) -> list[str]:
    text = ANSI.sub("", output)
    if "Available Skills" not in text:
        return []
    entries = []
    for line in text.split("Available Skills", 1)[1].splitlines():
        if line.lstrip().startswith(("└", "+")):  # end of the box
            break
        m = LINE.match(line)
        if m:
            entries.append((len(m.group(1)), m.group(2)))
    if not entries:
        return []
    shallowest = min(indent for indent, _ in entries)
    return [name for indent, name in entries if indent == shallowest]


def main(expected: list[str], raw: str | None = None) -> int:
    raw = sys.stdin.read() if raw is None else raw
    listed = listed_skills(raw)
    if sorted(listed) != sorted(expected):
        print(f"ERROR skills CLI listed {listed}, expected exactly {expected}", file=sys.stderr)
        if not listed:
            print(
                "Could not find an 'Available Skills' list; the CLI output format may have changed. "
                "Raw output follows:\n" + raw,
                file=sys.stderr,
            )
        return 1
    print(f"OK: skills CLI lists exactly {expected}")
    return 0


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")  # the CLI emits UTF-8 box drawing
    sys.exit(main(sys.argv[1:]))
