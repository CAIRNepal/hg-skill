#!/usr/bin/env python3
"""Stage 06 Contribution Bundle Packaging & Provenance Activity for HeritageGraph pipeline.

Packages validated pipeline outputs into a standardized contribution bundle directory:
  - contribution-graph.nq  : RDF triples in named graph (N-Quads)
  - manifest.json          : PROV-O execution activity + run provenance
  - evidence.json          : Per-fact source spans (page, line, cell)
  - rights.json            : Cultural sensitivity + licensing metadata
  - diff_report.json       : Copy of Stage 05 diff report
  - bundle.json            : Bundle manifest with checksums

Each bundle gets a unique named graph IRI:
  heritageGraph:graph/contribution-<run_id>

Aligns with spec #36, closes #41.
"""
import argparse
import hashlib
import json
import shutil
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import rdflib
from rdflib import PROV, RDF, RDFS, URIRef, Literal, XSD, Namespace
from rdflib.graph import Dataset

REPO_ROOT = Path(__file__).resolve().parents[3]
COMMON_DIR = REPO_ROOT / "skills" / "common"
SRC_DIR = REPO_ROOT / "src"

for d in (COMMON_DIR, SRC_DIR):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

# run_workspace lives in skills/common, which is put on sys.path above; it is required.
from run_workspace import RunWorkspace, atomic_write, atomic_write_text, atomic_write_json, atomic_copy
import evidence as ev
from hg import review, safety

HG_NS = Namespace("https://w3id.org/heritagegraph/")
HG_GRAPH_NS = Namespace("https://w3id.org/heritagegraph/graph/")
DCAT = Namespace("http://www.w3.org/ns/dcat#")
VOID = Namespace("http://rdfs.org/ns/void#")
DCT = Namespace("http://purl.org/dc/terms/")
ONTOLOGY_VERSION_IRI = "https://w3id.org/heritagegraph/ontology/{version}"


def expand_id(ident: str) -> URIRef:
    """Container id (CURIE or IRI) -> the IRI the mapper uses as the entity's subject."""
    for prefix in ("heritageGraph:", "hg:"):
        if ident.startswith(prefix):
            return URIRef(str(HG_NS) + ident[len(prefix):])
    return URIRef(ident)


