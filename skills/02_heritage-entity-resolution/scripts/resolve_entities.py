#!/usr/bin/env python3
"""Deterministic and interactive entity resolution runner for Stage 2 of HeritageGraph pipeline.

Reconciles entities from 01_extracted.json against gazetteers and public authorities,
stages ambiguous or unlinked entities into 02_review_queue.json, supports interactive
human curation via --interactive, and writes 02_resolved.json into the active RunWorkspace.
Aligned with ADR-0003, ADR-0006 (review queue) and ADR-0007 (Stage 2 owns entity identity).
"""
import argparse
from contextlib import nullcontext
from types import SimpleNamespace
import csv
import json
import re
import sys
import unicodedata
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[3]
COMMON_DIR = REPO_ROOT / "skills" / "common"
SCRIPTS_DIR = Path(__file__).resolve().parent
SRC_DIR = REPO_ROOT / "src"

for d in (COMMON_DIR, SCRIPTS_DIR, SRC_DIR):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

# run_workspace lives in skills/common, which is put on sys.path above; it is required.
from run_workspace import RunWorkspace, atomic_write_json

try:
    from hg.mirror import OxigraphMirror, load_mirror
except ImportError:
    from lookup_mirror import OxigraphMirror, load_mirror

from gazetteer_match import fold, load_gazetteers
from hg import apply as curation
from hg import decisions as decision_log
from hg.apply import PROJECT_PREFIXES


def slugify(text: str) -> str:
    """Stable, URI-safe slug."""
    text = unicodedata.normalize("NFC", str(text)).casefold().strip()
    kept = []
    for ch in text:
        cat = unicodedata.category(ch)
        if ch.isspace():
            kept.append("-")
        elif cat[0] in "LMN" or ch == "-":
            kept.append(ch)
    slug = re.sub(r"-+", "-", "".join(kept)).strip("-")
    return urllib.parse.quote(slug or "unnamed", safe="-")


def fetch_candidates(
    label: str,
    kind: str,
    context: str = "",
    gazetteers_dir: Optional[Path] = None,
    query_network: bool = True,
    limit: int = 5,
    mirror: Optional[Any] = None,
    errors: Optional[List[Dict[str, str]]] = None,
) -> List[Dict[str, Any]]:
    """Fetch and deduplicate candidate URIs from mirror, gazetteers, Wikidata, Getty and LUX.

    A lookup that fails (network down, timeout, bad response) is appended to `errors` as
    {"source", "error"}, so the review queue can tell "no candidates" apart from "lookup failed".
    Candidate `confidence` values are fixed rule priors per source, not calibrated probabilities.
    """
    if errors is None:
        errors = []
    candidates: List[Dict[str, Any]] = []
    seen_uris = set()

    def add(uri, **fields):
        if uri and uri not in seen_uris:
            candidates.append({"uri": uri, **fields})
            seen_uris.add(uri)

    def failed(source, exc):
        errors.append({"source": source, "error": f"{type(exc).__name__}: {exc}"})

    # 0. Local Oxigraph KG mirror
    if mirror is not None:
        try:
            for mc in mirror.find_candidate_entities(label=label, entity_type=kind, limit=limit):
                add(mc["uri"], label=mc.get("label", label), source=mc.get("source", "kg_mirror"),
                    description=f"Local KG mirror match ({mc.get('match_type', 'exact')})",
                    confidence=mc.get("score", 0.95), match_type=mc.get("match_type", "close"))
        except Exception as exc:
            failed("kg_mirror", exc)

    # 1. Local gazetteers
    if gazetteers_dir and gazetteers_dir.exists():
        for h in load_gazetteers(gazetteers_dir).get(fold(label), []):
            add(h.get("uri"), label=h.get("label", label), source=h.get("gazetteer", "local-gazetteer"),
                description=h.get("context", ""),
                confidence=0.95 if h.get("kind") == kind else 0.80)

    if not query_network:
        return candidates

    # 2. Wikidata
    try:
        from lookup_wikidata import query_wikidata
        for h in query_wikidata(label, limit=limit, timeout=4):
            add(h["uri"], label=h.get("label", label), source="wikidata",
                description=h.get("description", ""), confidence=0.85)
    except Exception as exc:
        failed("wikidata", exc)

    # 3. Getty
    if kind in ("material", "technique", "concept", "structure", "person", "place"):
        vocab = "aat" if kind in ("material", "technique", "concept") else ("ulan" if kind == "person" else "tgn")
        try:
            from lookup_getty import query_getty
            for b in query_getty(label, vocab=vocab, limit=limit, timeout=4):
                add(b["uri"], label=b.get("label", label), source=f"getty-{vocab}",
                    description="", confidence=0.85)
        except Exception as exc:
            failed(f"getty-{vocab}", exc)

    # 4. Yale LUX
    try:
        from lookup_lux import query_lux
        for h in query_lux(label, kind=kind, limit=limit, timeout=4):
            add(h["uri"], label=h.get("label", label), source="lux",
                description=h.get("description", ""), confidence=h.get("confidence", 0.85))
    except Exception as exc:
        failed("lux", exc)

    return candidates


