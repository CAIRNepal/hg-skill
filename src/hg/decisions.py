"""Append-only decision log and activity log of a run.

decisions.jsonl: one record per answer. Undo appends a `revert` record, so history is never lost.
`01_extracted.json` stays as the AI wrote it; corrections are decisions replayed by code.
events.jsonl: plain-language record of what happened.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DECISIONS = "decisions.jsonl"
EVENTS = "events.jsonl"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not Path(path).is_file():
        return []
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def _append(path: Path, record: Dict[str, Any]) -> None:
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def log_event(run_dir: Path, message: str, **fields: Any) -> None:
    _append(Path(run_dir) / EVENTS, {"at": now(), "message": message, **fields})


def events(run_dir: Path) -> List[Dict[str, Any]]:
    return read_jsonl(Path(run_dir) / EVENTS)


def history(run_dir: Path) -> List[Dict[str, Any]]:
    return read_jsonl(Path(run_dir) / DECISIONS)


def active(run_dir: Path) -> List[Dict[str, Any]]:
    """Decisions that have not been reverted, oldest first. A later answer to the same issue replaces the earlier."""
    records = history(run_dir)
    reverted = {r["reverts"] for r in records if r.get("action") == "revert"}
    latest: Dict[str, Dict[str, Any]] = {}
    for r in records:
        if r.get("action") != "revert" and r["id"] not in reverted:
            latest.pop(r["issue"], None)
            latest[r["issue"]] = r
    return list(latest.values())


def record(run_dir: Path, issue: str, option: str, *, kind: str = "", entity: str = "",
           payload: Optional[Dict[str, Any]] = None, note: str = "", channel: str = "agent",
           curator: Optional[str] = None) -> Dict[str, Any]:
    rec = {
        "id": f"d{len(history(run_dir)) + 1:04d}", "action": "decide", "issue": issue, "kind": kind,
        "entity": entity, "option": option, "payload": payload or {}, "note": note, "channel": channel,
        "curator": curator or os.environ.get("HG_CURATOR") or "unknown", "at": now(),
    }
    _append(Path(run_dir) / DECISIONS, rec)
    log_event(run_dir, f"Decided {issue}: {option}", decision=rec["id"])
    return rec


def revert(run_dir: Path, decision_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Revert one decision (the latest active one by default). Returns the reverted record, or None."""
    live = active(run_dir)
    target = next((d for d in live if d["id"] == decision_id), None) if decision_id else (live[-1] if live else None)
    if target is None:
        return None
    _append(Path(run_dir) / DECISIONS, {
        "id": f"d{len(history(run_dir)) + 1:04d}", "action": "revert", "reverts": target["id"], "at": now()})
    log_event(run_dir, f"Reverted {target['id']} ({target['issue']}: {target['option']})")
    return target
