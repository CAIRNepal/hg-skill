"""B0 baseline (E4): an LLM writes Turtle directly from a document and an ontology card (#70).

Public API:
    build_ontology_card(schema_path=...) -> str          deterministic card from schemas/HeritageGraph.yaml
    generate_turtle(text, llm, card=None, prompt_builder=None) -> B0Result(turtle, metadata)
    run_b0(benchmark_dir, out_dir, llm, ...)             writes <doc_id>.ttl (+ <doc_id>.meta.json) for `hg eval score --system`

LLM adapter point: implement `LLMClient` (model_id, settings, complete(prompt) -> str) around a real provider
elsewhere; tests pass a stub. This module makes no network calls.

Seam for B1 (#72, SHACL repair loop): call `generate_turtle` for the first draft, then call it again (or
`llm.complete` directly) with a `prompt_builder` that appends the SHACL violations; reuse `extract_turtle`
and `B0Result.metadata`. `default_prompt` is the prompt hook.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional, Protocol

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA = REPO_ROOT / "schemas" / "HeritageGraph.yaml"


class LLMClient(Protocol):
    model_id: str
    settings: dict          # e.g. {"temperature": 0.0, "max_tokens": 4096}, recorded with every output
    # Optional: `seed` (attribute or settings["seed"]) for providers that accept one; eval.runner records it.

    def complete(self, prompt: str) -> str: ...


PromptBuilder = Callable[[str, str], str]   # (document_text, card) -> prompt


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_ontology_card(schema_path=SCHEMA) -> str:
    """Compact, deterministic text card: namespaces, enums, concrete classes with slots (range, cardinality)."""
    import yaml
    spec = yaml.safe_load(Path(schema_path).read_text(encoding="utf-8"))
    slots = spec.get("slots") or {}
    pfx = spec.get("prefixes") or {}
    lines = [f"# {spec.get('name')} v{spec.get('version')}", "## Prefixes"]
    lines += [f"@prefix {k}: <{v}> ." for k, v in sorted(pfx.items())]
    lines.append("## Enumerations (use the value name as the literal)")
    for name, e in sorted((spec.get("enums") or {}).items()):
        lines.append(f"{name}: " + ", ".join(sorted((e.get("permissible_values") or {}).keys())))
    lines.append("## Classes (property: range) -- property URI in brackets")
    for cname, c in sorted((spec.get("classes") or {}).items()):
        if c.get("abstract") or c.get("mixin"):
            continue
        usage = c.get("slot_usage") or {}
        head = f"{cname} <{c.get('class_uri', cname)}>"
        if c.get("is_a"):
            head += f" is_a {c['is_a']}"
        lines.append(head)
        for s in c.get("slots") or []:
            d = {**(slots.get(s) or {}), **(usage.get(s) or {})}
            flags = "".join([" multivalued" if d.get("multivalued") else "", " required" if d.get("required") else ""])
            lines.append(f"  {s}: {d.get('range', spec.get('default_range', 'string'))}{flags} <{d.get('slot_uri', s)}>")
    return "\n".join(lines) + "\n"


def default_prompt(document_text: str, card: str) -> str:
    return (
        "You are encoding cultural heritage records as RDF Turtle using the HeritageGraph ontology below.\n"
        "Read the document and output ONLY valid Turtle (declare all prefixes). Mint URIs in the "
        "heritageGraph: namespace, give every entity an rdfs:label, use only classes and properties from "
        "the card, and do not invent facts absent from the document.\n\n"
        f"=== ONTOLOGY CARD ===\n{card}\n=== DOCUMENT ===\n{document_text}\n=== END ===\n"
    )


_FENCE = re.compile(r"```(?:turtle|ttl)?[ \t]*\n(.*?)```", re.S | re.I)


def extract_turtle(reply: str) -> str:
    m = _FENCE.search(reply)
    return (m.group(1) if m else reply).strip() + "\n"


@dataclass
class B0Result:
    turtle: str
    metadata: dict = field(default_factory=dict)


def generate_turtle(document_text: str, llm: LLMClient, card: Optional[str] = None,
                    prompt_builder: Optional[PromptBuilder] = None) -> B0Result:
    card = build_ontology_card() if card is None else card
    prompt = (prompt_builder or default_prompt)(document_text, card)
    started = datetime.now(timezone.utc).isoformat()
    reply = llm.complete(prompt)
    return B0Result(extract_turtle(reply), {
        "condition": "B0",
        "model_id": llm.model_id,
        "settings": dict(llm.settings),
        "prompt_sha256": _sha(prompt),
        "card_sha256": _sha(card),
        "started_at": started,
        "finished_at": datetime.now(timezone.utc).isoformat(),
    })


def run_b0(benchmark_dir, out_dir, llm: LLMClient, prompt_builder: Optional[PromptBuilder] = None) -> dict:
    """Run B0 over every benchmark document (subdirectory with source.txt); returns {doc_id: B0Result}."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    card = build_ontology_card()
    results = {}
    for d in sorted(p for p in Path(benchmark_dir).iterdir() if (p / "source.txt").is_file()):
        res = generate_turtle((d / "source.txt").read_text(encoding="utf-8"), llm, card, prompt_builder)
        (out / f"{d.name}.ttl").write_text(res.turtle, encoding="utf-8")
        (out / f"{d.name}.meta.json").write_text(json.dumps(res.metadata, indent=2), encoding="utf-8")
        results[d.name] = res
    return results
