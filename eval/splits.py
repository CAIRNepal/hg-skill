"""Benchmark splits (#74): a `splits.json` at the benchmark root listing doc ids per split.

    {"dev": ["doc-001", "doc-002"], "validation": ["doc-004"], "test": ["doc-003"]}

Splits must be disjoint and every id must be a document directory. TEST is locked: selecting it
requires `lock_test=True` (CLI: `--lock-test`), so it cannot be run by accident. Per the plan the test
split is run once per condition per repetition, after prompts and thresholds are frozen on dev.
"""
from __future__ import annotations

import json
from pathlib import Path

SPLIT_NAMES = ("dev", "validation", "test")
SPLITS_FILE = "splits.json"


class SplitError(ValueError):
    pass


def load_splits(benchmark) -> dict:
    root = Path(benchmark)
    path = root / SPLITS_FILE
    if not path.is_file():
        raise SplitError(f"{path} not found: define dev/validation/test doc-id lists (see eval/splits.py)")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise SplitError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict) or set(data) - set(SPLIT_NAMES):
        raise SplitError(f"{path}: keys must be among {SPLIT_NAMES}")
    seen, problems = {}, []
    for name, ids in data.items():
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            problems.append(f"{name}: must be a list of doc-id strings")
            continue
        for i in ids:
            if not (root / i / "gold.json").is_file():
                problems.append(f"{name}: {i!r} is not a document directory with gold.json")
            if i in seen and seen[i] != name:
                problems.append(f"{i!r} is in both {seen[i]} and {name}")
            seen[i] = name
    if problems:
        raise SplitError(f"{path}: " + "; ".join(problems))
    return {n: list(data.get(n, [])) for n in SPLIT_NAMES}


def select_split(benchmark, split: str, lock_test: bool = False) -> list:
    """Doc ids of `split`. The test split needs lock_test=True."""
    if split not in SPLIT_NAMES:
        raise SplitError(f"unknown split {split!r}; choose from {', '.join(SPLIT_NAMES)}")
    if split == "test" and not lock_test:
        raise SplitError("the test split is locked: pass --lock-test to run it (run it once, after freezing on dev)")
    ids = load_splits(benchmark)[split]
    if not ids:
        raise SplitError(f"split {split!r} is empty")
    return ids
