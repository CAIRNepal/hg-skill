"""Show the allowed fields of a class, so nobody invents terms."""
from __future__ import annotations

import difflib
import json
from pathlib import Path
from typing import Any, Dict

SCHEMA = Path(__file__).resolve().parents[2] / "skills" / "01_heritage-extract" / "assets" / "extraction.schema.json"


def describe(name: str) -> Dict[str, Any]:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    defs = schema.get("$defs") or schema.get("definitions") or {}
    collections = {}
    for col, spec in schema.get("properties", {}).items():
        items = spec.get("items") or {}
        ref = items.get("$ref") or next((o["$ref"] for o in items.get("anyOf", []) if "$ref" in o), "")
        if ref:
            collections[col] = ref.rsplit("/", 1)[-1]
    name = collections.get(name, name)
    if name not in defs:
        close = difflib.get_close_matches(name, list(defs) + list(collections), n=3, cutoff=0.4)
        raise ValueError(f"No class '{name}'." + (f" Did you mean: {', '.join(close)}?" if close else ""))
    spec = defs[name]
    fields = {}
    for field, p in spec.get("properties", {}).items():
        options = [p] + p.get("anyOf", [])
        target = next((o["$ref"].rsplit("/", 1)[-1] for o in options + [p.get("items", {})] if "$ref" in o), None)
        enum = (defs.get(target) or {}).get("enum")
        fields[field] = {
            "type": target or p.get("type"), "many": "array" in str(p.get("type")),
            "required": field in spec.get("required", []), **({"values": enum} if enum else {})}
    example = {f: f"<{v['type']}>" for f, v in fields.items() if v["required"]}
    return {"class": name, "collection": [c for c, d in collections.items() if d == name], "fields": fields,
            "example": {**example, "id": "heritageGraph:..."}}
