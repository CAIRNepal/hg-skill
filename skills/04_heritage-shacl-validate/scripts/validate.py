#!/usr/bin/env python3
"""Validate an RDF graph against SHACL shapes with pySHACL.

Usage:
  validate.py [graph.ttl] [--run-dir DIR] --shapes SHAPES.ttl [--report report.json]
Exit code 0 = conforms, 1 = violations, 2 = could not run (bad input).

Two shape sets are applied: the generated structural shapes (--shapes) and the hand-written
domain shapes (--domain-shapes: date order, production before destruction, coordinates,
assertion evidence). sh:Warning results are reported but do not fail the gate.

Before validating, each typed node also receives the superclasses the ontology declares for its
type (rdfs:subClassOf closure over named classes, --ontology). Without this, a shape requiring
`sh:class prov:Activity` rejects a node typed only `crm:E12_Production`, although the ontology
makes every production an activity. Only rdf:type is added; no domain/range inference is run.
"""
import argparse
from contextlib import nullcontext
from types import SimpleNamespace
import json
import sys
from pathlib import Path

from pyshacl import validate
from rdflib import Graph, Namespace, RDF, RDFS, URIRef

REPO_ROOT = Path(__file__).resolve().parents[3]
COMMON_DIR = REPO_ROOT / "skills" / "common"
if str(COMMON_DIR) not in sys.path:
    sys.path.insert(0, str(COMMON_DIR))

# run_workspace lives in skills/common, which is put on sys.path above; it is required.
from run_workspace import RunWorkspace, atomic_write_json

SH = Namespace("http://www.w3.org/ns/shacl#")
HG_NS = "https://cair-nepal.org/heritagegraph/"


def short(term):
    s = str(term)
    for sep in ("#", "/"):
        if sep in s:
            return s.rsplit(sep, 1)[-1]
    return s


def shape_coverage(data, shapes):
    """How many data nodes each targetClass shape actually matched. A shape that matches nothing
    validated nothing, so coverage is what makes a CONFORMS verdict meaningful."""
    typed = {}
    for s, o in data.subject_objects(RDF.type):
        typed.setdefault(o, set()).add(s)
    targets = {}
    for shape, cls in shapes.subject_objects(SH.targetClass):
        targets.setdefault(shape, set()).update(typed.get(cls, set()))
    matched = {short(shape): len(nodes) for shape, nodes in targets.items() if nodes}
    return {
        "shapes_total": len(targets),
        "shapes_matched": len(matched),
        "matched": dict(sorted(matched.items())),
    }


def superclass_closure(ontology: Graph) -> dict:
    """{class: {named superclasses}} from rdfs:subClassOf, ignoring restriction blank nodes."""
    closure = {}
    for cls in set(ontology.subjects(RDFS.subClassOf, None)):
        if isinstance(cls, URIRef):
            closure[cls] = {c for c in ontology.transitive_objects(cls, RDFS.subClassOf)
                            if isinstance(c, URIRef) and c != cls}
    return closure


def with_inherited_types(data: Graph, closure: dict):
    """Copy of `data` where every typed node also carries its ontology superclasses."""
    out = Graph()
    for t in data:
        out.add(t)
    added = 0
    for node, cls in list(data.subject_objects(RDF.type)):
        for sup in closure.get(cls, ()):
            if (node, RDF.type, sup) not in out:
                out.add((node, RDF.type, sup))
                added += 1
    return out, added