# Kinds where one name routinely denotes several entities (dozens of "Narayan Mandir", many
# "Balkumari Temple"s, recurring personal and Guthi names). A lone label hit is not enough here:
# the gazetteer row and the mention must also share a context word.
HOMONYM_PRONE_KINDS = {"structure", "object", "person", "group", "event"}

# Words that say what kind of thing something is, or where in the valley, without telling two
# same-named entities apart. They never count as context agreement.
GENERIC_CONTEXT_WORDS = {
    "temple", "mandir", "shrine", "stupa", "chaitya", "guthi", "jatra", "festival", "square",
    "durbar", "city", "town", "valley", "kathmandu", "nepal", "the", "of", "in", "at", "and", "a",
    "an", "to", "for", "on", "with", "by", "is", "was",
}

CURATED_GAZETTEER = "curated-links.csv"


def context_words(text: str) -> set:
    return {w for w in re.findall(r"\w+", fold(text or "")) if w not in GENERIC_CONTEXT_WORDS}


def gazetteer_decision(hits: List[Dict[str, Any]], kind: str, context: str) -> Dict[str, Any]:
    """Decide whether gazetteer label hits justify an automatic link.

    Returns {"hit": row|None, "reason": str}. Rules, in order:
      - only rows of the same kind count (a row with no kind is a candidate, never an auto-link);
      - a human-curated row (curated-links.csv) for the label links, provided it is unique;
      - otherwise exactly one same-kind row must remain, and for homonym-prone kinds the mention's
        context must share at least one non-generic word with the row's context.
    """
    same_kind = [h for h in hits if h.get("kind") == kind]
    curated = [h for h in same_kind if h.get("gazetteer") == CURATED_GAZETTEER]
    if len(curated) == 1:
        # A human decision is about one particular entity: it carries over only where the context agrees.
        mine, theirs = context_words(context), context_words(curated[0].get("context", ""))
        if kind in HOMONYM_PRONE_KINDS and mine and theirs and not (mine & theirs):
            return {"hit": None, "reason": "human-curated entry was made in a different context (homonym risk)"}
        return {"hit": curated[0], "reason": "human-curated gazetteer entry"}
    if len(same_kind) != 1:
        reason = "no same-kind gazetteer entry" if not same_kind else f"{len(same_kind)} same-kind gazetteer entries"
        return {"hit": None, "reason": reason}
    hit = same_kind[0]
    if kind in HOMONYM_PRONE_KINDS and not (context_words(context) & context_words(hit.get("context", ""))):
        return {"hit": None, "reason": "label matches one gazetteer entry but no context agrees (homonym risk)"}
    return {"hit": hit, "reason": "unique same-kind gazetteer entry"}


def is_project_uri(uri: str, base: str) -> bool:
    return bool(uri) and str(uri).startswith(base)