def build_dataset_description(
    named_graph_uri: str,
    content_triples: int,
    run_id: str,
    schema_version: Optional[str],
    dataset_meta: Dict[str, Any],
    source_sha256: Optional[str],
    rights: Dict[str, Any],
) -> rdflib.Graph:
    """DCAT + VoID + access-rights description of the contribution, for the `<named graph>/meta` graph.

    Deterministic on purpose: no timestamps (those live in provenance.ttl), so rerunning an unchanged run
    yields a byte-identical contribution-graph.nq.
    """
    g = rdflib.Graph()
    ds_uri = URIRef(named_graph_uri)
    g.add((ds_uri, RDF.type, DCAT.Dataset))
    g.add((ds_uri, RDF.type, VOID.Dataset))
    g.add((ds_uri, DCT.title, Literal(dataset_meta.get("dataset_name") or f"HeritageGraph contribution {run_id}")))
    g.add((ds_uri, DCT.identifier, Literal(run_id)))
    g.add((ds_uri, VOID.triples, Literal(content_triples, datatype=XSD.integer)))
    g.add((ds_uri, VOID.vocabulary, URIRef(str(HG_NS))))
    g.add((ds_uri, PROV.wasGeneratedBy, URIRef(f"{named_graph_uri}/activity")))
    if schema_version:
        g.add((ds_uri, DCT.conformsTo, URIRef(ONTOLOGY_VERSION_IRI.format(version=schema_version))))
    if dataset_meta.get("license"):
        lic = str(dataset_meta["license"])
        g.add((ds_uri, DCT.license, URIRef(lic) if lic.startswith("http") else Literal(lic)))
    if dataset_meta.get("curator"):
        g.add((ds_uri, DCT.creator, Literal(str(dataset_meta["curator"]))))
    if source_sha256:
        g.add((ds_uri, PROV.wasDerivedFrom, URIRef(f"urn:sha256:{source_sha256}")))
    g.add((ds_uri, DCT.accessRights,
           Literal("restricted" if rights["restricted_distribution"] else "public")))
    # Entity-level access rights, so a consumer of the graph (not just of rights.json) can see them.
    for r in rights["rights"]:
        if r["sensitivity"] != "public":
            g.add((expand_id(r["id"]), DCT.accessRights, Literal(r["sensitivity"])))
        if r["license"]:
            g.add((expand_id(r["id"]), DCT.license, Literal(r["license"])))
    return g


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_prov_activity(
    run_id: str,
    named_graph_uri: str,
    source_path: str,
    stages: Optional[Dict[str, Any]] = None,
    agent_label: str = "hg-skill pipeline",
    extraction: Optional[Dict[str, Any]] = None,
) -> rdflib.Graph:
    """Build a PROV-O activity graph for a contribution run."""
    g = rdflib.Graph()
    g.bind("prov", PROV)
    g.bind("hg", HG_NS)
    g.bind("hggraph", HG_GRAPH_NS)
    g.bind("xsd", XSD)

    activity_uri = URIRef(f"{named_graph_uri}/activity")
    agent_uri = URIRef(f"https://w3id.org/heritagegraph/agent/{agent_label.replace(' ', '-').lower()}")
    entity_uri = URIRef(named_graph_uri)
    source_entity_uri = URIRef(f"urn:hg:source:{hashlib.sha256(source_path.encode()).hexdigest()[:16]}")

    now_iso = datetime.now(timezone.utc).isoformat()

    # Activity
    g.add((activity_uri, RDF.type, PROV.Activity))
    g.add((activity_uri, PROV.startedAtTime, Literal(now_iso, datatype=XSD.dateTime)))
    g.add((activity_uri, PROV.endedAtTime, Literal(now_iso, datatype=XSD.dateTime)))
    g.add((activity_uri, PROV.wasAssociatedWith, agent_uri))
    g.add((activity_uri, HG_NS.runId, Literal(run_id)))

    # Agent
    g.add((agent_uri, RDF.type, PROV.Agent))
    g.add((agent_uri, RDFS.label, Literal(agent_label)))

    # The extractor: the LLM (and the harness running it) that wrote 01_extracted.json, when recorded.
    if extraction and (extraction.get("model_id") or extraction.get("agent")):
        label = " ".join(str(x) for x in (extraction.get("model_id"), extraction.get("model_version")) if x) \
            or str(extraction.get("agent"))
        model_uri = URIRef("urn:hg:extractor:" + hashlib.sha256(label.encode()).hexdigest()[:16])
        g.add((model_uri, RDF.type, PROV.SoftwareAgent))
        g.add((model_uri, RDFS.label, Literal(label)))
        g.add((activity_uri, PROV.wasAssociatedWith, model_uri))

    # Named graph entity generated by the activity
    g.add((entity_uri, RDF.type, PROV.Entity))
    g.add((entity_uri, PROV.wasGeneratedBy, activity_uri))
    g.add((entity_uri, PROV.generatedAtTime, Literal(now_iso, datatype=XSD.dateTime)))

    # Source entity
    g.add((source_entity_uri, RDF.type, PROV.Entity))
    g.add((source_entity_uri, RDFS.label, Literal(source_path)))
    g.add((activity_uri, PROV.used, source_entity_uri))
    g.add((entity_uri, PROV.wasDerivedFrom, source_entity_uri))

    return g


