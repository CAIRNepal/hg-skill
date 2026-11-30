#!/usr/bin/env python3
"""Lint the frontmatter of every skills/*/SKILL.md (stdlib only).

Rules:
  * every SKILL.md has frontmatter with a non-empty `name` and `description`
  * stage skills (folders named NN_*) are `metadata.internal: true`
  * the contributor skill (heritagegraph-contribute) exists and is not internal

Usage: python scripts/lint_skills.py [skills_dir]   (exit 1 on any error)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

CONTRIBUTOR = "heritagegraph-contribute"
BLOCK_SCALAR = re.compile(r"[>|][-+]?[1-9]?|[>|][1-9][-+]?")


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def parse_frontmatter(text: str) -> dict | None:
    """Parse the small YAML subset skills use: top-level scalars and one nested level."""
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return None
    data: dict = {}
    current: dict | None = None
    body = lines[1:end]
    n = 0
    while n < len(body):
        line = body[n]
        n += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.strip().partition(":")
        if not sep:
            continue
        nested = line[0] in " \t" and current is not None
        value = value.strip()
        if BLOCK_SCALAR.fullmatch(value):
            # `>` / `|` (with optional -/+ and indent digit): the value is the indented lines below
            parent_indent = len(line) - len(line.lstrip())
            parts = []
            while n < len(body) and (not body[n].strip() or len(body[n]) - len(body[n].lstrip()) > parent_indent):
                parts.append(body[n].strip())
                n += 1
            sep_char = " " if value[0] == ">" else "\n"
            value = sep_char.join(p for p in parts if p).strip()
            if nested:
                current[key] = value
            else:
                current = None
                data[key] = value
            continue
        if nested:
            current[key] = _unquote(value)
        elif value == "":
            current = data.setdefault(key, {})
        else:
            current = None
            data[key] = _unquote(value)
    return data


def is_internal(fm: dict) -> bool:
    meta = fm.get("metadata")
    return isinstance(meta, dict) and str(meta.get("internal", "")).lower() == "true"


def lint_skills(skills_dir: Path) -> list[str]:
    skills_dir = Path(skills_dir)
    errors: list[str] = []
    seen_contributor = False
    for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
        folder = skill_md.parent.name
        fm = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
        if fm is None:
            errors.append(f"{folder}: SKILL.md has no frontmatter")
            continue
        for field in ("name", "description"):
            value = fm.get(field)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{folder}: frontmatter `{field}` is missing or empty")
        if folder[:2].isdigit() and folder[2:3] == "_" and not is_internal(fm):
            errors.append(f"{folder}: stage skill must set metadata.internal: true")
        if folder == CONTRIBUTOR:
            seen_contributor = True
            if is_internal(fm):
                errors.append(f"{folder}: contributor skill must not be internal")
    if not seen_contributor:
        errors.append(f"{CONTRIBUTOR}: skill not found in {skills_dir}")
    return errors


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    skills_dir = Path(args[0]) if args else Path(__file__).resolve().parent.parent / "skills"
    errors = lint_skills(skills_dir)
    for e in errors:
        print(f"ERROR {e}")
    if not errors:
        print(f"OK: skills in {skills_dir} pass the frontmatter lint")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