def adopt_canonical_ids(data: Dict[str, Any], base: str) -> Dict[str, str]:
    """Reuse before mint: an entity linked to an existing HeritageGraph IRI (a KG mirror hit, or a
    curator choosing one) takes that IRI as its id, and every reference to its old id in the
    Container is rewritten. Links to external authorities (Wikidata, Getty, LUX) never replace the
    id; the mapper emits them as skos matches instead.

    Returns {old_id: canonical_iri}. The old id is kept in resolution.original_id.
    """
    prefixed = "heritageGraph:"

    def expand(ident: str) -> str:
        return base + ident[len(prefixed):] if ident.startswith(prefixed) else ident

    renames: Dict[str, str] = {}
    for col, items in data.items():
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            res = item.get("resolution") or {}
            uri = res.get("uri")
            held_by_hg = "kg_mirror" in str(res.get("source")) or any(
                is_project_uri(uri, p) for p in (base,) + PROJECT_PREFIXES)
            if res.get("status") != "linked" or not uri or not held_by_hg:
                continue
            old = str(item["id"])
            if expand(old) == uri:
                continue
            renames[old] = uri
            item["id"] = uri
            res["original_id"] = old

    if not renames:
        return renames
    # Match references by exact string, in either CURIE or expanded form.
    lookup = dict(renames)
    for old, new in renames.items():
        lookup.setdefault(expand(old), new)

    def rewrite(node):
        """Replace every string equal to a renamed id, at any depth (plain refs, ref lists and
        inlined reference objects {"id": ...}). Exact equality only, so prose is never touched."""
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ("resolution", "evidence"):
                    continue
                if isinstance(v, str):
                    node[k] = lookup.get(v, v)
                else:
                    rewrite(v)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                if isinstance(v, str):
                    node[i] = lookup.get(v, v)
                else:
                    rewrite(v)

    for col, items in data.items():
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    own_id = item.get("id")
                    rewrite(item)
                    item["id"] = own_id  # an entity's own id was set above; never re-map it
    return renames


