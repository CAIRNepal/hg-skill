"""Entity-to-source evidence links and the rights that follow from them.

Why this exists: ingestion (Stage 0) gives every chunk of the source an id, an `evidence_span`, a
`sensitivity` tier and a `license` (00_preprocessed.json). The extraction schema is generated from the
ontology and forbids extra properties, so an extracted entity cannot carry those fields itself. The
extraction agent therefore records which chunks each entity came from in a sidecar, `01_evidence.json`:

    {"links": {"heritageGraph:struct-nyatapola": ["chunk-001", {"chunk_id": "chunk-004", "quote": "..."}]}}

An entity's evidence is its chunks' spans; its sensitivity is the MOST restrictive tier among them; its
license is the set of its chunks' licenses. An entity with no link is not assumed public: when any chunk
of the run is restricted, it takes the most restrictive tier present in the run (basis "inferred-from-run"),
because an unlinked entity might have come from that chunk.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

EVIDENCE_LINKS_FILE = "01_evidence.json"
PREPROCESSED_FILE = "00_preprocessed.json"

# Ascending restriction. Matches ALLOWED_SENSITIVITIES in the ingest scripts.
TIERS = ("public", "guthi-internal", "restricted-sacred")


def tier_rank(tier: Optional[str]) -> int:
    t = tier or "public"
    if t not in TIERS:
        raise ValueError(f"unknown sensitivity tier {t!r}; allowed: {list(TIERS)}")
    return TIERS.index(t)


def most_restrictive(tiers: Iterable[Optional[str]]) -> str:
    return TIERS[max((tier_rank(t) for t in tiers), default=0)]


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_chunks(run_dir: Path) -> Dict[str, Dict[str, Any]]:
    """{chunk_id: ingested item} from 00_preprocessed.json (empty when absent)."""
    p = Path(run_dir) / PREPROCESSED_FILE
    if not p.is_file():
        return {}
    items = _read_json(p).get("items") or []
    return {str(it["chunk_id"]): it for it in items if isinstance(it, dict) and it.get("chunk_id")}


def load_links(run_dir: Path) -> Dict[str, List[str]]:
    """{entity id: [chunk ids]} from 01_evidence.json (empty when absent). Raises ValueError if malformed."""
    p = Path(run_dir) / EVIDENCE_LINKS_FILE
    if not p.is_file():
        return {}
    try:
        raw = _read_json(p)
    except ValueError as exc:
        raise ValueError(f"{EVIDENCE_LINKS_FILE} is not valid JSON: {exc}") from exc
    links = raw.get("links") if isinstance(raw, dict) else None
    if not isinstance(links, dict):
        raise ValueError(f'{EVIDENCE_LINKS_FILE} must be {{"links": {{entity_id: [chunk_id, ...]}}}}')
    out: Dict[str, List[str]] = {}
    for eid, refs in links.items():
        if not isinstance(refs, list):
            raise ValueError(f"{EVIDENCE_LINKS_FILE}: links[{eid!r}] must be a list of chunk ids")
        ids = []
        for ref in refs:
            cid = ref.get("chunk_id") if isinstance(ref, dict) else ref
            if not isinstance(cid, str) or not cid:
                raise ValueError(f"{EVIDENCE_LINKS_FILE}: links[{eid!r}] has an entry without a chunk id: {ref!r}")
            ids.append(cid)
        out[str(eid)] = ids
    return out


def link_errors(links: Dict[str, List[str]], entity_ids: Iterable[str], chunk_ids: Iterable[str],
                have_chunks: bool = True) -> List[str]:
    """Referential errors: a link to an entity not in the Container, or to a chunk not in the ingest output."""
    entities, chunks = set(entity_ids), set(chunk_ids)
    errs = []
    for eid, cids in sorted(links.items()):
        if eid not in entities:
            errs.append(f"{EVIDENCE_LINKS_FILE}: link for undeclared entity '{eid}'")
        if have_chunks:
            for cid in cids:
                if cid not in chunks:
                    errs.append(f"{EVIDENCE_LINKS_FILE}: '{eid}' cites unknown chunk '{cid}'")
    return errs


def iter_entities(extracted: Dict[str, Any]):
    """(collection, item) for every entity with an id in the Container."""
    for col, items in extracted.items():
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and item.get("id"):
                    yield col, item


def resolve(run_dir: Path, extracted: Dict[str, Any]) -> Dict[str, Any]:
    """Per-entity evidence and rights for a run.

    Returns {"evidence": [...], "rights": [...], "unlinked": [ids], "restricted": [ids],
             "restricted_distribution": bool, "run_floor": tier}.
    Inline `evidence_span` / `sensitivity` / `license` on an entity (hand-built Containers) are honoured
    as a fallback and combined with its linked chunks.
    """
    run_dir = Path(run_dir)
    chunks = load_chunks(run_dir)
    links = load_links(run_dir)
    run_floor = most_restrictive(c.get("sensitivity") for c in chunks.values())

    evidence, rights, unlinked, restricted = [], [], [], []
    for col, item in iter_entities(extracted):
        eid = str(item["id"])
        original = str((item.get("resolution") or {}).get("original_id") or "")
        cited = links.get(eid) or links.get(original) or []  # Stage 2 may have renamed the entity
        linked = [chunks[c] for c in cited if c in chunks]
        spans = [c["evidence_span"] for c in linked if c.get("evidence_span")]
        tiers = [c.get("sensitivity") for c in linked]
        licenses = {c["license"] for c in linked if c.get("license")}
        basis = "linked" if linked else None

        if item.get("evidence_span"):
            spans.append(item["evidence_span"])
        if item.get("sensitivity"):
            tiers.append(item["sensitivity"])
            basis = basis or "inline"
        if item.get("license"):
            licenses.add(item["license"])
        if item.get("evidence_span") or item.get("sensitivity") or item.get("license"):
            basis = basis or "inline"

        if not linked and not item.get("sensitivity"):
            if eid not in links and original not in links and chunks:
                unlinked.append(eid)
            if run_floor != "public":
                tiers.append(run_floor)
                basis = "inferred-from-run"

        sensitivity = most_restrictive(tiers)
        if spans:
            evidence.append({"id": eid, "collection": col, "evidence_span": spans[0], "spans": spans,
                             "chunk_ids": cited})
        if sensitivity != "public" or licenses:
            rights.append({"id": eid, "collection": col, "sensitivity": sensitivity,
                           "license": "|".join(sorted(licenses)), "basis": basis or "default"})
        if sensitivity != "public":
            restricted.append(eid)

    return {"evidence": evidence, "rights": rights, "unlinked": unlinked, "restricted": restricted,
            "restricted_distribution": bool(restricted), "run_floor": run_floor}
