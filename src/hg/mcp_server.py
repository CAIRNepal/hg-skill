"""`hg mcp`: a thin stdio MCP server over the CLI functions, for chat apps that cannot run commands."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from hg import checks, review
from hg import decisions as dl


def _schema(**props):
    return {"type": "object", "properties": {k: {"type": "string", "description": v} for k, v in props.items()},
            "required": [k for k in props if k != "note"]}


RUN = "Path to the run directory"
TOOLS = {
    "run_status": ("Stage, open questions and the next step of a run", _schema(run=RUN),
                   lambda a: review.status(Path(a["run"]))),
    "next_issue": ("The next question to ask the contributor, with evidence and options", _schema(run=RUN),
                   lambda a: next(iter(review.open_issues(Path(a["run"]))), {"done": True})),
    "decide": ("Record the contributor's answer. Only pass an answer the contributor actually gave.",
               _schema(run=RUN, issue="Issue id", option="Option key", note="Why"),
               lambda a: review.decide(Path(a["run"]), a["issue"], a["option"], note=a.get("note", ""))),
    "undo": ("Revert the latest decision", _schema(run=RUN), lambda a: dl.revert(Path(a["run"])) or {}),
    "completeness": ("The completion checklist. Signing off is done by the contributor in `hg ui` or a terminal.",
                     _schema(run=RUN), lambda a: {"checklist": review.checklist(Path(a["run"]))}),
}


def handle(message: dict):
    method, ident = message.get("method"), message.get("id")
    if ident is None:
        return None
    reply = {"jsonrpc": "2.0", "id": ident}
    if method == "initialize":
        reply["result"] = {"protocolVersion": message["params"].get("protocolVersion", "2025-06-18"),
                           "capabilities": {"tools": {}}, "serverInfo": {"name": "hg-local", "version": "1"}}
    elif method == "tools/list":
        reply["result"] = {"tools": [{"name": n, "description": d, "inputSchema": s} for n, (d, s, _) in TOOLS.items()]}
    elif method == "tools/call":
        try:
            fn = TOOLS[message["params"]["name"]][2]
            out, failed = fn(message["params"].get("arguments", {})), False
        except (KeyError, ValueError, OSError) as exc:
            out, failed = {"error": str(exc)}, True
        reply["result"] = {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, default=str)}],
                           "isError": failed}
    elif method == "ping":
        reply["result"] = {}
    else:
        reply["error"] = {"code": -32601, "message": f"Unknown method {method}"}
    return reply


def serve(stdin=None, stdout=None) -> None:
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    for line in stdin:
        try:
            reply = handle(json.loads(line))
        except ValueError:
            continue
        if reply is not None:
            stdout.write((json.dumps(reply, ensure_ascii=False) + "\n").encode("utf-8"))
            stdout.flush()
