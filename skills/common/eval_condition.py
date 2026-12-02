"""Eval conditions (ablations) recorded in the Run Manifest, plus eval-mode isolation.

A run is in eval mode once a condition has been set (manifest["eval"]). In eval mode Stage 2
refuses interactive write-back to curated-links.csv so test answers cannot leak into gazetteers.

Public API: CONDITIONS, EvalModeError, set_condition(run_dir, name), get_condition(run_dir) -> dict | None.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Union

from run_workspace import RunWorkspace

# mirror/gazetteers: Stage 2 may use them; stage1_feedback: validator shows errors to the agent.
CONDITIONS: Dict[str, Dict[str, bool]] = {
    "Full": {"mirror": True, "gazetteers": True, "stage1_feedback": True},
    "A-noKG": {"mirror": False, "gazetteers": False, "stage1_feedback": True},
    "A-noFeedback": {"mirror": True, "gazetteers": True, "stage1_feedback": False},
}


class EvalModeError(RuntimeError):
    """An action that eval mode forbids (e.g. gazetteer write-back)."""


def set_condition(run_dir: Union[str, Path], name: str) -> Dict[str, Any]:
    if name not in CONDITIONS:
        raise ValueError(f"Unknown eval condition {name!r}; choose from {', '.join(CONDITIONS)}")
    ws = RunWorkspace.find(run_dir)
    record = {"condition": name, "mode": True, **CONDITIONS[name], "gazetteer_writeback": False}
    m = ws.load_manifest()
    m["eval"] = record
    ws.save_manifest(m)
    return record


def get_condition(run_dir: Union[str, Path]) -> Optional[Dict[str, Any]]:
    try:
        return RunWorkspace.find(run_dir).load_manifest().get("eval")
    except Exception:
        return None
