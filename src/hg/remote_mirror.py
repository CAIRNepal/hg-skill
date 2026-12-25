"""Build a local mirror from the public HeritageGraph MCP endpoint, for while no snapshot is published.

Results mark IRIs but drop literal datatypes: coordinates get theirs back, other literals stay plain.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, List, Optional

from hg.cache import MANIFEST_RELPATH, resolve_cache_dir

ENDPOINT = "https://heritagegraph.cair-nepal.org/mcp"
PAGE = 500
WKT = "http://www.opengis.net/ont/geosparql#wktLiteral"


def _rpc(session, url: str, message: dict) -> Optional[dict]:
    response = session.post(url, json=message, timeout=60)
    response.raise_for_status()
    if response.headers.get("mcp-session-id"):
        session.headers["Mcp-Session-Id"] = response.headers["mcp-session-id"]
    if "id" not in message:
        return None
    body = response.content.decode("utf-8")
    if "text/event-stream" in response.headers.get("content-type", ""):
        body = "".join(line[5:].strip() for line in body.splitlines() if line.startswith("data:"))
    reply = json.loads(body)
    if "error" in reply:
        raise RuntimeError(f"MCP error: {reply['error']}")
    return reply["result"]


def fetch_triples(url: str = ENDPOINT, session: Any = None) -> List[list]:
    """Every public triple as [subject, predicate, object, object_is_iri].

    The server caps each response, so results are paged and the total is checked against its own count:
    a partial mirror would let duplicates through unnoticed.
    """
    if session is None:
        import requests

        session = requests.Session()
    session.headers.update({"Accept": "application/json, text/event-stream"})
    _rpc(session, url, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "hg-cli", "version": "1"}}})
    _rpc(session, url, {"jsonrpc": "2.0", "method": "notifications/initialized"})

    def query(sparql: str, **arguments: Any) -> dict:
        result = _rpc(session, url, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "hg_sparql", "arguments": {"query": sparql, **arguments}}})
        data = result.get("structuredContent", {}).get("result")
        if data is None:
            data = json.loads(result["content"][0]["text"])
        return data

    def term(value: Any) -> tuple:
        return (value["iri"], True) if isinstance(value, dict) else (str(value), False)

    total = int(term(query("SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }")["rows"][0]["n"])[0])
    triples, offset = [], 0
    while offset is not None:
        data = query("SELECT ?s ?p ?o WHERE { ?s ?p ?o } ORDER BY ?s ?p ?o", limit=PAGE, offset=offset)
        for row in data["rows"]:
            triples.append([term(row["s"])[0], term(row["p"])[0], *term(row["o"])])
        offset = data.get("page", {}).get("next_offset")
    if len(triples) != total:
        raise RuntimeError(f"Got {len(triples)} of {total} triples; not saving a partial mirror")
    return triples


def to_ntriples(triples: List[list]) -> str:
    lines = []
    for s, p, o, is_iri in triples:
        if not str(s).startswith("http"):
            continue  # blank nodes cannot be matched against anyway
        if is_iri:
            obj = f"<{o}>"
        else:
            obj = json.dumps(str(o), ensure_ascii=False)
            if str(o).startswith(("POINT", "POLYGON", "LINESTRING")):
                obj += f"^^<{WKT}>"
        lines.append(f"<{s}> <{p}> {obj} .")
    return "\n".join(sorted(lines)) + "\n"


def is_endpoint_mirror(cache_dir=None) -> bool:
    manifest = resolve_cache_dir(cache_dir) / MANIFEST_RELPATH
    try:
        return "source" in json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False


def sync_from_endpoint(cache_dir=None, url: str = ENDPOINT, session: Any = None) -> Path:
    """Write the snapshot and manifest where `resolve_mirror_snapshot` expects them."""
    from run_workspace import atomic_write_bytes, atomic_write_json

    from hg.decisions import now

    triples = fetch_triples(url, session)
    if not triples:
        raise RuntimeError("The endpoint returned no triples; not replacing the mirror")
    folder = resolve_cache_dir(cache_dir) / MANIFEST_RELPATH.parent
    folder.mkdir(parents=True, exist_ok=True)
    payload = to_ntriples(triples).encode("utf-8")
    snapshot = folder / "public-endpoint.nt"
    atomic_write_bytes(snapshot, payload)
    atomic_write_json(folder / MANIFEST_RELPATH.name, {
        "timestamp": now(), "entity_count": len({t[0] for t in triples}), "snapshot_file": snapshot.name,
        "checksum": "sha256:" + hashlib.sha256(payload).hexdigest(), "source": url})
    return snapshot
