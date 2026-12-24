# ADR-0008: w3id.org namespace and HeritageGraph ontology 2.0.0

## Status
Accepted. Supersedes the namespace stated in ADR-0001 to ADR-0007, which are kept as written (they record the decisions of their time and use the `https://cair-nepal.org/heritagegraph/` namespace).

## Context
HeritageGraph ontology 2.0.0 (upstream CHANGELOG, 2026-12-20) moves the namespace from `https://cair-nepal.org/heritagegraph/` to the registered persistent identifier space `https://w3id.org/heritagegraph/`. Local names, classes, properties and enumeration values are unchanged; the ontology IRI is `https://w3id.org/heritagegraph/ontology` and the version IRI `https://w3id.org/heritagegraph/ontology/2.0.0`. The IRIs resolve through w3id.org, so they do not depend on the CAIR-Nepal host.

2.0.0 also carries the breaking changes of 1.1.0, which this repository had not yet taken (it was on 1.0.1): place coordinates use `crm:P168_place_is_defined_by` instead of `geo:asWKT`; an undeclared `hg:` property on an instance is a SHACL violation; `Stupa` and `Chaitya` are classes, not `ArchitecturalStyle` values; the Kumari tenure and endowment properties changed.

The `Container` root class is no longer in `HeritageGraph.yaml`. It is defined in `HeritageGraph-container.yaml`, which imports it, and upstream publishes the JSON Schema generated from it.

At the time of this change the live knowledge graph and its MCP server still reported ontology 1.1.0 and the old namespace.

## Decision
1. **Pin ontology 2.0.0** at upstream commit `8fe20d7c833686817e7f3dc1d3e249ba2ed99440` (2.0.0 is not yet tagged). `scripts/update_ontology.py` now also fetches `HeritageGraph-container.yaml` and `HeritageGraph.schema.json`, copies the shapes to Stage 4 and the JSON Schema to `skills/01_heritage-extract/assets/extraction.schema.json`. `hg sync` fetches the same five files.
2. **Mint and emit under `https://w3id.org/heritagegraph/`.** Every base-URI constant, default `--base`, fixture, mapping, shape and competency query was rewritten with the upstream migration rule (textual prefix replacement).
3. **Generate the mapping from the Container schema.** `generate_mapping.py` defaults to `HeritageGraph-container.yaml`. The checksum in the generated header covers that file and the schema files it imports, so a change to `HeritageGraph.yaml` alone is still detected.
4. **Read legacy snapshots through the new namespace.** `OxigraphMirror` rewrites the old prefix to the new one while loading `.nt`, `.ttl`, `.nq` and `.trig` snapshots and `load_text`, streaming in chunks. Without this, a snapshot still published under the old namespace would match nothing: Stage 2 would mint duplicates of entities the graph already has and Stage 5 would not see them, which is the failure ADR-0007 exists to prevent.
5. **Domain shapes follow the ontology.** The Himalayan-coordinates shape targets `crm:P168_place_is_defined_by`.

## Consequences
- **A contribution made now is not directly comparable with the live graph's IRIs until the platform migrates its graph and `hg_*` services to the new namespace.** Until then the bundle's IRIs are new-namespace and the live graph's are old-namespace; the mirror rewrite makes the pipeline's own reuse and diff checks correct, but a reviewer reading the live graph or the MCP server sees the old IRIs. Whoever merges a bundle must apply the same rewrite, or migrate the graph first.
- A mirror opened as an on-disk RocksDB store is not rewritten (it cannot be changed on read). Rebuild it from a snapshot file, or migrate the data.
- Unknown snapshot file extensions are loaded by Oxigraph's own format guess and are not rewritten.
- Bundles name the ontology version IRI `https://w3id.org/heritagegraph/ontology/<version>`.
- Runs created before this change keep their old-namespace artifacts; rerun them (`hg run --force`) to regenerate.
- Contributions that used `has_architectural_style: Stupa|Chaitya` should use the classes now; the enum values are deprecated upstream and the pipeline emits every structure as `ArchitecturalStructure` until the Container gains a type designator (see `docs/proposals/ontology-changes.md`).
