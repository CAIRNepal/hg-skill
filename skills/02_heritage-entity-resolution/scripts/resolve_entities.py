#!/usr/bin/env python3
"""Deterministic and interactive entity resolution runner for Stage 2 of HeritageGraph pipeline.

Reconciles entities from 01_extracted.json against gazetteers and public authorities,
stages ambiguous or unlinked entities into 02_review_queue.json, supports interactive
human curation via --interactive, and writes 02_resolved.json into the active RunWorkspace.
Aligned with ADR-0003 and ADR-0004.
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
) -> List[Dict[str, Any]]:
    """Fetch and deduplicate candidate URIs from mirror, gazetteers, Wikidata, and Getty."""
    candidates = []
    seen_uris = set()

    # 0. Check local Oxigraph KG mirror
    if mirror is not None:
        try:
            mirror_cands = mirror.find_candidate_entities(label=label, entity_type=kind, limit=limit)
            for mc in mirror_cands:
                uri = mc["uri"]
                if uri not in seen_uris:
                    candidates.append({
                        "uri": uri,
                        "label": mc.get("label", label),
                        "source": mc.get("source", "kg_mirror"),
                        "description": f"Local KG mirror match ({mc.get('match_type', 'exact')})",
                        "confidence": mc.get("score", 0.95),
                        "match_type": mc.get("match_type", "close"),
                    })
                    seen_uris.add(uri)
        except Exception:
            pass

    # 1. Check local gazetteers
    if gazetteers_dir and gazetteers_dir.exists():
        index = load_gazetteers(gazetteers_dir)
        folded = fold(label)
        hits = index.get(folded, [])
        for h in hits:
            uri = h.get("uri")
            if uri and uri not in seen_uris:
                candidates.append({
                    "uri": uri,
                    "label": h.get("label", label),
                    "source": h.get("gazetteer", "local-gazetteer"),
                    "description": h.get("context", ""),
                    "confidence": 0.95 if not h.get("kind") or h["kind"] == kind else 0.80,
                })
                seen_uris.add(uri)

    if not query_network:
        return candidates

    # 2. Query Wikidata
    try:
        from lookup_wikidata import query_wikidata
        wiki_hits = query_wikidata(label, limit=limit, timeout=4)
        for h in wiki_hits:
            uri = h["uri"]
            if uri not in seen_uris:
                candidates.append({
                    "uri": uri,
                    "label": h.get("label", label),
                    "source": "wikidata",
                    "description": h.get("description", ""),
                    "confidence": 0.85,
                })
                seen_uris.add(uri)
    except Exception:
        pass

    # 3. Query Getty
    if kind in ("material", "technique", "concept", "structure", "person", "place"):
        vocab = "aat" if kind in ("material", "technique", "concept") else ("ulan" if kind == "person" else "tgn")
        try:
            from lookup_getty import query_getty
            getty_hits = query_getty(label, vocab=vocab, limit=limit, timeout=4)
            for b in getty_hits:
                uri = b["uri"]
                if uri not in seen_uris:
                    candidates.append({
                        "uri": uri,
                        "label": b.get("label", label),
                        "source": f"getty-{vocab}",
                        "description": "",
                        "confidence": 0.85,
                    })
                    seen_uris.add(uri)
        except Exception:
            pass

    # 4. Query Yale LUX
    try:
        from lookup_lux import query_lux
        lux_hits = query_lux(label, kind=kind, limit=limit, timeout=4)
        for h in lux_hits:
            uri = h["uri"]
            if uri not in seen_uris:
                candidates.append({
                    "uri": uri,
                    "label": h.get("label", label),
                    "source": "lux",
                    "description": h.get("description", ""),
                    "confidence": h.get("confidence", 0.85),
                })
                seen_uris.add(uri)
    except Exception:
        pass

    return candidates


def resolve_container_entities(
    data: Dict[str, Any],
    gazetteers_dir: Optional[Path] = None,
    base_uri: str = "https://cair-nepal.org/heritagegraph/",
    query_network: bool = True,
    mirror: Optional[Any] = None,
) -> Dict[str, Any]:
    """Attach resolutions to all entities and compile review queue items for unlinked ones."""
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

    for col, default_kind in kind_map.items():
        items = data.get(col)
        if not isinstance(items, list):
            continue

        for item in items:
            if not isinstance(item, dict):
                continue

            label = item.get("name") or item.get("label") or item.get("id", "")
            folded_label = fold(label)
            context = str(item.get("note") or item.get("description") or "")
            item_id = str(item.get("id") or "")
            item_uri = str(item.get("uri") or "")

            resolved = False

            # Precedence 1: Local Oxigraph Mirror
            if mirror is not None:
                # 1A. Exact URI match: direct reuse
                target_check_uri = (
                    item_uri if (item_uri and mirror.check_exact_uri(item_uri))
                    else (item_id if (item_id and mirror.check_exact_uri(item_id)) else None)
                )
                if target_check_uri:
                    canonical_uri = mirror.get_canonical_uri(target_check_uri)
                    item["resolution"] = {
                        "uri": canonical_uri,
                        "source": "kg_mirror",
                        "confidence": 1.0,
                        "status": "linked",
                        "match_type": "exact",
                        "rationale": f"Exact URI match in local KG mirror for '{target_check_uri}'"
                    }
                    counts["linked"] += 1
                    resolved = True
                else:
                    # 1B. Confident label/type match in mirror
                    mirror_cands = mirror.find_candidate_entities(label=label, entity_type=default_kind, limit=5)
                    exact_matches = [c for c in mirror_cands if c.get("match_type") == "exact"]
                    if len(exact_matches) == 1:
                        cand = exact_matches[0]
                        item["resolution"] = {
                            "uri": cand["uri"],
                            "source": "kg_mirror",
                            "confidence": cand.get("score", 1.0),
                            "status": "linked",
                            "match_type": "exact",
                            "rationale": f"Mirror resolution for '{label}' to existing entity {cand['uri']}"
                        }
                        counts["linked"] += 1
                        resolved = True
                    elif mirror_cands:
                        # 1C. Ambiguous/near match -> flag in 02_review_queue.json
                        slug = slugify(label)
                        local_uri = f"{base}{default_kind}/{slug}"
                        item["resolution"] = {
                            "uri": local_uri,
                            "source": "local-mint",
                            "confidence": 1.0,
                            "status": "local",
                            "rationale": f"Ambiguous mirror candidates for '{label}', staged for human review"
                        }
                        counts["local"] += 1
                        fetch_kwargs = {
                            "label": label,
                            "kind": default_kind,
                            "context": context,
                            "gazetteers_dir": gazetteers_dir,
                            "query_network": query_network,
                        }
                        if mirror is not None:
                            fetch_kwargs["mirror"] = mirror

                        candidates = fetch_candidates(**fetch_kwargs)

                        review_queue.append({
                            "id": item.get("id"),
                            "collection": col,
                            "label": label,
                            "kind": default_kind,
                            "context": context,
                            "current_uri": local_uri,
                            "status": "local",
                            "candidates": candidates
                        })
                        resolved = True

            if resolved:
                continue

            # Precedence 2: Curated Gazetteer
            hits = index.get(folded_label, [])
            same_kind = [h for h in hits if not h.get("kind") or h["kind"] == default_kind]

            if len(same_kind) == 1:
                item["resolution"] = {
                    "uri": same_kind[0]["uri"],
                    "source": same_kind[0].get("gazetteer", "gazetteer"),
                    "confidence": 0.95,
                    "status": "linked",
                    "match_type": same_kind[0].get("match_type", "exact"),
                    "rationale": f"Exact gazetteer match for '{label}'"
                }
                counts["linked"] += 1
            else:
                # Precedence 4 & 5: Fallback Minting + Review Queue
                slug = slugify(label)
                local_uri = f"{base}{default_kind}/{slug}"
                item["resolution"] = {
                    "uri": local_uri,
                    "source": "local-mint",
                    "confidence": 1.0,
                    "status": "local",
                    "rationale": f"Minted local URI under project base for '{label}'"
                }
                counts["local"] += 1

                # Compile candidate options for human review
                fetch_kwargs = {
                    "label": label,
                    "kind": default_kind,
                    "context": context,
                    "gazetteers_dir": gazetteers_dir,
                    "query_network": query_network,
                }
                if mirror is not None:
                    fetch_kwargs["mirror"] = mirror

                candidates = fetch_candidates(**fetch_kwargs)

                review_queue.append({
                    "id": item.get("id"),
                    "collection": col,
                    "label": label,
                    "kind": default_kind,
                    "context": context,
                    "current_uri": local_uri,
                    "status": "local",
                    "candidates": candidates
                })

    return {"data": data, "counts": counts, "review_queue": review_queue}


def append_to_curated_gazetteer(
    curated_csv_path: Path,
    uri: str,
    label: str,
    kind: str,
    context: str = "",
    alt_labels: str = "",
    match_type: str = "exact",
) -> None:
    """Append a human-confirmed mapping into the curated links gazetteer CSV."""
    curated_csv_path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not curated_csv_path.exists() or curated_csv_path.stat().st_size == 0
    with open(curated_csv_path, "a", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        if write_header:
            writer.writerow(["uri", "label", "alt_labels", "kind", "context", "match_type"])
        writer.writerow([uri, label, alt_labels, kind, context, match_type])


def interactive_review_session(
    review_queue: List[Dict[str, Any]],
    resolved_data: Dict[str, Any],
    curated_csv_path: Optional[Path] = None,
    allow_writeback: bool = True,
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
            is_linked = "cair-nepal.org" not in selected_uri or "kg_mirror" in selected_source
            target_entity["resolution"] = {
                "uri": selected_uri,
                "source": selected_source,
                "confidence": 1.0,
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
                    )
                    print(f"      -> Saved to {curated_csv_path.name}")

    return {
        "data": resolved_data,
        "curator_decisions": curator_decisions,
        "resolved_ids": resolved_ids,
        "writeback_refused": writeback_refused,
    }


def main(argv: Optional[List[str]] = None):
    ap = argparse.ArgumentParser(description="Resolve entities from extracted.json into resolved.json with HITL review.")
    ap.add_argument("extracted", nargs="?", default=None, help="Path to extracted.json file or run directory")
    ap.add_argument("--run-dir", default=None, help="Pipeline run directory")
    ap.add_argument("--interactive", "-i", action="store_true", help="Launch interactive human review prompt")
    ap.add_argument("--gazetteers", default=None, help="Path to gazetteers directory")
    ap.add_argument("--mirror", default=None, help="Path to local KG mirror snapshot (.nt/.ttl) or store directory")
    ap.add_argument("--out", default=None, help="Path to write resolved.json")
    ap.add_argument("--base", default="https://cair-nepal.org/heritagegraph/")
    ap.add_argument("--no-network", action="store_true", help="Disable external network queries for candidates")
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

        curator_decisions = 0
        writeback_refused = 0
        if args.interactive and review_queue:
            review_result = interactive_review_session(
                review_queue=review_queue,
                resolved_data=resolved_data,
                curated_csv_path=curated_csv_path,
                allow_writeback=not eval_cfg,
            )
            writeback_refused = review_result.get("writeback_refused", 0)
            resolved_data = review_result["data"]
            curator_decisions = review_result["curator_decisions"]
            resolved_ids = review_result.get("resolved_ids", set())
            review_queue = [q for q in review_queue if q.get("id") not in resolved_ids]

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