def resolve_container_entities(
    data: Dict[str, Any],
    gazetteers_dir: Optional[Path] = None,
    base_uri: str = "https://w3id.org/heritagegraph/",
    query_network: bool = True,
    mirror: Optional[Any] = None,
) -> Dict[str, Any]:
    """Attach resolutions to all entities and compile review queue items for unlinked ones.

    Statuses: `linked` (existing KG entity, or a confident external/gazetteer match), `ambiguous`
    (several plausible candidates, or a lone label hit the context does not support; staged for
    review), `local` (nothing found; staged for review). `confidence_basis` says where the number
    comes from: `exact-uri`, `rule-prior` (a fixed per-rule value, not a calibrated probability)
    or `none` (local mints carry no confidence).
    """
    index = load_gazetteers(gazetteers_dir) if gazetteers_dir and gazetteers_dir.exists() else {}
    base = base_uri.rstrip("/") + "/"

    kind_map = {
        "places": "place", "persons": "person", "actors": "group",
        "guthis": "group", "festivals": "event", "ritual_events": "event",
        "materials": "material", "techniques": "technique", "deities": "concept",
        "structures": "structure", "human_made_objects": "object", "iconographic_objects": "object"
    }

    counts = {"linked": 0, "local": 0, "ambiguous": 0}
    review_queue: List[Dict[str, Any]] = []

    def stage_for_review(item, col, label, kind, context, status, rationale):
        slug = slugify(label)
        local_uri = f"{base}{kind}/{slug}"
        item["resolution"] = {
            "uri": local_uri,
            "source": "local-mint",
            "confidence": None,
            "confidence_basis": "none",
            "status": status,
            "rationale": rationale,
        }
        counts[status] += 1
        errors: List[Dict[str, str]] = []
        candidates = fetch_candidates(
            label=label, kind=kind, context=context, gazetteers_dir=gazetteers_dir,
            query_network=query_network, mirror=mirror, errors=errors,
        )
        entry = {
            "id": item.get("id"),
            "collection": col,
            "label": label,
            "kind": kind,
            "context": context,
            "current_uri": local_uri,
            "status": status,
            "reason": rationale,
            "candidates": candidates,
        }
        if errors:
            entry["lookup_errors"] = errors
        review_queue.append(entry)

    for col, default_kind in kind_map.items():
        items = data.get(col)
        if not isinstance(items, list):
            continue

        for item in items:
            if not isinstance(item, dict):
                continue

            label = item.get("name") or item.get("label") or item.get("id", "")
            context = str(item.get("note") or item.get("description") or "")
            item_id = str(item.get("id") or "")
            item_uri = str(item.get("uri") or "")

            # Precedence 1: local Oxigraph mirror of the published KG
            if mirror is not None:
                target_check_uri = (
                    item_uri if (item_uri and mirror.check_exact_uri(item_uri))
                    else (item_id if (item_id and mirror.check_exact_uri(item_id)) else None)
                )
                if target_check_uri:
                    item["resolution"] = {
                        "uri": mirror.get_canonical_uri(target_check_uri),
                        "source": "kg_mirror",
                        "confidence": 1.0,
                        "confidence_basis": "exact-uri",
                        "status": "linked",
                        "match_type": "exact",
                        "rationale": f"Exact URI match in local KG mirror for '{target_check_uri}'",
                    }
                    counts["linked"] += 1
                    continue
                mirror_cands = mirror.find_candidate_entities(label=label, entity_type=default_kind, limit=5)
                exact_matches = [c for c in mirror_cands if c.get("match_type") == "exact"]
                # The same name under another spelling on a second entity makes the name alone unsafe.
                rivals = {c["uri"] for c in mirror_cands if c.get("key_match")} - {c["uri"] for c in exact_matches}
                if len(exact_matches) == 1 and not rivals:
                    cand = exact_matches[0]
                    item["resolution"] = {
                        "uri": cand["uri"],
                        "source": "kg_mirror",
                        "confidence": cand.get("score", 1.0),
                        "confidence_basis": "rule-prior",
                        "status": "linked",
                        "match_type": "exact",
                        "rationale": f"Mirror resolution for '{label}' to existing entity {cand['uri']}",
                    }
                    counts["linked"] += 1
                    continue
                if mirror_cands:
                    stage_for_review(
                        item, col, label, default_kind, context, "ambiguous",
                        f"{len(mirror_cands)} KG mirror candidates for '{label}'; needs human review",
                    )
                    continue

            # Precedence 2: gazetteers (curated links first)
            hits = index.get(fold(label), [])
            decision = gazetteer_decision(hits, default_kind, context)
            hit = decision["hit"]
            if hit is not None:
                curated = hit.get("gazetteer") == CURATED_GAZETTEER
                item["resolution"] = {
                    "uri": hit["uri"],
                    "source": hit.get("gazetteer", "gazetteer"),
                    "confidence": 1.0 if curated else 0.95,
                    "confidence_basis": "human" if curated else "rule-prior",
                    "status": "linked",
                    "match_type": hit.get("match_type", "exact"),
                    "rationale": f"Gazetteer match for '{label}': {decision['reason']}",
                }
                counts["linked"] += 1
            elif hits:
                stage_for_review(item, col, label, default_kind, context, "ambiguous",
                                 f"Gazetteer label hit for '{label}' not accepted: {decision['reason']}")
            else:
                stage_for_review(item, col, label, default_kind, context, "local",
                                 f"No match for '{label}'; local URI proposed, staged for human review")

    return {"data": data, "counts": counts, "review_queue": review_queue}


CURATED_COLUMNS = [
    "uri", "label", "alt_labels", "kind", "context", "match_type",
    # SSSOM-aligned provenance for each human decision
    "curator", "curated_at", "mapping_justification", "source_run",
]


