# Contribution Bundle Specification & Rights Metadata

This document defines the contribution bundle format produced by Stage 06 (`hg bundle`).

## Bundle Directory Layout

```
06_contribution_bundle/
├── bundle.json               # Bundle manifest, UUID, timestamps, and file checksums
├── contribution-graph.nq     # Content triples in the contribution's named graph, plus a `<graph>/meta` graph
│                             #   describing the dataset (DCAT + VoID + dcterms:accessRights); no timestamps
├── provenance.ttl            # PROV-O execution activity and lineage
├── manifest.json             # Copy of the transformation run manifest
├── evidence.json             # Per-entity source spans (page/paragraph/row), from the entity's source chunks
├── rights.json               # Per-entity sensitivity tier and licence, plus unlinked entities
├── diff_report.json          # Stage 05 diff vs. local KG mirror
└── shacl_report.json         # Stage 04 SHACL validation results
```

## Named Graph Typing

To enable clean merge, audit, attribution, and rollback semantics, all asserted triples in a contribution are scoped to a unique named graph:

```
https://w3id.org/heritagegraph/graph/contribution-<run_id>
```

In N-Quads format, every asserted fact includes this graph context as its fourth element.

## PROV-O Activity Envelope

Each contribution records a W3C PROV-O activity in `provenance.ttl`:
- `prov:Activity`: The pipeline run execution, tracking timestamps and tools used.
- `prov:wasAssociatedWith`: The contributor agent or curator.
- `prov:wasGeneratedBy`: Links the named graph entity to the activity.
- `prov:wasDerivedFrom`: Links the graph entity to the original source document checksum.

## Cultural Rights & Sensitivity Metadata

Cultural heritage records from Nepal often include sacred, secret, or esoteric knowledge (e.g., internal Guthi ritual records, tantric iconography, initiation texts).

HeritageGraph recognizes three sensitivity tiers in `rights.json`:
1. `public`: Unrestricted open access (published under CC-BY-4.0 or CC0).
2. `restricted-sacred`: Sacred knowledge with community restrictions; excluded from open downloads.
3. `guthi-internal`: Esoteric custodial records accessible only to verified guthi members.

### How an entity gets its tier

Ingestion tags every source chunk with a tier and a licence (`00_preprocessed.json`). The extraction schema forbids extra fields, so the agent records which chunks each entity came from in `01_evidence.json`:

```json
{"links": {"heritageGraph:struct-nyatapola": ["chunk-001", {"chunk_id": "chunk-004", "quote": "..."}]}}
```

An entity takes the **most restrictive** tier among its chunks (`restricted-sacred` > `guthi-internal` > `public`) and the set of their licences. An entity with **no** link is never assumed public when the source holds restricted material: it takes the most restrictive tier present in the run (`basis: "inferred-from-run"` in `rights.json`). `validate_extraction.py --run-dir` rejects links to unknown entities or chunks and notes entities that have none.

### What the bundle does with it

- `rights.json` lists each non-public entity, its basis, `restricted_distribution`, and `unlinked_entities`.
- `bundle.json` records `"distribution": "restricted"` when any entity is restricted, and `hg bundle` prints a warning: **a restricted bundle must not be published openly.**
- The `<graph>/meta` graph carries `dcterms:accessRights` for the dataset and for each restricted entity, so the restriction travels with the data.
- `hg bundle <run> --public-only` leaves out every triple whose subject or object is a restricted entity (so neither its facts nor its existence are published) and records the count as `excluded_triples`.

The bundle flags and filters; it does not block. Whether a flagged bundle may be shared is a curator decision.