def main():
    ap = argparse.ArgumentParser(description="Validate an RDF graph against SHACL shapes.")
    ap.add_argument("graph", nargs="?", default=None, help="Path to graph Turtle file or run directory")
    ap.add_argument("--run-dir", default=None, help="Pipeline run directory")
    ap.add_argument("--shapes", default=None, help="Path to SHACL shapes file")
    ap.add_argument("--report", default=None, help="Path to output validation JSON report")
    ap.add_argument("--domain-shapes", default=None,
                    help="Hand-written domain shapes (default: assets/shapes/HeritageGraph.domain.shacl.ttl)")
    ap.add_argument("--no-domain-shapes", action="store_true", help="Apply only --shapes")
    ap.add_argument("--ontology", default=None,
                    help="Ontology whose rdfs:subClassOf closure types nodes before validation "
                         "(default: schemas/HeritageGraph.ttl; 'none' to skip)")
    ap.add_argument("--allow-crm-only", action="store_true",
                    help="Accept a graph with no heritageGraph: instances (CIDOC-CRM alternate mapping)")
    args = ap.parse_args()

    ws = None
    graph_path = None
    report_path = None

    if args.run_dir or (args.graph and Path(args.graph).is_dir()):
        run_path = Path(args.run_dir if args.run_dir else args.graph)
        if RunWorkspace:
            try:
                ws = RunWorkspace.find(run_path)
            except Exception:
                ws = RunWorkspace(run_path)
            graph_path = ws.artifact_path(3)
            report_path = ws.artifact_path(4)
        else:
            graph_path = run_path / "03_graph.ttl"
            report_path = run_path / "04_shacl_report.json"
    elif args.graph:
        graph_path = Path(args.graph)
    else:
        ap.error("Must provide either graph file path or --run-dir")

    if args.report:
        report_path = Path(args.report)

    shapes_path = args.shapes
    if not shapes_path:
        default_shape = Path(__file__).resolve().parent.parent / "assets" / "shapes" / "HeritageGraph.shacl.ttl"
        if not default_shape.exists():
            default_shape = Path(__file__).resolve().parent.parent / "assets" / "shapes" / "cidoc-crm.shacl.ttl"
        if not default_shape.exists():
            default_shape = REPO_ROOT / "schemas" / "HeritageGraph.shacl.ttl"
        if default_shape.exists():
            shapes_path = str(default_shape)
        else:
            ap.error("the following arguments are required: --shapes")

    domain_path = None
    if not args.no_domain_shapes:
        domain_path = Path(args.domain_shapes) if args.domain_shapes else (
            Path(__file__).resolve().parent.parent / "assets" / "shapes" / "HeritageGraph.domain.shacl.ttl")
        if not domain_path.exists():
            ap.error(f"domain shapes not found: {domain_path} (pass --no-domain-shapes to skip)")
    ontology_path = None
    if (args.ontology or "").lower() != "none":
        ontology_path = Path(args.ontology) if args.ontology else REPO_ROOT / "schemas" / "HeritageGraph.ttl"
        if not ontology_path.exists():
            ap.error(f"ontology not found: {ontology_path} (pass --ontology none to skip)")

    stage_inputs = [graph_path, Path(shapes_path)] + [p for p in (domain_path, ontology_path) if p]
    stage_cm = (
        ws.stage(4, "validate", {"shapes": str(shapes_path), "graph": str(graph_path),
                                 "domain_shapes": str(domain_path) if domain_path else None,
                                 "ontology": str(ontology_path) if ontology_path else None},
                 inputs=stage_inputs)
        if ws else nullcontext(SimpleNamespace(metrics={}, outputs=[], status="success", error=None))
    )
    try:
        with stage_cm as st:
            if not graph_path.exists():
                raise FileNotFoundError(f"could not find graph file: {graph_path}")
            data = Graph().parse(str(graph_path), format="turtle")
            shapes = Graph().parse(str(shapes_path), format="turtle")
            if domain_path:
                shapes.parse(str(domain_path), format="turtle")

            inherited = 0
            target = data
            if ontology_path:
                target, inherited = with_inherited_types(data, superclass_closure(Graph().parse(str(ontology_path))))

            conforms, report_graph, _ = validate(target, shacl_graph=shapes, inference="none",
                                                 advanced=True, allow_warnings=True)

            violations = []
            for r in report_graph.subjects(RDF.type, SH.ValidationResult):
                def one(p):
                    return next(report_graph.objects(r, p), None)
                violations.append({
                    "focusNode": str(one(SH.focusNode)),
                    "path": str(one(SH.resultPath)) if one(SH.resultPath) else None,
                    "constraint": short(one(SH.sourceConstraintComponent)),
                    "severity": short(one(SH.resultSeverity)) if one(SH.resultSeverity) else "Violation",
                    "message": str(one(SH.resultMessage)) if one(SH.resultMessage) else None,
                })
            violations.sort(key=lambda v: (v["focusNode"], v["path"] or "", v["constraint"]))
            warnings = [v for v in violations if v["severity"] != "Violation"]
            violations = [v for v in violations if v["severity"] == "Violation"]

            coverage = shape_coverage(target, shapes)
            hg_instances = sum(1 for _, o in data.subject_objects(RDF.type) if str(o).startswith(HG_NS))
            vacuous = coverage["shapes_matched"] == 0 or (hg_instances == 0 and not args.allow_crm_only)
            conforms = bool(conforms) and not vacuous

            summary = {
                "conforms": conforms, "vacuous": vacuous, "triples": len(data),
                "heritagegraph_instances": hg_instances, "shape_coverage": coverage,
                "inherited_types_added": inherited,
                "violations": violations, "warnings": warnings,
            }
            if report_path:
                report_path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_json(report_path, summary)


            st.status = "success" if conforms else "violations"
            st.metrics.update({
                "conforms": conforms,
                "vacuous": vacuous,
                "triples": len(data),
                "violations_count": len(violations),
                "warnings_count": len(warnings),
                "shapes_matched": coverage["shapes_matched"],
            })
            if report_path:
                st.outputs.append(report_path)
    except Exception as e:
        # A crash (bad input, parser or engine failure) is rc 2, distinct from violations (rc 1).
        print(f"could not run validation: {e}", file=sys.stderr)
        return 2

    for w in warnings:
        print(f"  warning: {w['focusNode']}  [{w['constraint']}]  {w['message']}")
    if conforms:
        print(f"CONFORMS ({len(data)} triples checked, {coverage['shapes_matched']} shapes matched, "
              f"{len(warnings)} warning(s))")
        return 0
    if vacuous:
        print("FAILS: vacuous graph - no heritageGraph: instances matched any shape; "
              "nothing was validated (use --allow-crm-only for the CIDOC-CRM alternate mapping)")
        return 1
    print(f"FAILS: {len(violations)} violation(s)")
    for v in violations:
        print(f"  - {v['focusNode']}  [{v['constraint']}]  {v['message']}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