def append_to_curated_gazetteer(
    curated_csv_path: Path,
    uri: str,
    label: str,
    kind: str,
    context: str = "",
    alt_labels: str = "",
    match_type: str = "exact",
    curator: str = "",
    source_run: str = "",
) -> None:
    """Append a human-confirmed mapping to the curated links gazetteer, with who decided it, when,
    and on what basis (SSSOM `author_id`, `mapping_date`, `mapping_justification`). A file written
    with the older 6-column header is upgraded in place."""
    from datetime import datetime, timezone

    curated_csv_path.parent.mkdir(parents=True, exist_ok=True)
    rows: List[Dict[str, str]] = []
    if curated_csv_path.exists() and curated_csv_path.stat().st_size > 0:
        with open(curated_csv_path, encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            if list(reader.fieldnames or []) != CURATED_COLUMNS:
                rows = list(reader)
            else:
                rows = None  # header is current: append only
    row = {
        "uri": uri, "label": label, "alt_labels": alt_labels, "kind": kind, "context": context,
        "match_type": match_type,
        "curator": curator or "unknown",
        "curated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mapping_justification": "semapv:ManualMappingCuration",
        "source_run": source_run,
    }
    if rows is None:
        with open(curated_csv_path, "a", encoding="utf-8", newline="") as f:
            csv.DictWriter(f, fieldnames=CURATED_COLUMNS).writerow(row)
        return
    rows.append(row)
    with open(curated_csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CURATED_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow({c: r.get(c, "") or "" for c in CURATED_COLUMNS})


def interactive_review_session(
    review_queue: List[Dict[str, Any]],
    resolved_data: Dict[str, Any],
    curated_csv_path: Optional[Path] = None,
    allow_writeback: bool = True,
    curator: str = "",
    source_run: str = "",
) -> Dict[str, Any]:
    """Conduct interactive terminal review for unlinked or ambiguous entities."""
    if not review_queue:
        print("Review Queue is empty: all entities resolved.")
        return {"data": resolved_data, "curator_decisions": 0}

    print("\n" + "=" * 60)
    print(f"Human-in-the-Loop Review Queue: {len(review_queue)} item(s) to verify")
    print("=" * 60)

    curator_decisions = 0
    writeback_refused = 0
    resolved_ids = set()

    # Build index of items by ID for quick updating
    id_map = {}
    for col, items in resolved_data.items():
        if isinstance(items, list):
            for it in items:
                if isinstance(it, dict) and "id" in it:
                    id_map[it["id"]] = it

    for idx, item in enumerate(review_queue, 1):
        print(f"\n[{idx}/{len(review_queue)}] {item['kind'].upper()}: '{item['label']}'")
        if item.get("context"):
            print(f"    Context: {item['context']}")
        print(f"    Default Minted URI: {item['current_uri']}")

        candidates = item.get("candidates", [])
        option_idx = 1
        options_map = {}

        if candidates:
            print("    Candidate Matches:")
            for c in candidates:
                desc = f" ({c['description']})" if c.get("description") else ""
                print(f"      [{option_idx}] {c['uri']}{desc} [{c['source']}]")
                options_map[str(option_idx)] = c
                option_idx += 1

        mint_opt = str(option_idx)
        print(f"      [{mint_opt}] Keep Minted Local URI ({item['current_uri']})")
        custom_opt = "c"
        print("      [c] Enter Custom External URI")
        skip_opt = "s"
        print("      [s] Skip for now")

        try:
            choice = input(f"    Choice [1-{option_idx}/c/s]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nInteractive review aborted by user.")
            break

        selected_uri = None
        selected_source = "human-curator"

        if choice in options_map:
            cand = options_map[choice]
            selected_uri = cand["uri"]
            selected_source = f"human-curator ({cand['source']})"
        elif choice == mint_opt or choice == "m":
            selected_uri = item["current_uri"]
            selected_source = "human-curator (minted)"
        elif choice == "c":
            selected_uri = input("      Enter Custom URI: ").strip()
            if not selected_uri:
                print("      No URI entered; skipping.")
                continue
            selected_source = "human-curator (custom)"
        elif choice == "s" or not choice:
            print("      Skipped.")
            continue
        else:
            print("      Unrecognized choice; skipped.")
            continue

        # Match degree prompt for external resolutions
        selected_match_type = "exact"
        save_gaz_preempted = None
        if curated_csv_path and selected_uri != item["current_uri"]:
            try:
                m_choice = input("      Match type [1:exact (default), 2:close, 3:broad, 4:narrow, 5:sameAs]: ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                m_choice = "exact"

            if m_choice in ("y", "yes", "n", "no"):
                selected_match_type = "exact"
                save_gaz_preempted = m_choice
            else:
                m_map = {
                    "1": "exact", "exact": "exact", "exactmatch": "exact", "": "exact",
                    "2": "close", "close": "close", "closematch": "close",
                    "3": "broad", "broad": "broad", "broadmatch": "broad",
                    "4": "narrow", "narrow": "narrow", "narrowmatch": "narrow",
                    "5": "sameas", "sameas": "sameAs",
                }
                selected_match_type = m_map.get(m_choice, "exact")

        # Apply choice to resolved data
        target_entity = id_map.get(item["id"])
        if target_entity:
            is_linked = selected_uri != item["current_uri"]
            target_entity["resolution"] = {
                "uri": selected_uri,
                "source": selected_source,
                "confidence": 1.0,
                "confidence_basis": "human",
                "status": "linked" if is_linked else "local",
                "match_type": selected_match_type,
                "rationale": f"Verified by human curator for '{item['label']}'",
            }
            curator_decisions += 1
            resolved_ids.add(item["id"])
            print(f"      -> Resolved to: {selected_uri} ({selected_match_type})")

            # Offer to save into curated-links.csv
            if curated_csv_path and selected_uri != item["current_uri"] and not allow_writeback:
                writeback_refused += 1
                print("      -> Eval mode: curated-links.csv write-back refused")
            elif curated_csv_path and selected_uri != item["current_uri"]:
                if save_gaz_preempted is not None:
                    save_gaz = save_gaz_preempted
                else:
                    try:
                        save_gaz = input("      Save this mapping into curated-links.csv? [Y/n]: ").strip().lower()
                    except (EOFError, KeyboardInterrupt):
                        save_gaz = "y"
                if save_gaz not in ("n", "no"):
                    append_to_curated_gazetteer(
                        curated_csv_path=curated_csv_path,
                        uri=selected_uri,
                        label=item["label"],
                        kind=item["kind"],
                        context=item.get("context", ""),
                        match_type=selected_match_type,
                        curator=curator,
                        source_run=source_run,
                    )
                    print(f"      -> Saved to {curated_csv_path.name}")

    return {
        "data": resolved_data,
        "curator_decisions": curator_decisions,
        "resolved_ids": resolved_ids,
        "writeback_refused": writeback_refused,
    }


def resolve_curator(explicit: Optional[str]) -> str:
    """Who is curating: --curator, else $HG_CURATOR, else git user.name, else ''."""
    import os
    import subprocess
    if explicit:
        return explicit
    if os.environ.get("HG_CURATOR"):
        return os.environ["HG_CURATOR"]
    try:
        out = subprocess.run(["git", "config", "user.name"], capture_output=True, text=True, timeout=5)
        return out.stdout.strip()
    except Exception:
        return ""


def main(argv: Optional[List[str]] = None):
    ap = argparse.ArgumentParser(description="Resolve entities from extracted.json into resolved.json with HITL review.")
    ap.add_argument("extracted", nargs="?", default=None, help="Path to extracted.json file or run directory")
    ap.add_argument("--run-dir", default=None, help="Pipeline run directory")
    ap.add_argument("--interactive", "-i", action="store_true", help="Launch interactive human review prompt")
    ap.add_argument("--gazetteers", default=None, help="Path to gazetteers directory")
    ap.add_argument("--mirror", default=None, help="Path to local KG mirror snapshot (.nt/.ttl) or store directory")
    ap.add_argument("--out", default=None, help="Path to write resolved.json")
    ap.add_argument("--base", default="https://w3id.org/heritagegraph/")
    ap.add_argument("--no-network", action="store_true", help="Disable external network queries for candidates")
    ap.add_argument("--curator", default=None,
                    help="Curator id recorded with curated links (default: $HG_CURATOR, else git user.name)")
    args = ap.parse_args(argv)

    ws = None
    extracted_path = None
    out_path = None
    review_queue_path = None

    if args.run_dir or (args.extracted and Path(args.extracted).is_dir()):
        run_path = Path(args.run_dir if args.run_dir else args.extracted)
        if RunWorkspace:
            try:
                ws = RunWorkspace.find(run_path)
            except Exception:
                ws = RunWorkspace(run_path)
            extracted_path = ws.artifact_path(1)
            out_path = ws.artifact_path(2)
            review_queue_path = ws.run_dir / "02_review_queue.json"
        else:
            extracted_path = run_path / "01_extracted.json"
            out_path = run_path / "02_resolved.json"
            review_queue_path = run_path / "02_review_queue.json"
    elif args.extracted:
        extracted_path = Path(args.extracted)
    else:
        ap.error("Must provide either extracted JSON path or --run-dir")

    if args.out:
        out_path = Path(args.out)
    elif not out_path:
        ap.error("the following arguments are required: --out (or specify --run-dir)")

    gazetteers_dir = (
        Path(args.gazetteers) if args.gazetteers
        else Path(__file__).resolve().parent.parent / "assets" / "gazetteers"
    )
    # Eval mode (manifest["eval"], set by eval.conditions): never write back; A-noKG drops mirror and gazetteers.
    eval_cfg = (ws.load_manifest().get("eval") if ws else None) or {}
    if eval_cfg and not eval_cfg.get("gazetteers", True):
        gazetteers_dir = ws.run_dir / "gazetteers_empty"
        gazetteers_dir.mkdir(parents=True, exist_ok=True)
    if eval_cfg and not eval_cfg.get("mirror", True):
        args.mirror = None
    curated_csv_path = gazetteers_dir / "curated-links.csv"

    if not extracted_path.exists():
        print(f"Error: Input file not found: {extracted_path}", file=sys.stderr)
        return 1

    mirror = None
    if args.mirror:
        try:
            mirror = OxigraphMirror(args.mirror)
        except Exception as exc:
            print(f"Error loading Oxigraph mirror from {args.mirror}: {exc}", file=sys.stderr)
            return 1

    if ws:
        stage_meta = {
            "input": str(extracted_path),
            "interactive": args.interactive,
            "gazetteers": str(gazetteers_dir),
        }
        if args.mirror:
            stage_meta["mirror"] = str(args.mirror)

    stage_cm = ws.stage(2, "resolve", stage_meta, inputs=[extracted_path, ws.run_dir / "01_extraction_provenance.json"]) if ws else nullcontext(SimpleNamespace(metrics={}, outputs=[], status="success", error=None))
    with stage_cm as st:
        with open(extracted_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        # Replay the contributor's decisions, so a rerun asks nothing twice.
        live = decision_log.active(ws.run_dir) if ws else []
        curation.apply_edits(data, live)

        result = resolve_container_entities(
            data,
            gazetteers_dir=gazetteers_dir,
            base_uri=args.base,
            query_network=not args.no_network,
            mirror=mirror,
        )
        resolved_data = result["data"]
        counts = result["counts"]
        review_queue = result["review_queue"]

        review_queue = curation.apply_identity(resolved_data, review_queue, live)
        counts = {k: 0 for k in counts}
        for _, entity in curation.iter_entities(resolved_data):
            state = (entity.get("resolution") or {}).get("status")
            if state in counts:
                counts[state] += 1

        curator_decisions = 0
        writeback_refused = 0
        if args.interactive and review_queue:
            review_result = interactive_review_session(
                review_queue=review_queue,
                resolved_data=resolved_data,
                curated_csv_path=curated_csv_path,
                allow_writeback=not eval_cfg,
                curator=resolve_curator(args.curator),
                source_run=ws.run_dir.name if ws else "",
            )
            writeback_refused = review_result.get("writeback_refused", 0)
            resolved_data = review_result["data"]
            curator_decisions = review_result["curator_decisions"]
            resolved_ids = review_result.get("resolved_ids", set())
            review_queue = [q for q in review_queue if q.get("id") not in resolved_ids]

        # Reuse before mint: entities linked to an existing HeritageGraph IRI take it as their id.
        renamed = adopt_canonical_ids(resolved_data, args.base.rstrip("/") + "/")

        # Save 02_resolved.json
        out_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(out_path, resolved_data)

        # Save 02_review_queue.json if review queue path is known; remove stale file if queue is empty
        if review_queue_path:
            if review_queue:
                atomic_write_json(review_queue_path, review_queue)
            elif review_queue_path.exists():
                try:
                    review_queue_path.unlink()
                except OSError:
                    pass

        metrics = {
            **counts,
            "needs_human_review": len(review_queue) > 0,
            "review_queue_count": len(review_queue),
            "curator_decisions": curator_decisions,
            "reused_kg_ids": len(renamed),
        }
        if eval_cfg:
            metrics["eval_condition"] = eval_cfg.get("condition")
            metrics["curated_writeback_refused"] = writeback_refused

        st.metrics.update(metrics)
        if out_path:
            st.outputs.append(out_path)

    print(f"Resolved entities: {counts['linked']} linked, {counts['local']} local, {counts['ambiguous']} ambiguous.")
    if len(review_queue) > 0:
        print(f"NOTE: {len(review_queue)} item(s) staged in review queue ({review_queue_path.name if review_queue_path else 'review queue'}).")
        print("Run with '--interactive' to review choices.")
    print(f"Output saved to: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
