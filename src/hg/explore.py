"""Look across runs and the published graph: gaps, connections, dataset view, diff and merge."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from hg import apply as ap
from hg import checks, review
from hg.matching import match_key, names_in

# Facts a record of each type is expected to carry: label -> predicates, any of which fills it.
EXPECTED = {
    "ArchitecturalStructure": {
        "coordinates": ("P168_place_is_defined_by", "asWKT"),
        "place": ("P55_has_current_location",),
        "construction date": ("P108i_was_produced_by",),
        "guthi": ("managedByGuthi",),
        "deity": ("P62_depicts", "enshrines", "dedicatedTo"),
    },
    "Festival": {"date": ("P4_has_time-span",), "place": ("P7_took_place_at",)},
    "Deity": {"tradition": ("hasReligiousTradition",)},
}
LINK_FIELDS = ("managed_by_guthi", "has_current_location", "depicts_deity", "participates_in_ritual",
               "has_religious_tradition", "commissioned_by", "carried_out_by", "took_place_at")


def gaps(mirror, run_dir: Optional[Path] = None, limit: int = 50) -> Dict[str, Any]:
    """Missing facts in the published graph. With a run, only for entities its source mentions.
    A gap is an invitation, never an error: it must not be filled without a source."""
    if mirror is None:
        raise ValueError("Gaps need a mirror: run `hg sync` or pass --mirror")
    chunks = checks.Run(run_dir).chunks if run_dir else {}
    text = {cid: match_key_text(c.get("text", "")) for cid, c in chunks.items()}
    counts: Dict[str, int] = {}
    rows = []
    for uri, label, kind in mirror.entities():
        expected = EXPECTED.get(kind)
        if not expected:
            continue
        have = set(mirror.facts(uri))
        missing = [name for name, preds in expected.items() if not have & set(preds)]
        for name in missing:
            counts[f"{kind}: {name}"] = counts.get(f"{kind}: {name}", 0) + 1
        if not missing:
            continue
        row = {"uri": uri, "label": label, "type": kind, "missing": missing}
        if run_dir:
            key = match_key(label)
            row["mentioned_in"] = [cid for cid, t in text.items() if len(key) >= 5 and key in t]
            if not row["mentioned_in"]:
                continue
        rows.append(row)
    return {"counts": counts, "entities": rows[:limit], "total": len(rows)}


def match_key_text(text: str) -> str:
    from hg.matching import tokens

    return "".join(tokens(str(text).replace("(", " ").replace(")", " ")))


def runs(root: Path) -> List[Dict[str, Any]]:
    out = []
    for d in sorted(Path(root).glob("*")):
        if not (d / "manifest.json").is_file():
            continue
        manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        issues = checks.collect(d) if (d / "01_extracted.json").is_file() else []
        out.append({"run": d.name, "status": manifest.get("status"),
                    "open_issues": sum(i["state"] == "open" for i in issues),
                    "signed_off": review.signoff_valid(d)})
    return out


def connections(run_dir: Path, others: Optional[List[Path]] = None, mirror=None) -> Dict[str, Any]:
    """Stated links (something the record points to that also appears elsewhere) and possible links (same name)."""
    mine = checks.Run(run_dir).data
    names = {ap.expand(i["id"]): names_in(i) for _, i in ap.iter_entities(mine)}
    index: Dict[str, List[str]] = {}
    for other in others or []:
        if Path(other).resolve() == Path(run_dir).resolve():
            continue
        data = checks.Run(other).data
        for _, item in ap.iter_entities(data):
            index.setdefault(match_key(names_in(item)), []).append(f"{Path(other).name}: {names_in(item)}")
    stated, possible = [], []
    for col, item in ap.iter_entities(mine):
        for field in LINK_FIELDS:
            values = item.get(field)
            for v in values if isinstance(values, list) else [values]:
                if isinstance(v, str) and index.get(match_key(names.get(ap.expand(v), v))):
                    stated.append({"entity": names_in(item), "link": field,
                                   "target": names.get(ap.expand(v), v),
                                   "also_in": index[match_key(names.get(ap.expand(v), v))]})
        hits = list(index.get(match_key(names_in(item)), []))
        if mirror is not None:
            hits += [f"HeritageGraph: {c['label']} <{c['uri']}>"
                     for c in mirror.find_candidate_entities(names_in(item), limit=3)]
        if hits:
            possible.append({"entity": names_in(item), "also_in": hits})
    return {"stated": stated, "possible": possible}


def _graph(run_or_file: Path):
    import rdflib

    p = Path(run_or_file)
    g = rdflib.Graph()
    g.parse(p / "03_graph.ttl" if p.is_dir() else p, format="turtle")
    return g


def diff_between(a: Path, b: Path) -> Dict[str, Any]:
    """Facts added, removed and changed between two graphs, by entity name."""
    import rdflib

    ga, gb = _graph(a), _graph(b)

    def show(g, t):
        s, p, o = t
        name = lambda n: str(g.value(n, rdflib.RDFS.label) or n)
        return {"entity": name(s), "property": str(p).rsplit("/", 1)[-1].rsplit("#", 1)[-1],
                "value": name(o) if isinstance(o, rdflib.URIRef) else str(o)}

    added = [show(gb, t) for t in sorted(set(gb) - set(ga))]
    removed = [show(ga, t) for t in sorted(set(ga) - set(gb))]
    keys = {(r["entity"], r["property"]) for r in removed} & {(r["entity"], r["property"]) for r in added}
    changed = [{"entity": e, "property": p,
                "before": [r["value"] for r in removed if (r["entity"], r["property"]) == (e, p)],
                "after": [r["value"] for r in added if (r["entity"], r["property"]) == (e, p)]} for e, p in sorted(keys)]
    return {"added": [r for r in added if (r["entity"], r["property"]) not in keys],
            "removed": [r for r in removed if (r["entity"], r["property"]) not in keys], "changed": changed}


def merge(run_dirs: List[Path], out: Path, *, allow_unsigned: bool = False, dry_run: bool = False) -> Dict[str, Any]:
    """Combine runs into one graph, because two valid files can still conflict when joined."""
    import rdflib

    unsigned = [Path(r).name for r in run_dirs if not review.signoff_valid(r)]
    if unsigned and not allow_unsigned:
        raise ValueError(f"Not signed off: {', '.join(unsigned)} (use --allow-unsigned to merge anyway)")
    merged = rdflib.Graph()
    for r in run_dirs:
        merged += _graph(r)
    single = ("existenceStatus", "P168_place_is_defined_by", "P82a_begin_of_the_begin", "P82b_end_of_the_end",
              "P55_has_current_location")
    seen: Dict[tuple, set] = {}
    for s, p, o in merged:
        if str(p).rsplit("/", 1)[-1] in single:
            seen.setdefault((str(s), str(p)), set()).add(str(o))
    conflicts = [{"entity": s, "property": p, "values": sorted(v)} for (s, p), v in sorted(seen.items()) if len(v) > 1]
    if not dry_run:
        from run_workspace import atomic_write_text

        atomic_write_text(out, merged.serialize(format="turtle"))
    return {"runs": [Path(r).name for r in run_dirs], "triples": len(merged), "conflicts": conflicts,
            "out": None if dry_run else str(out)}
