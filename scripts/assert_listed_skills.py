#!/usr/bin/env python3
"""Assert that `npx skills add <src> --list` output (stdin) lists exactly the given skills.

Usage: npx --yes skills add . --list | python scripts/assert_listed_skills.py heritagegraph-contribute
"""
from __future__ import annotations

import re
import sys

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# In the "Available Skills" box a skill name sits after "│" + 4 spaces; descriptions use 6.
NAME = re.compile(r"^│ {4}(\S.*?)\s*$")


def listed_skills(output: str) -> list[str]:
    text = ANSI.sub("", output)
    if "Available Skills" not in text:
        return []
    names = []
    for line in text.split("Available Skills", 1)[1].splitlines():
        m = NAME.match(line)
        if m:
            names.append(m.group(1))
    return names


def main(expected: list[str]) -> int:
    listed = listed_skills(sys.stdin.read())
    if sorted(listed) != sorted(expected):
        print(f"ERROR skills CLI listed {listed}, expected exactly {expected}", file=sys.stderr)
        return 1
    print(f"OK: skills CLI lists exactly {expected}")
    return 0


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")  # the CLI emits UTF-8 box drawing
    sys.exit(main(sys.argv[1:]))
