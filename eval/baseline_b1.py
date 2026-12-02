"""B1 baseline (E4): B0 plus top-k Stage 2 mirror candidates and a SHACL repair loop (#72). Extends B0 without modifying it.

Public API (for #74):
    generate_b1(text, llm, card=None, mirror=None, max_rounds=3, candidates_per_mention=5,
                mention_finder=find_mentions, validator=None) -> B1Result(turtle, metadata)
    run_b1(benchmark_dir, out_dir, llm, mirror=None, max_rounds=3, ...) -> {doc_id: B1Result}
        writes <doc_id>.ttl and <doc_id>.meta.json, scoreable by `hg eval score --system <out_dir>`.
    candidate_block(text, mirror, limit, mention_finder) -> str     same lookup as Stage 2 (mirror.find_candidate_entities)
    repair_prompt(base_prompt, draft, report) -> str

`mirror` is an OxigraphMirror, a snapshot path, or None (no candidate block). `llm` is the B0 `LLMClient`.
Metadata: condition, model_id, settings, card_sha256, mirror_source, max_rounds, attempts (LLM calls),
rounds[] {round, prompt_sha256, draft_sha256, conforms, vacuous, violations, parse_error}, stopped
("conformant" | "max_rounds"). The final turtle is the last draft. No network calls.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from eval.baseline_b0 import LLMClient, _sha, build_ontology_card, default_prompt, extract_turtle

_MENTION = re.compile(r"\b[A-Z][\w'-]+(?:\s+[A-Z][\w'-]+)*")


def find_mentions(text: str) -> list:
    """Deterministic mention heuristic: runs of capitalised words (order-preserving, de-duplicated)."""
    seen = []
    for m in _MENTION.findall(text):
        if m not in seen:
            seen.append(m)
    return seen


def _load(mirror):
    if mirror is None:
        return None
    from hg.mirror import load_mirror
    return load_mirror(mirror)


def candidate_block(text: str, mirror, limit: int = 5, mention_finder: Callable = find_mentions) -> str:
    m = _load(mirror)
    if m is None:
        return ""
    lines = []
    for mention in mention_finder(text):
        for c in m.find_candidate_entities(label=mention, limit=limit):
            lines.append(f'- "{mention}" -> <{c["uri"]}> label="{c["label"]}" type={c["type"]} score={c["score"]}')
    if not lines:
        return ""
    return ("=== CANDIDATE EXISTING ENTITIES (reuse the URI when a mention is the same entity) ===\n"
            + "\n".join(lines) + "\n")


def repair_prompt(base_prompt: str, draft: str, report: dict) -> str:
    if report.get("parse_error"):
        problems = f"- Turtle syntax error: {report['parse_error']}"
    else:
        problems = "\n".join(f"- {v.get('focusNode')} {v.get('path') or ''} [{v.get('constraint')}]: {v.get('message')}"
                             for v in report.get("violations", []))
        if report.get("vacuous"):
            problems += "\n- Graph is vacuous: no heritageGraph: instances matched any shape."
    return (f"{base_prompt}\n=== PREVIOUS DRAFT ===\n{draft.strip()}\n"
            f"=== SHACL VIOLATIONS ===\n{problems or '- (none reported)'}\n"
            "Fix every violation above. Output ONLY the full corrected Turtle.\n")


def _validate(turtle: str) -> dict:
    from rdflib import Graph
    from eval.triples import shacl_report
    g = Graph()
    try:
        g.parse(data=turtle, format="turtle")
    except Exception as exc:  # noqa: BLE001 - any parser failure is a repairable violation
        return {"conforms": False, "vacuous": False, "violations": [], "parse_error": str(exc)[:500]}
    return shacl_report(g)


@dataclass
class B1Result:
    turtle: str
    metadata: dict = field(default_factory=dict)


def generate_b1(document_text: str, llm: LLMClient, card: Optional[str] = None, mirror=None,
                max_rounds: int = 3, candidates_per_mention: int = 5,
                mention_finder: Callable = find_mentions,
                validator: Optional[Callable[[str], dict]] = None) -> B1Result:
    card = build_ontology_card() if card is None else card
    validator = validator or _validate
    m = _load(mirror)
    base = default_prompt(document_text, card)
    cands = candidate_block(document_text, m, candidates_per_mention, mention_finder)
    if cands:
        base = base.replace("=== DOCUMENT ===", cands + "=== DOCUMENT ===", 1)
    started = datetime.now(timezone.utc).isoformat()
    prompt, rounds, stopped, turtle = base, [], "max_rounds", ""
    for i in range(max_rounds + 1):
        turtle = extract_turtle(llm.complete(prompt))
        rep = validator(turtle)
        ok = bool(rep.get("conforms")) and not rep.get("vacuous")
        rounds.append({"round": i, "prompt_sha256": _sha(prompt), "draft_sha256": _sha(turtle),
                       "conforms": ok, "vacuous": bool(rep.get("vacuous")),
                       "violations": len(rep.get("violations", [])), "parse_error": rep.get("parse_error")})
        if ok:
            stopped = "conformant"
            break
        if i < max_rounds:
            prompt = repair_prompt(base, turtle, rep)
    return B1Result(turtle, {
        "condition": "B1", "model_id": llm.model_id, "settings": dict(llm.settings),
        "card_sha256": _sha(card), "base_prompt_sha256": _sha(base),
        "mirror_source": str(m.source_path) if m is not None else None,
        "max_rounds": max_rounds, "candidates_per_mention": candidates_per_mention,
        "attempts": len(rounds), "rounds": rounds, "stopped": stopped,
        "started_at": started, "finished_at": datetime.now(timezone.utc).isoformat(),
    })


def run_b1(benchmark_dir, out_dir, llm: LLMClient, mirror=None, max_rounds: int = 3, **kw) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    card = build_ontology_card()
    m = _load(mirror)
    results = {}
    for d in sorted(p for p in Path(benchmark_dir).iterdir() if (p / "source.txt").is_file()):
        res = generate_b1((d / "source.txt").read_text(encoding="utf-8"), llm, card, m, max_rounds, **kw)
        (out / f"{d.name}.ttl").write_text(res.turtle, encoding="utf-8")
        (out / f"{d.name}.meta.json").write_text(json.dumps(res.metadata, indent=2), encoding="utf-8")
        results[d.name] = res
    return results