def _close_open_bundle_stage(manifest_copy: Path) -> None:
    """The run manifest is copied while stage 6 is still open; mark that stage done in the copy.

    The copy is only taken after the bundle contents are built, so recording it as finished
    is accurate. The run's own manifest.json is finalised separately by the caller.
    """
    try:
        m = json.loads(manifest_copy.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    stage = m.get("stages", {}).get("stage_06_bundle")
    if not stage or stage.get("status") != "in_progress":
        return
    now = datetime.now(timezone.utc).isoformat()
    stage["status"] = "success"
    stage["finished_at"] = now
    for att in stage.get("attempts", []):
        if att.get("status") == "in_progress":
            att["status"] = "success"
            att["ended_at"] = now
    atomic_write_json(manifest_copy, m)


def package_bundle(
    run_dir: Path,
    bundle_dir: Path,
    run_id: Optional[str] = None,
    source_path: str = "unknown",
    public_only: bool = False,
) -> Dict[str, Any]:
    """Package a validated pipeline run into a contribution bundle directory.

    Entities whose source material is restricted (skills/common/evidence.py) are flagged in rights.json,
    in the graph (dcterms:accessRights) and in bundle.json (`distribution`: "restricted"). With
    `public_only`, every triple that has such an entity as subject or object is left out of the
    contribution graph, so neither its facts nor its existence are published; the count is recorded.

    Returns bundle metadata dict.
    """
    if run_id is None:
        run_id = run_dir.name

    named_graph_uri = str(HG_GRAPH_NS[f"contribution-{run_id}"])
    bundle_dir.mkdir(parents=True, exist_ok=True)

    checksums: Dict[str, str] = {}

    # 0. Evidence and rights, resolved once and used for the graph, evidence.json and rights.json
    extracted_path = run_dir / "01_extracted.json"
    extracted: Dict[str, Any] = {}
    if extracted_path.exists():
        with open(extracted_path, encoding="utf-8") as f:
            extracted = json.load(f)
    resolved_path = run_dir / "02_resolved.json"
    if resolved_path.exists():  # Stage 2 may have renamed entities to their HeritageGraph IRIs
        with open(resolved_path, encoding="utf-8") as f:
            extracted = json.load(f)
    resolved = ev.resolve(run_dir, extracted)
    plan = safety.plan(run_dir, extracted)
    left_out = {URIRef(i) for i in plan["excluded"]}
    restricted_iris = {expand_id(i) for i in resolved["restricted"]}
    # No file in the bundle may carry what the graph leaves out (Stage 2 may have renamed an entity).
    hidden = set(left_out) | (restricted_iris if public_only else set())
    hidden |= {expand_id(str((i.get("resolution") or {}).get("original_id")))
               for _, i in ev.iter_entities(extracted)
               if expand_id(i["id"]) in hidden and (i.get("resolution") or {}).get("original_id")}

    manifest_src = run_dir / "manifest.json"
    manifest_data: Dict[str, Any] = {}
    if manifest_src.exists():
        with open(manifest_src, encoding="utf-8") as f:
            manifest_data = json.load(f)

    # 1. Load graph TTL and re-serialize as N-Quads in named graph, plus the dataset description graph
    graph_ttl = run_dir / "03_graph.ttl"
    nq_path = bundle_dir / "contribution-graph.nq"
    excluded = 0
    if graph_ttl.exists():
        g = rdflib.Graph()
        g.parse(str(graph_ttl), format="turtle")
        ds = Dataset()
        named_graph = ds.graph(URIRef(named_graph_uri))
        for s_, p_, o_ in g:
            if public_only and (s_ in restricted_iris or o_ in restricted_iris):
                excluded += 1
                continue
            named_graph.add((s_, p_, o_))
        withheld = safety.filter_graph(named_graph, extracted, plan)
        rights_for_graph = resolved if not public_only else {
            **resolved, "rights": [], "restricted_distribution": False}
        meta_graph = ds.graph(URIRef(f"{named_graph_uri}/meta"))
        for triple in build_dataset_description(
            named_graph_uri=named_graph_uri,
            content_triples=len(named_graph),
            run_id=run_id,
            schema_version=(manifest_data.get("environment") or {}).get("schema_version"),
            dataset_meta=extracted.get("metadata") if isinstance(extracted.get("metadata"), dict) else {},
            source_sha256=(manifest_data.get("source") or {}).get("sha256"),
            rights=rights_for_graph,
        ):
            meta_graph.add(triple)
        atomic_write(nq_path, lambda f: ds.serialize(destination=f, format="nquads"), binary=True)
        checksums["contribution-graph.nq"] = _sha256_file(nq_path)
    else:
        atomic_write_text(nq_path, "")

    # 2. Build PROV-O activity and serialize in graph TTL
    prov_path = bundle_dir / "provenance.ttl"
    extraction_prov: Dict[str, Any] = {}
    prov_sidecar = run_dir / "01_extraction_provenance.json"
    if prov_sidecar.exists():
        try:
            extraction_prov = json.loads(prov_sidecar.read_text(encoding="utf-8"))
        except ValueError:
            extraction_prov = {}
    prov_g = build_prov_activity(
        run_id=run_id,
        named_graph_uri=named_graph_uri,
        source_path=source_path,
        extraction=extraction_prov,
    )
    atomic_write(prov_path, lambda f: prov_g.serialize(destination=f, format="turtle"), binary=True)
    checksums["provenance.ttl"] = _sha256_file(prov_path)

    # 3. Copy or build manifest (run manifest or empty stub)
    manifest_dest = bundle_dir / "manifest.json"
    if manifest_src.exists():
        atomic_copy(manifest_src, manifest_dest)
        _close_open_bundle_stage(manifest_dest)
    else:
        stub = {
            "run_id": run_id,
            "named_graph": named_graph_uri,
            "source_path": source_path,
        }
        atomic_write_json(manifest_dest, stub)
    checksums["manifest.json"] = _sha256_file(manifest_dest)

    # 4. Evidence spans: each entity's source chunks (01_evidence.json), plus any inline span
    evidence_path = bundle_dir / "evidence.json"
    atomic_write_json(evidence_path, [
        e for e in resolved["evidence"]
        if expand_id(e["id"]) not in left_out and not (public_only and expand_id(e["id"]) in restricted_iris)])
    checksums["evidence.json"] = _sha256_file(evidence_path)

    # 5. Rights & sensitivity: most restrictive tier among each entity's source chunks. An entity with no
    #    source link takes the run's most restrictive tier ("inferred-from-run"), never "public" by default.
    rights_path = bundle_dir / "rights.json"
    atomic_write_json(rights_path, {
        "named_graph": named_graph_uri,
        "restricted_distribution": bool(resolved["restricted_distribution"]) or bool(manifest_data.get("restricted_distribution")),
        "public_only": public_only,
        "excluded_triples": excluded,
        "unlinked_entities": resolved["unlinked"],
        "entities": [r for r in resolved["rights"] if expand_id(r["id"]) not in left_out
                     and not (public_only and expand_id(r["id"]) in restricted_iris)],
    })
    checksums["rights.json"] = _sha256_file(rights_path)

    # 6. Copy Stage 05 diff report if it exists
    diff_src = run_dir / "05_diff_report.json"
    if diff_src.exists():
        diff_dest = bundle_dir / "diff_report.json"
        report = json.loads(diff_src.read_text(encoding="utf-8"))
        for key in ("new_entities", "existing_references", "suspected_duplicates"):
            report[key] = [r for r in report.get(key, []) if expand_id(r.get("uri", "")) not in hidden]
        atomic_write_json(diff_dest, report)
        checksums["diff_report.json"] = _sha256_file(diff_dest)

    # 7. SHACL report
    shacl_src = run_dir / "04_shacl_report.json"
    if shacl_src.exists():
        shacl_dest = bundle_dir / "shacl_report.json"
        report = json.loads(shacl_src.read_text(encoding="utf-8"))
        unsafe = hidden | {URIRef(i) for i in plan["withheld_locations"]}
        for key in ("violations", "warnings"):  # messages quote the offending values
            report[key] = [v for v in report.get(key, []) if URIRef(v.get("focusNode") or "") not in unsafe]
        atomic_write_json(shacl_dest, report)
        checksums["shacl_report.json"] = _sha256_file(shacl_dest)

    # 7b. What the platform reviewer should see first, and how to cite the dataset
    summary_path = bundle_dir / "review_summary.json"
    summary = review.review_summary(run_dir, plan)
    visible = lambda ident: expand_id(str(ident)) not in hidden
    for d in summary["decisions"]:
        if not visible(d["entity"]):
            d.update(entity="(left out)", issue=d["kind"], note="")
    summary["open_issues"] = [i for i in summary["open_issues"] if visible(i["entity"])]
    summary["temporary_ids"] = [i for i in summary["temporary_ids"] if visible(i)]
    if public_only:
        summary["excluded"] = {k: v for k, v in summary["excluded"].items() if URIRef(k) not in hidden}
        summary["overridden_warnings"] = []
    atomic_write_json(summary_path, summary)
    checksums["review_summary.json"] = _sha256_file(summary_path)
    if summary["signoff"]:
        citation_path = bundle_dir / "CITATION.cff"
        atomic_write_text(citation_path, review.citation(run_dir, summary["signoff"]["signed_by"]))
        checksums["CITATION.cff"] = _sha256_file(citation_path)

    # 8. Write bundle.json
    bundle_meta = {
        "bundle_id": str(uuid.uuid4()),
        "run_id": run_id,
        "named_graph": named_graph_uri,
        "source_path": source_path,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "distribution": "restricted" if (resolved["restricted_distribution"] or manifest_data.get("restricted_distribution")) and not public_only else "public",
        "restricted_entities": len(resolved["restricted"]),
        "public_only": public_only,
        "excluded_triples": excluded,
        "checksums": checksums,
    }
    bundle_json_path = bundle_dir / "bundle.json"
    atomic_write_json(bundle_json_path, bundle_meta)

    return bundle_meta


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description="Stage 06: Package a pipeline run into a contribution bundle.")
    ap.add_argument("run_dir", nargs="?", default=None, help="Pipeline run directory")
    ap.add_argument("--run-dir", dest="run_dir_flag", default=None, help="Pipeline run directory (alternative)")
    ap.add_argument("--out", default=None, help="Output bundle directory path")
    ap.add_argument("--run-id", default=None, help="Override run ID (default: run directory name)")
    ap.add_argument("--public-only", action="store_true",
                    help="Leave out every triple whose subject or object is a restricted entity "
                         "(restricted-sacred / guthi-internal source material)")
    args = ap.parse_args(argv)

    run_path_str = args.run_dir or args.run_dir_flag
    if not run_path_str:
        ap.error("Must provide run directory path")

    run_path = Path(run_path_str)
    if not run_path.exists():
        print(f"Error: Run directory not found: {run_path}", file=sys.stderr)
        return 1

    # Determine source path from manifest
    source_path = "unknown"
    manifest_p = run_path / "manifest.json"
    if manifest_p.exists():
        try:
            with open(manifest_p, encoding="utf-8") as f:
                m = json.load(f)
            src = m.get("source")
            if isinstance(src, dict):
                source_path = src.get("file_path") or "unknown"
            else:
                source_path = m.get("source_path") or src or "unknown"
        except Exception:
            pass

    run_id = args.run_id or run_path.name

    bundle_path = Path(args.out) if args.out else run_path / "06_contribution_bundle"

    ws = None
    if RunWorkspace and manifest_p.exists():
        ws = RunWorkspace(run_path)
        ws.record_stage_start(6, "bundle", {"bundle_dir": str(bundle_path)})

    try:
        meta = package_bundle(
            run_dir=run_path,
            bundle_dir=bundle_path,
            run_id=run_id,
            source_path=source_path,
            public_only=args.public_only,
        )
    except Exception as exc:
        print(f"Error packaging bundle: {exc}", file=sys.stderr)
        if ws:
            ws.record_stage_finish(6, "bundle", status="failed", error=str(exc))
        return 1
    if ws:
        ws.record_stage_finish(6, "bundle", status="success", metrics={"files": len(meta["checksums"])})

    print(f"Contribution bundle packaged: {bundle_path}")
    print(f"  Named graph : {meta['named_graph']}")
    print(f"  Bundle ID   : {meta['bundle_id']}")
    print(f"  Files       : {', '.join(meta['checksums'].keys())}")
    if meta["distribution"] == "restricted":
        print(f"WARNING: {meta['restricted_entities']} entit(ies) come from restricted source material "
              "(see rights.json). Do not publish this bundle openly; rerun with --public-only to leave them out.",
              file=sys.stderr)
    elif meta["public_only"]:
        print(f"  Public only : {meta['excluded_triples']} triple(s) about restricted entities left out")
    return 0


if __name__ == "__main__":
    sys.exit(main())
