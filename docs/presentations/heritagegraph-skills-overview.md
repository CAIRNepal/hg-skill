---
marp: true
theme: default
paginate: true
size: 16:9
title: HeritageGraph Skills — Architecture and Knowledge Graph Creation Pipeline
description: Technical walkthrough of the hg-skill repository for automated, ontology-grounded cultural heritage knowledge graph construction.
style: |
  section {
    font-size: 19px;
    padding: 30px 48px;
    line-height: 1.35;
  }
  h1 {
    font-size: 30px;
    color: #0f2d59;
    margin-bottom: 0.4em;
  }
  h2 {
    font-size: 24px;
    color: #1e40af;
    margin-bottom: 0.3em;
  }
  h3 {
    font-size: 19px;
    color: #2563eb;
    margin-bottom: 0.2em;
  }
  p, li {
    font-size: 17px;
  }
  code {
    font-size: 15px;
    background-color: #f1f5f9;
    padding: 1px 4px;
    border-radius: 3px;
    color: #0f172a;
  }
  pre code {
    font-size: 13px;
    line-height: 1.25;
    background-color: #f8fafc;
  }
  table {
    font-size: 14px;
    border-collapse: collapse;
    width: 100%;
  }
  th, td {
    padding: 6px 10px;
    border: 1px solid #cbd5e1;
  }
  th {
    background-color: #f1f5f9;
    color: #0f2d59;
  }
  .highlight {
    background-color: #eff6ff;
    border-left: 4px solid #2563eb;
    padding: 6px 12px;
    margin: 8px 0;
  }
  .lead-slide {
    text-align: center;
    display: flex;
    flex-direction: column;
    justify-content: center;
    background: linear-gradient(135deg, #0f2d59 0%, #1e40af 100%);
    color: white;
  }
  .lead-slide h1 {
    color: #ffffff;
    font-size: 38px;
  }
  .lead-slide h2 {
    color: #93c5fd;
    font-size: 24px;
    font-weight: 400;
  }
  .lead-slide p {
    color: #e2e8f0;
    font-size: 18px;
  }
  footer {
    font-size: 11px;
    color: #64748b;
  }
---

<!-- _class: lead-slide -->

# HeritageGraph Skills (`hg-skill`)
## An LLM-Minimal, Gated Pipeline from Archival Records to Ontology-Grounded RDF

**Centre for Artificial Intelligence Research Nepal (CAIR-Nepal)**
*Architecture, design rationale, and evaluation design*

<!--
DEVELOPER NOTE
This deck is grounded in the repository at branch `rewrite/strip-claude-trailer` (base commit b0c0dee).
Every file path on a slide exists in the repo. Every number is either read from a file or labelled
"planned" or "design". If you change code, re-check the slide that cites it. Speaker notes like this
one carry developer-facing detail; slide bodies carry the argument.
-->

---

# How to read this deck

| Audience | Read | Skip |
|---|---|---|
| **Researchers / reviewers** | Parts I, IV, VI, VIII (thesis, mechanisms, evaluation, limits) | Part VII |
| **New developers** | Parts II, III, VII (layout, stages, workflow, extension) | Part VI statistics |
| **Heritage domain experts** | Parts I, III (Stages 2 and 6), V | Part VII |

* **[DEV]** slides are developer notes: where the code is, how to change it, what breaks.
* **[ACADEMIC]** slides state a claim, the evidence for it, and what is *not* yet shown.
* Evidence status is explicit: *verified in repo*, *design decision (ADR)*, or *planned*.
* The evaluation (Part VI) is a **protocol and a working harness, not results**. No performance numbers are claimed.

---

# Contents

1. **Part I** Problem, thesis and contributions
2. **Part II** Architecture: seven stages, one run directory
3. **Part III** Stage-by-stage walkthrough (00 to 06)
4. **Part IV** Design mechanisms: schema-driven code, determinism, competency questions
5. **Part V** Worked example from the golden fixture
6. **Part VI** Evaluation design: research questions, baselines, protocol
7. **Part VII** Developer guide: setup, tests, CI, extending, pitfalls
8. **Part VIII** Limitations, open questions, roadmap

---

<!-- _class: lead-slide -->

# Part I
## Problem, Thesis and Contributions

---

# [ACADEMIC] The problem: heritage records are not generic text

* **Heterogeneous sources**: scanned survey PDFs, temple inventories (CSV/XLSX), JSON catalogs, plain-text transcriptions, TEI-XML editions.
* **Living heritage**: structures are tied to custodial institutions (*Guthi*), rituals, festivals and syncretic Newar Buddhist-Hindu worship. The model must carry these relations, not only "a building with a date".
* **Multiple calendars**: Nepal Sambat, Vikram Sambat, Shaka Samvat, CE. An unmarked year in a Nepali source is often VS, and an Indic year straddles two CE years.
* **Homonymy is the main identity hazard**: many "Narayan Mandir", two "Balkumari Temple"s (ADR-0006, ADR-0007).
* **Access is not uniform**: some knowledge is Guthi-internal or sacred and must not be published openly.

**Failure of the naive approach.** An LLM asked to "write the RDF" chooses classes, properties and *subject IRIs* itself. Its output can be valid and wrong at once: SHACL checks shape, not truth.

---

# [ACADEMIC] Thesis and contributions

**Thesis.** *Restrict the LLM to schema-constrained extraction. Do everything else with deterministic, schema-derived code and explicit gates.* The expected benefit is fewer identity errors and fewer unsupported triples than LLM-direct RDF, even when the baseline gets SHACL repair feedback. (A hypothesis: see Part VI.)

| # | Contribution | Where (verified in repo) |
|---|---|---|
| C1 | One LinkML schema drives extraction validation, mapping and shapes | `schemas/HeritageGraph.yaml`, `generate_mapping.py` |
| C2 | Identity owned by deterministic Stage 2: *reuse before mint*, homonym guard, honest confidence | ADR-0007, `resolve_entities.py` |
| C3 | Two gates: non-vacuous SHACL, then a duplicate diff against the published KG | `validate.py`, `diff_graph.py` |
| C4 | Per-fact evidence spans and three rights tiers carried into the bundle | `skills/common/evidence.py`, `package_bundle.py` |
| C5 | Provenance by run directory and manifest; atomic and re-runnable | `skills/common/run_workspace.py`, ADR-0003 |
| C6 | An evaluation harness: baselines, ablations, splits, paired statistics | `eval/`, `evals/evals_plan.md` |

---

# [ACADEMIC] Design principles

1. **LLM only where judgement is irreplaceable.** Stage 1 extraction is the single non-deterministic step.
2. **The schema is the single source of truth.** Mapping, YARRRML and extraction validation are generated from, or checked against, `HeritageGraph.yaml` (ADR-0002, ADR-0005).
3. **Identity is not the LLM's job.** Subject IRIs are decided in Stage 2 by lookup, not by prompt (ADR-0007).
4. **A wrong link is worse than no link.** Ambiguity goes to a human queue, not to an automatic merge.
5. **Gates must be able to fail.** Empty graphs fail SHACL as vacuous; duplicates fail the diff gate.
6. **Everything is traceable.** Source hash, schema version, git commit, stage attempts, evidence spans.
7. **Rights travel with the data.** Sensitivity is computed per entity and applied at packaging.

---

<!-- _class: lead-slide -->

# Part II
## Architecture: Seven Stages, One Run Directory

---

# Pipeline at a glance

```
 RAW (PDF | CSV/TSV/XLSX | JSON | .txt | TEI .xml/.tei)
   │  00 ingest            skills/01_heritage-extract/scripts/ingest_raw.py
   ▼  00_preprocessed.json  chunks + evidence spans + sensitivity + candidate tags
   │  01 extract  [LLM]    agent follows 01_heritage-extract/SKILL.md
   ▼  01_extracted.json     LinkML Container, checked by validate_extraction.py
   │  02 resolve           KG mirror → gazetteers → Wikidata / Getty / LUX
   ▼  02_resolved.json + 02_review_queue.json
   │  03 map               generated mapping, pure rdflib
   ▼  03_graph.ttl
   │  04 validate  ◆ GATE  pySHACL + coverage (rejects vacuous passes)
   ▼  04_shacl_report.json          violations → back to Stage 1
   │  05 diff      ◆ GATE  vs local Oxigraph mirror of the published KG
   ▼  05_diff_report.json           duplicates → back to Stage 2
   │  06 bundle            N-Quads + PROV-O + evidence + rights + checksums
   ▼  06_contribution_bundle/  →  pull request
```

* **Only Stage 1 uses an LLM.** Stage 00 is the ingest half of the `01_heritage-extract` skill.
* `skills/00_heritage-to-rdf` orchestrates stages 02 to 04 inside a run directory. `hg run` adds 05 and 06.

---

# [DEV] Repository layout

```
hg-skill/
├── schemas/     HeritageGraph.yaml (LinkML) · .ttl (ontology) · .shacl.ttl · SOURCES.md
├── skills/
│   ├── heritagegraph-contribute/        the ONE installed entry skill (npx skills add)
│   ├── 00_heritage-to-rdf/              orchestrator (stages 02-04)
│   ├── 01_heritage-extract/             ingest, scanner, calendar_convert, validate_extraction
│   ├── 02_heritage-entity-resolution/   resolve_entities, lookup_{mirror,wikidata,getty,lux}, gazetteers/
│   ├── 03_heritage-rdf-mapper/          map_to_rdf, generate_mapping, assets/mappings/*.yaml
│   ├── 04_heritage-shacl-validate/      validate.py, assets/shapes/*.shacl.ttl
│   ├── 05_heritage-diff/                diff_graph.py
│   ├── 06_heritage-contribute/          package_bundle.py
│   └── common/                          run_workspace, evidence, eval_condition (package `hg_common`)
├── src/hg/      CLI facade: cli, sync, doctor, mirror, cache
├── eval/        evaluation harness (package `eval`)
├── evals/       evals_plan.md: evaluation and paper plan
├── tests/       56 modules, 451 collected tests; competency/, fixtures/, golden/
├── docs/        adr/0001-0007 · proposals/ · spec-*.md
└── .github/workflows/   contributions-ci · validate-skills · release
```

<!--
DEVELOPER NOTE
pyproject.toml maps package `hg` to src/hg, `hg_common` to skills/common, and ships `eval`.
Install MUST be editable (`pip install -e ".[dev]"`): the CLI locates skills/, schemas/ and runs/
relative to the checkout. `hg doctor` and `hg run` refuse a non-editable layout.
Only `heritagegraph-contribute` is installed into agents; the numbered skills are internal.
-->

---

# [DEV] Run workspace and manifest (ADR-0003)

```
runs/<date>_<slug>/
├── manifest.json          provenance envelope
├── archive/               earlier manifests kept by `hg run --force`
├── 00_preprocessed.json   01_extracted.json   02_resolved.json   02_review_queue.json
├── 03_graph.ttl           04_shacl_report.json   05_diff_report.json
└── 06_contribution_bundle/
```

**Manifest records**: source SHA-256, git commit and dirty flag, schema version, hashes of mapping, shapes and gazetteers, mirror snapshot hash and whether it was verified, and per stage an append-only `attempts[]` with timestamps, status, error, and `{path, sha256}` of every input and output.

**Safety properties (each has a test)**
* Atomic writes: no half-written artifact (`test_atomic_write.py`).
* A crashed stage is `failed`, never left `in_progress` (`test_stage_lifecycle.py`).
* Editing `01_extracted.json` invalidates downstream output (`test_stale_artifacts.py`).
* Re-init is refused without `--force`; manifest updates are locked (`test_run_reinit.py`, `test_run_workspace.py`).

---

<!-- _class: lead-slide -->

# Part III
## Stage-by-Stage Walkthrough

---

# Stage 00/01: Ingestion and the extraction contract

**Ingest** (`ingest_raw.py` → `ingest_pdf.py`, `ingest_tabular.py`, `ingest_text.py`)
* Suffixes: `.pdf .csv .tsv .xlsx .json .txt .xml .tei` (`test_stage0_text_tei.py`, `test_stage1_pdf.py`, `test_stage1_tabular.py`).
* Every chunk carries an `evidence_span` (page, paragraph or table cell), a `sensitivity` tier and a `license`.
* Conservative OCR-noise repair on the text layer. Scanned pages are *flagged* (`is_scanned`), **not OCR'd**.

**Scan** (`recognize_heritage.py`): lexicons are read from the LinkML enums, so they cannot drift from the schema. It tags Guthi types, architectural styles, NS/VS/ŚS/CE dates with ISO bounds, eras and traditions, and seeds the extraction prompt with verified candidates.

**Extract** (agent, `01_heritage-extract/SKILL.md`): writes a LinkML `Container` with `structures`, `iconographic_objects`, `persons`, `guthis`, `festivals`, `production_events`, `places`.

**Validate** (`validate_extraction.py`): required fields, enum bounds, slot ranges, evidence-link referential integrity. This feedback loop is what the `A-noFeedback` ablation switches off.

---

# Stage 01: Dates are computed by code, not by the model

`calendar_convert.py` turns an era date into a **conservative Gregorian interval** (CIDOC `P82a`/`P82b`, `xsd:dateTime`).

| Era | CE start | Bounds returned |
|---|---|---|
| Nepal Sambat (NS) | N + 879 | `(N+879)-10-01 .. (N+880)-11-30` |
| Vikram Sambat (VS/BS) | N − 57 | `(N−57)-03-01 .. (N−56)-11-30` |
| Shaka Samvat (ŚS) | N + 78 | `(N+78)-03-01 .. (N+79)-04-30` |
| CE / BCE | N / 1−N | calendar year (astronomical for BCE, XSD 1.1) |

* A bare year with **no era is refused**: in Nepali sources it is often VS.
* "c." marks `Circa` and **never widens bounds by an invented margin**.
* Windows absorb Julian/Gregorian drift before the Gregorian reform.
* Exit 1 means "not understood": record the text, leave bounds empty.

*Why*: calendar arithmetic is the kind of task an LLM does confidently and wrongly. Tests: `test_calendar_convert.py`.

---

# Stage 02: Entity resolution (ADR-0006, ADR-0007)

**Lookup order** (`resolve_entities.py`): **KG mirror** (`lookup_mirror.py`) → curated gazetteers (`gazetteer_match.py`) → Wikidata (`wbsearchentities`), Getty AAT/ULAN/TGN (SPARQL), Yale LUX (Linked Art).

| Status | Meaning | Review queue |
|---|---|---|
| `linked` | an existing KG entity, or a confident gazetteer match | no |
| `ambiguous` | several candidates, or a lone label hit the context does not support | **yes** |
| `local` | nothing found; a `<kind>/<slug>` URI is *proposed* | **yes** |

**Reuse before mint.** On a link to an existing HeritageGraph IRI, Stage 2 **replaces the Container id and every reference to it**. The old id is kept in `resolution.original_id`. External authorities (Wikidata, Getty, LUX) **never replace the subject**; they become `skos:*Match` triples.

---

# Stage 02: Why the guards exist

**Gazetteer homonym guard.** A row links automatically only if its `kind` equals the entity's kind **and** either it comes from `curated-links.csv` (a human decision) **or** it is the only same-kind row **and**, for homonym-prone kinds (structure, object, person, group, event), it shares a non-generic context word with the mention.

**Honest confidence.** `confidence_basis` is `exact-uri`, `human`, `rule-prior` (a fixed value per rule, **not a calibrated probability**) or `none`. Local proposals carry `null`.

**Visible failures.** A failed mirror, Wikidata, Getty or LUX lookup is written to the queue item's `lookup_errors`. It never looks like "no candidates".

**Curation compounds.** `--interactive` opens a terminal review. Decisions append to `curated-links.csv` with `curator`, `curated_at`, `mapping_justification` (`semapv:ManualMappingCuration`) and `source_run`, following SSSOM.

*Trade-off accepted in ADR-0007*: fewer automatic links, more review items. A false merge costs more than a false split.

---

# Stage 02: Graded matches, not blanket `exactMatch`

| `match_type` | RDF predicate | Use |
|---|---|---|
| `exact` | `skos:exactMatch` | same concept |
| `close` | `skos:closeMatch` | similar or syncretic concept |
| `broad` | `skos:broadMatch` | specific style → general AAT term |
| `narrow` | `skos:narrowMatch` | general → specific |
| `sameAs` | `owl:sameAs` | co-referent physical individual |

Tests: `test_stage3_entity_links.py`, `test_resolution_identity.py`; the mirror path in `test_stage2_mirror_resolution.py` and `test_mirror_type_gate.py` (a candidate's RDF type must be compatible with the entity's kind before it can match).

<!--
DEVELOPER NOTE
Type gate: src/hg/mirror.py::_is_compatible_type compares the CLASS NAME (last path or fragment
segment), not the whole IRI, so the namespace "heritagegraph" can never match a kind. The
kind→class table lives in the same function. Add a class there if you add a kind.
-->

---

# Stage 03: Deterministic triplification from a generated mapping

* `map_to_rdf.py` (pure Python, rdflib) applies a declarative mapping. No LLM, no network.
* `generate_mapping.py` compiles `HeritageGraph.yaml` into **`heritagegraph.yaml`** (native) and **`heritagegraph.yarrrml.yaml`** (W3C YARRRML, ADR-0005). Hand exceptions live in `heritagegraph.overrides.yaml`.
* **Freshness gate**: `generate_mapping.py --check` exits 1 if committed mappings drift from the schema (`test_stage3_generate_mapping.py`).
* Unmapped fields are counted in metrics so data is not silently dropped.
* `cidoc-crm.yaml` is an alternate target. The **native HeritageGraph mapping is the default** (ADR-0004).

**Known limit.** The Container has no type-designator slot yet, so every structure is emitted as `heritageGraph:ArchitecturalStructure`, never `Temple`, `Stupa`, etc. (GLOSSARY.md).

**Determinism test.** `test_golden_fixture_isomorphism.py` compares output with `tests/fixtures/golden_expected.ttl` by graph isomorphism, so blank-node and ordering noise cannot hide or fake a difference.

---

# Stage 04: A quality gate that can fail

* `validate.py`: pySHACL against shapes in `skills/04_heritage-shacl-validate/assets/shapes/`:
  `HeritageGraph.shacl.ttl` (82 node shapes, upstream), `HeritageGraph.domain.shacl.ttl` (domain rules), `cidoc-crm.shacl.ttl` (alternate target).
* **Per-shape coverage.** A graph with wrong prefixes can report `conforms: true` while *no shape matched any node*. Stage 4 computes coverage and fails such runs as **vacuous** (`test_stage4_coverage.py`).
* **Domain shapes** add rules the upstream shapes lack (`test_stage4_domain_shapes.py`).
* A violation returns the run to Stage 1; the report names the focus node and path.

**[ACADEMIC] Claim and its limit.** SHACL establishes *structural* conformance. It does not establish that the temple exists or that the Guthi is right. This "validity vs correctness" gap is itself measured in RQ4.

---

# Stage 05: Duplicate gate against the published KG

* `hg sync` downloads the latest KG snapshot (checksummed, anonymous access to the CAIR-Nepal open-data bucket) into a cache.
* `src/hg/mirror.py` loads it into an **embedded Oxigraph** store (`pyoxigraph`): no server, no daemon.
* `diff_graph.py::compute_diff` classifies each subject in the run graph:

| Class | Rule |
|---|---|
| `existing_references` | subject or object IRI is exactly in the mirror |
| `suspected_duplicates` | new IRI, but the mirror has an exact label match **or** a candidate scoring ≥ 0.85 |
| `new_entities` | everything else |

* Exit code 1 on unreviewed suspected duplicates (`--no-fail` to report only). Output: `05_diff_report.json`.

**Why this stage exists.** Duplicate minting is the main contributor failure mode, and SHACL **cannot** detect it (`docs/spec-local-kg-mirror-pyoxigraph-contributions.md`).

---

# Stage 06: Contribution bundle, evidence and rights

`package_bundle.py` writes `06_contribution_bundle/`:

| File | Content |
|---|---|
| `contribution-graph.nq` | triples in this contribution's **named graph**, plus a `<graph>/meta` graph |
| `provenance.ttl` | PROV-O activity, `wasAssociatedWith`, `wasGeneratedBy`, `wasDerivedFrom` source hash |
| evidence file | per-fact source spans (page, paragraph, cell) |
| `rights.json` | per-entity sensitivity and licence |
| `bundle.json` | UUID, timestamps, file checksums, `distribution` |

**Rights model** (`skills/common/evidence.py`): tiers `public` < `guthi-internal` < `restricted-sacred`. An entity takes the **most restrictive tier among its source chunks**. An entity with no linked chunk inherits the run's floor.
* `hg bundle` warns on restricted entities and sets `distribution: "restricted"`.
* `--public-only` drops every triple whose subject **or object** is restricted, so neither the fact nor the entity's existence is published. The count goes in `excluded_triples`.
* The bundle **flags and filters; it does not block.** Sharing a flagged bundle is a curator decision.

---

<!-- _class: lead-slide -->

# Part IV
## Design Mechanisms

---

# [ACADEMIC] The schema as single source of truth

```
              schemas/HeritageGraph.yaml + HeritageGraph-container.yaml  (LinkML, v2.0.0)
   ┌──────────────┬──────────────────┬───────────────────────┬──────────────────┐
   ▼              ▼                  ▼                       ▼                  ▼
 Stage 01       Stage 01          Stage 03                Stage 03          Stage 04
 enums →        Container         generate_mapping.py     YARRRML export    HeritageGraph
 scanner        validation        → heritagegraph.yaml    (ADR-0005)        .shacl.ttl
```

* **Argument.** Every place that could disagree about the model is derived from, or checked against, one file. Drift becomes a failing test, not a code-review hope.
* **Upstream tracking.** `schemas/SOURCES.md` records origin; `python scripts/update_ontology.py --ref <tag|branch>` fetches another release; `hg sync` fetches ontology assets.

**Ontology 2.0.0 and the `w3id.org` namespace** ([ADR-0008](../adr/0008-w3id-namespace-and-ontology-2.0.0.md)). All IRIs are under `https://w3id.org/heritagegraph/` (`cair-nepal.org` up to 1.1.0); local names are unchanged. `Container` now lives in `HeritageGraph-container.yaml`. The mirror rewrites the old prefix when it loads a legacy snapshot, so reuse-before-mint still matches the live graph, which was still on 1.1.0 and the old namespace when this was written.

| | Native HeritageGraph (default) | CIDOC-CRM (alternate) |
|---|---|---|
| Audience | Nepal heritage researchers, SPARQL | international museum interoperability |
| Living heritage | direct (`managedByGuthi`) | via events (`E12_Production`, `E7_Activity`) |
| Shapes | full | permissive subset |

---

# [ACADEMIC] Determinism boundary and reproducibility

| Stage | Deterministic? | Evidence |
|---|---|---|
| 00, 02\*, 03, 04, 05, 06 | yes, given pinned inputs | golden isomorphism, stale-artifact and atomic-write tests |
| 01 extract | **no (LLM)** | variance to be *measured* (E6) |

\* Stage 2 is deterministic given the same snapshot, gazetteers and network answers. Live Wikidata, Getty and LUX results can change. The manifest hashes the local inputs and `lookup_errors` records failures.

**Pinned dependencies** (`pyproject.toml`): `pyoxigraph 0.5.11`, `rdflib 7.6.0`, `pyshacl 0.40.1`, `jsonschema 4.26.0`, `pypdf 6.21.0`, `openpyxl 3.1.5`, `pyyaml 6.0.3`, `requests 2.34.2`.

**Provenance for the LLM step.** `record_extraction_provenance.py --run-dir ... --model-id ... --temperature ...` writes `01_extraction_provenance.json`, so the one stochastic stage is at least attributable.

*Stated honestly:* deterministic Stages 2 to 6 do **not** make a whole run bit-identical. The claim is "deterministic after extraction".

---

# [ACADEMIC] Competency questions: testing the model against use

`tests/test_competency_questions.py` runs **8 SPARQL questions** (`tests/competency/cq01` to `cq08`) against Stage 3 output of a small fixture (`tests/competency/container.json`).

| CQ | Question (abridged) |
|---|---|
| 01, 02 | Which Guthis manage which structures? Which structures are in a place? |
| 03 | Which Guthis maintain Pagoda-style structures in Lalitpur? |
| 04, 05 | Rituals of structures; Guthis with structures **and** rituals |
| 06, 07 | Construction dates; structures built before 1700 |
| 08 | Structures **without** a Guthi (negation) |

* Every `heritageGraph:` term in a query must be defined in `schemas/HeritageGraph.ttl`, so questions cannot drift from the ontology.
* **Method.** Competency questions are the standard ontology-engineering check that a model supports its intended queries. Here they are regression tests: if a mapping change breaks a real curator question, CI fails.
* Add one: drop `cqNN-*.rq` (first line `# CQ: ...`) in `tests/competency/` and the expected rows in the test.

---

<!-- _class: lead-slide -->

# Part V
## Worked Example from the Golden Fixture

---

# Input → Container (`tests/fixtures/golden_container.json`)

```json
{
  "id": "heritageGraph:batch-golden-fixture-01",
  "places": [
    { "id": "heritageGraph:place-patan", "name": "Patan", "sensitivity": "public" }
  ],
  "structures": [
    {
      "id": "heritageGraph:struct-krishna-mandir",
      "name": "कृष्ण मन्दिर (Krishna Mandir)",
      "note": "Stone temple in Patan Durbar Square",
      "existence_status": "Extant",
      "has_current_location": "heritageGraph:place-patan",
      "sensitivity": "public",
      "license": "CC-BY-4.0",
      "evidence_span": { "page_number": 1, "paragraph_span": [1, 2] }
    }
  ]
}
```

*The Devanagari label is kept verbatim beside the romanisation. Evidence, sensitivity and licence travel with the entity from the start.*

---

# Container → Graph (`tests/fixtures/golden_expected.ttl`)

```turtle
heritageGraph:place-patan a crm:E53_Place ;
    rdfs:label "Patan" ;
    dcterms:identifier "https://w3id.org/heritagegraph/place-patan"^^xsd:anyURI .

heritageGraph:struct-krishna-mandir a heritageGraph:ArchitecturalStructure ;
    rdfs:label "कृष्ण मन्दिर (Krishna Mandir)" ;
    dcterms:identifier "https://w3id.org/heritagegraph/struct-krishna-mandir"^^xsd:anyURI ;
    crm:P3_has_note "Stone temple in Patan Durbar Square" ;
    crm:P55_has_current_location heritageGraph:place-patan ;
    heritageGraph:existenceStatus <https://w3id.org/heritagegraph/ExistenceStatus#Extant> .
```

* **CIDOC-CRM properties** where the schema aligns them (`P55`, `P3`, `E53`); native classes elsewhere.
* Enum values become **IRIs** under `…/ExistenceStatus#`, not strings.
* This is the *golden* output: `test_golden_fixture_isomorphism.py` fails on any drift.

---

# What each stage does with this input

| Stage | Behaviour | Mechanism |
|---|---|---|
| 1 validation | passes: required fields present, `Extant` is a valid enum value | `validate_extraction.py` |
| 2 resolve | an entity matching nothing becomes `local` or `ambiguous` and enters `02_review_queue.json`; no external claim is made without a match | homonym guard |
| 4 validate | non-vacuous: both subjects fall under a shape | coverage check |
| 5 diff | against a snapshot (`tests/fixtures/mirror_snapshot.nt`): an existing IRI is `existing_references`; same label with a new IRI is `suspected_duplicates` | `compute_diff` |
| 6 bundle | `public` tier, `CC-BY-4.0`, one evidence span | `evidence.resolve` |

**Counter-example from ADR-0007.** The KG holds `heritageGraph:struct-nyatapola`; the agent wrote `heritageGraph:struct-tmp-1`. Before ADR-0007 the graph gained a second HeritageGraph IRI joined by `skos:exactMatch`. Now Stage 2 reuses the KG IRI as the subject and keeps `struct-tmp-1` as `resolution.original_id`.

<!--
DEVELOPER NOTE
An earlier version of this deck showed a "Patan Durbar Square survey" run with 54 triples and a
Wikidata Q-id. That run directory is not in the repository (runs/ holds only test runs), and the output
shape it showed (rdfs:comment, skos:exactMatch on the subject) does not match current mapper output.
It was removed rather than kept as unverifiable. For a real-document walkthrough, commit a fixture
(not runs/) and cite its files here. The table above states behaviour from code and tests; it was not
produced by a fresh end-to-end execution on this fixture.
-->

---

<!-- _class: lead-slide -->

# Part VI
## Evaluation Design

---

# [ACADEMIC] Status of the evaluation

| Component | Status |
|---|---|
| Research questions, hypotheses, protocols | written: `evals/evals_plan.md` |
| Harness: gold format, alignment, scoring, splits, stats, runner, pooling | **implemented**: `eval/`, many `test_eval_*.py` modules |
| Baselines B0, B1 | implemented: `eval/baseline_b0.py`, `eval/baseline_b1.py` |
| Ablation switches | implemented: `eval/conditions.py`, `skills/common/eval_condition.py` |
| **Expert-annotated benchmark** | **not yet built** (only `eval/fixtures/tiny_benchmark` and `identity_benchmark`, for harness tests) |
| **Results** | **none. This deck makes no performance claim.** |

Fixtures test the *harness*, not the system. Numbers produced from them are not findings.

---

# [ACADEMIC] Research questions and hypotheses

**RQ1 (central).** With the same model, documents and ontology, does schema-constrained extraction followed by deterministic mapping, KG-grounded conservative resolution and validation gates yield contributions that are **more semantically correct with fewer identity errors** than an LLM writing RDF directly, *even when that LLM gets SHACL repair feedback*?

| RQ | Question | Hypothesis |
|---|---|---|
| RQ1 | triple-level quality | **H1** Full > B1 on triple F1 |
| RQ2 | extraction accuracy and failure modes | error taxonomy by source type, class, date form |
| RQ3 | identity: false merges vs false splits | **H3** fewer false merges than LLM-direct; possibly more false splits, partly caught by the diff gate and queue |
| RQ4 | validity vs correctness | **H2** at similar SHACL conformance, fewer unsupported triples and wrong class/property choices |
| RQ5 | human effort (small study) | **H4** fewer edits and less time to correct Full than B1 |

Provenance and reproducibility are reported as **verified system properties (E6)**, not hypotheses.

---

# [ACADEMIC] Conditions and controls

| Condition | What it is | Isolates |
|---|---|---|
| **B0** | LLM writes Turtle directly from document + ontology | lower bound |
| **B1** | B0 + up to *k* SHACL repair rounds, KG candidates via `--snapshot` | **strongest feasible baseline** |
| **Full** | hg-skill batch mode, no human | the system |
| **A-noKG** | Full with the KG mirror removed from Stage 2 | identity grounding |
| **A-noFeedback** | Full with Stage 1 validation feedback disabled | the schema loop |

**Controls the claim needs** (`evals_plan.md` §2)
1. Correctness against an **independent expert gold standard**, never inferred from SHACL.
2. Same model, documents, ontology version (2.0.0) and tuning budget for every condition; prompts **frozen on dev** before test.
3. **URI-independent scoring**: system entities aligned to gold by *content* (`eval/align.py`).
4. **Paired per-document statistics** with confidence intervals and repeats (`eval/stats.py`; bootstrap, default 10,000 resamples).
5. **No leakage** of test facts into the snapshot, gazetteers or `curated-links.csv`.
6. **Memorisation check**: a second model, or an obscure-entity stratum.

---

# [DEV] Harness map: `hg eval ...`

```
hg eval run --benchmark BENCH --out OUT [--split dev|validation|test] [--lock-test]
            --conditions Full,B0,B1,A-noKG,A-noFeedback --reps 3
            [--extractor SPEC] [--llm SPEC] [--snapshot snapshot.nt] [--seed 0]
            [--s-minus-share 0.3] [--resamples 10000]
hg eval reproduce ...        # eval/reproducibility.py
```

| Concern | Module |
|---|---|
| gold format and validation | `eval/gold.py`, `eval/GOLD_FORMAT.md` |
| content-based entity alignment | `eval/align.py`, `eval/identity.py` |
| triple, attribute, date, relation scoring | `eval/triples.py`, `eval/attr_date_rel.py`, `eval/score.py` |
| splits and **test lock** | `eval/splits.py`: `--split test` is refused without `--lock-test` |
| paired stats, tables T2 to T5 | `eval/stats.py`, `eval/tables.py` |
| pooling export/import for annotation | `eval/pooling.py` |
| threshold tuning on dev | `eval/tune_threshold.py` |
| Stage-1 agent adapter | `--extractor`: `module:attr`, `file.py:attr`, `cmd:<template>`, or `predicted` |

`systems/<cond>/rep<k>` is wiped before each run. `run.json` records `test_locked` and the LLM seed. Reference: `eval/RUNNER.md`.

---

# [ACADEMIC] Experiments E1 to E6

| ID | RQ | Primary metric | Data needed |
|---|---|---|---|
| **E1** | RQ2 | entity F1 (type + label, relaxed match) | benchmark test split |
| **E2** | RQ1, RQ4 | **triple F1 after entity alignment**; validity–correctness gap | gold reference graphs |
| **E3** | RQ3 | **false-merge rate**; false splits, NIL F1, gate precision/recall | gold links + frozen snapshot (full, and with gold entities removed) |
| **E4** | RQ1 | headline triple F1: Full, B0, B1, A-noKG, A-noFeedback | paired per-document difference, CI excluding 0 |
| **E5** | RQ5 | edits and minutes to gold-quality output | 20 documents, 2 to 3 experts, counterbalanced |
| **E6** | system property | Stage 2 to 6 identity across reruns and OS; Stage-1 run-to-run F1; traceability of sampled triples | dev + test runs |

**Dataset decision** (`evals_plan.md` §5): no existing dataset suffices alone. Combine existing records with a **small newly annotated benchmark**, using a pooled-annotation protocol so baselines' extra triples are judged rather than assumed wrong.

**If hg-skill shows no advantage** (§9.7): report the validity–correctness gap, error taxonomy and provenance properties as the contribution.

---

# [ACADEMIC] Threats to validity (plan §9)

* **Weakest point**: the gold standard. Few annotators, niche domain. Agreement must be reported.
* **Strongest criticism**: Full benefits from engineering effort B1 did not get. Mitigation: equal tuning budget; B1 gets the repair loop and KG candidates.
* **Misleading results**: memorised famous monuments; snapshot leakage; SHACL conformance read as correctness; baseline extra triples counted wrong without pooling.
* **Rule-prior confidence** is not calibrated. Do not report it as a probability.
* **One ontology, one region**: generalisation is untested.
* **Minimum evidence before submission** (§9.5): locked test set, paired CIs, ablations, a second model, an expert-reviewed error taxonomy.

---

<!-- _class: lead-slide -->

# Part VII
## Developer Guide

---

# [DEV] Set up and daily loop

```bash
git clone https://github.com/CAIRNepal/hg-skill.git && cd hg-skill
pip install -e ".[dev]"          # editable only; Python 3.10+, CI uses 3.11
hg doctor [--no-network]         # python, packages, layout, cache, connectivity
hg sync                          # ontology assets + latest KG snapshot (checksummed)

# Stage 1 is an agent. Everything after is code:
python skills/01_heritage-extract/scripts/ingest_raw.py monuments.csv   # → runs/<date>_<slug>/
# ... agent writes 01_extracted.json, then:
python skills/01_heritage-extract/scripts/validate_extraction.py --run-dir runs/<id>
hg run runs/<id> [--interactive] [--mirror SNAPSHOT] [--force]   # 02 → 06
hg diff runs/<id> --mirror SNAPSHOT [--no-fail]                  # Stage 05 alone
hg bundle runs/<id> [--out DIR] [--public-only]                  # Stage 06 alone
```

* **Cache**: `--cache-dir`, else `$HG_CACHE_DIR`, else `~/.cache/heritagegraph`. A checksum mismatch is always an error.
* **Contributors** use the installed skill (`npx skills add CAIRNepal/hg-skill`). Its `bootstrap.py` clones at the `VERSION` ref into `~/.heritagegraph/hg-skill` with a separate venv.
* **Release**: `python scripts/release.py vX.Y.Z` builds a release commit with `VERSION` set, without moving your branch.

---

# [DEV] Tests and CI

* **451 tests collected across 56 modules** (`pytest --collect-only` on this branch).
* `contributions-ci.yml`: `hg doctor --no-network`, then quality gates and golden tests on `ubuntu-latest` and `windows-latest`, Python 3.11.
* `validate-skills.yml`: skill frontmatter, `lint_skills.py`, `assert_listed_skills.py`. `release.yml`: tag-triggered.

| If you change... | Expect to touch / see fail |
|---|---|
| `schemas/HeritageGraph.yaml` | `generate_mapping.py --check` fails until you regenerate mappings |
| the mapper or mapping | `test_golden_fixture_isomorphism.py`, `test_competency_questions.py` |
| Stage 2 matching | `test_resolution_identity.py`, `test_stage2_mirror_resolution.py`, `test_mirror_type_gate.py` |
| a SKILL.md | `test_skill_frontmatter.py`, `test_lint_skills.py`, `test_assert_listed_skills.py` |
| evidence or rights | `test_stage1_evidence_and_rights.py`, `test_evidence_rights.py`, `test_stage6_bundle.py` |
| the eval harness | the `test_eval_*.py` modules |

*Rule of thumb*: a behaviour worth an ADR sentence is worth a test that fails when it regresses.

---

# [DEV] Extension recipes

**Add a heritage class**: edit `schemas/HeritageGraph.yaml` (or take an upstream release via `update_ontology.py`) → `generate_mapping.py` → if it is a new kind, extend the kind map in `src/hg/mirror.py::_is_compatible_type` → add a fixture and golden file.

**Add an authority** (e.g. DANAM): a new `lookup_<name>.py` in Stage 2 returning the candidate shape that `lookup_lux.py` returns. Failures must populate `lookup_errors`, never raise or return empty silently. Decide the `match_type` in `resolve_entities.py`. Test with an HTTP stub (`test_lookup_lux.py` is the pattern).

**Add a competency question**: a `.rq` file plus expected rows.

**Add a rights tier**: `TIERS` in `skills/common/evidence.py`, the extraction schema enum, and `package_bundle.py`.

**Add an eval condition**: `CONDITIONS` in `skills/common/eval_condition.py` and the wiring in `eval/runner.py`.

**Conventions** (`AGENTS.md`, `GLOSSARY.md`, `docs/adr/`): use glossary terms; record decisions as ADRs; track work in GitHub Issues with the labels `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`.

---

# [DEV] Pitfalls we have already hit

1. **Vacuous SHACL pass**: wrong prefixes → zero shapes evaluated → "conforms". Fixed by the coverage gate.
2. **LLM-minted subject IRIs** duplicated KG entities (ADR-0007).
3. **Label-only gazetteer links** merged homonyms (ADR-0007).
4. **Namespace substring matched a "kind"** in the mirror type check. Compare the class name, not the IRI.
5. **Stale downstream artifacts** after editing `01_extracted.json`.
6. **Half-written files** after interrupted runs. Atomic writes everywhere.
7. **Eval harness bugs that flattered the system**: sub-threshold alignment weights (`2f88dec`), rerun contamination (`22b7f3d`), an ablation that did not remove the KG (`8d6ba02`). Scoring honesty is a recurring review item.
8. **Editable-install assumption**: a non-editable install breaks path discovery.
9. **Windows**: CRLF warnings, and shell quoting in `cmd:` extractor templates (`0681cef`).

<!--
DEVELOPER NOTE
Items 4 and 7 and 9 come from `git log`. Verify hashes with `git show <hash>` before quoting them elsewhere.
-->

---

<!-- _class: lead-slide -->

# Part VIII
## Limitations, Open Questions and Roadmap

---

# Limitations (stated plainly)

| Area | Limitation | Recorded in |
|---|---|---|
| Evaluation | no expert benchmark yet; no results | `evals/evals_plan.md` |
| Stage 1 | non-deterministic; accuracy unmeasured | E1, E6 |
| Ingest | scanned PDFs flagged but **not OCR'd** | Stage 00 |
| Identity | **minting scheme for new entities is open**: label slugs collide for homonyms; `uri-policy.md` asks for ASCII/IAST slugs but `slugify` keeps Unicode | ADR-0007 |
| Identity | graph subject for new entities is still the agent-written Container id | ADR-0007 |
| Confidence | `rule-prior`, not calibrated | ADR-0007 |
| Model | every structure emitted as `ArchitecturalStructure`; no type designator in Container | GLOSSARY.md |
| Rights | bundle flags and filters; it does not enforce access | `contribution-format.md` |
| Coverage | external authorities are thin for Newar heritage, so many entities will be `local` | by design: review queue |
| Scope | one ontology, one region | threats to validity |

---

# Open design question: minting new identifiers (ADR-0007)

Published IRIs **cannot change**, so this needs a project decision.

| Option | Example | Pro | Con |
|---|---|---|---|
| (a) **Opaque, never-reused IDs** minted by Stage 2 | `structure/hg-01J…` | names change, IDs do not; no collisions | not human-readable; names live only in labels |
| (b) **Place-disambiguated slugs** + collision check vs mirror | `structure/narayan-mandir-hadigaun` | readable | a renamed or moved place weakens stability |

**ADR-0007 notes that (a) is the usual practice for cultural-heritage identifiers.** Until decided, `resolution.uri` is only a *proposal* and the Container id is the subject.

---

# Roadmap

**Engineering**
1. Decide and implement the minting scheme (ADR-0007 follow-up).
2. Add a type-designator slot so subclasses (`Temple`, `Stupa`, `Chaitya`) are emitted.
3. Work through `docs/proposals/ontology-changes.md`.

**Research**
4. Build the annotated benchmark and annotation protocol (`evals_plan.md` §5).
5. Freeze prompts and thresholds on dev. Run the locked test split once per condition per repetition.
6. Report E1 to E6 with paired CIs, an error taxonomy and the validity–correctness gap.

**Ideas, not commitments**
7. OCR for scanned PDFs; Ranjana, Prachalit and Devanagari transliteration for inscriptions.
8. Rank review candidates by description similarity before human curation.
9. Federation with CAIR-Nepal's triple store.

*Items 1 to 6 come from repo documents. Items 7 to 9 are not documented in the repo as plans.*

---

# Summary

* **One idea**: confine the LLM to schema-constrained extraction; make everything else deterministic, schema-derived and gated.
* **Built and tested**: seven stages, a run/manifest model, identity ownership with homonym guards, two gates, evidence and rights in the bundle, competency questions, an evaluation harness with baselines and ablations.
* **Not yet shown**: that this beats LLM-direct RDF with SHACL repair. The harness and protocol exist; the benchmark and results do not.
* **Known limits**: minting scheme open, no OCR, uncalibrated confidence, single ontology.

---

<!-- _class: lead-slide -->

# Thank You

### Questions and Discussion

**HeritageGraph Skills (`hg-skill`)** · CAIR-Nepal
*Repository: [github.com/CAIRNepal/hg-skill](https://github.com/CAIRNepal/hg-skill)*
*Ontology: [cairnepal.github.io/heritagegraphontology](https://cairnepal.github.io/heritagegraphontology/)*
*Design records: `docs/adr/0001` to `0008` · Evaluation plan: `evals/evals_plan.md`*
