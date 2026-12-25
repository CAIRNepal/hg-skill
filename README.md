# HeritageGraph Skills (`hg-skill`)

Agent skills and a command-line tool that turn archival records, field surveys, PDF reports and heritage spreadsheets into **validated, ontology-grounded RDF** for the [HeritageGraph](https://cairnepal.github.io/heritagegraphontology/) platform by [CAIR-Nepal](https://cair-nepal.org).

You give it a document. It gives you a Turtle graph that conforms to the HeritageGraph ontology, has been checked against the published knowledge graph for duplicates, and is packaged with provenance so it can be reviewed and contributed.

- **Ontology-first.** Output is typed with HeritageGraph's own classes and properties, generated from the LinkML schema, not a hand-written approximation.
- **An LLM only where it is needed.** Extraction is the one AI step. Entity resolution, triplification, validation, diffing and packaging are deterministic code.
- **Gated.** A graph does not move on until it passes SHACL, and a contribution does not get bundled until it has been diffed against the live knowledge graph.
- **Traceable.** Every run lives in its own folder with a manifest that records the source file hash, tool versions, stage timings and metrics.

---

**Documentation:** <https://cairnepal.github.io/hg-skill/>: guides for heritage contributors (no programming needed) and for developers.

## Contents

- [Installation](#installation)
- [Quick start (development install)](#quick-start-development-install)
- [How it works](#how-it-works)
- [The `hg` command](#the-hg-command)
- [Run workspace](#run-workspace)
- [Running stages by hand](#running-stages-by-hand)
- [Living heritage recognition](#living-heritage-recognition)
- [Schemas and ontology versions](#schemas-and-ontology-versions)
- [Repository layout](#repository-layout)
- [Development](#development)
- [Further reading](#further-reading)

---

## Installation

Install the contributor skill into your AI coding agent with the [skills CLI](https://github.com/vercel-labs/skills). You do not need to clone anything by hand.

```bash
npx skills add CAIRNepal/hg-skill
```

This installs one skill, [`heritagegraph-contribute`](skills/heritagegraph-contribute/SKILL.md). The pipeline stage skills are internal and are not listed. On first use the skill runs its [bootstrap script](skills/heritagegraph-contribute/scripts/bootstrap.py), which clones this repository to `~/.heritagegraph/hg-skill` at the version in the skill's `VERSION` file and runs `pip install -e .` into a virtual environment beside it (`~/.heritagegraph/hg-skill-venv`), so `hg` and the stage scripts are available. Re-running it reuses the clone.

**Prerequisites:** Node.js 22.20 or later (for `npx`), git, and Python 3.10+ with pip.

### Per agent

Pass the agent id with `-a`. Add `-y` to skip prompts.

| Agent | Command | Project install path | `-g` (global) path |
|---|---|---|---|
| Claude Code | `npx skills add CAIRNepal/hg-skill -a claude-code` | `.claude/skills/` | `~/.claude/skills/` |
| Gemini CLI | `npx skills add CAIRNepal/hg-skill -a gemini-cli` | `.agents/skills/` | `~/.agents/skills/` |
| Codex | `npx skills add CAIRNepal/hg-skill -a codex` | `.agents/skills/` | `~/.agents/skills/` |

The CLI's own docs list `~/.gemini/skills/` for global Gemini CLI installs, but the current release installs to `~/.agents/skills/`. Check the path the CLI prints. Gemini CLI and Codex share `.agents/skills/`, so installing for one makes the skill visible to the other. Without `-a`, the CLI detects your agents or prompts.

### Selection flags

| Flag | Effect |
|---|---|
| `-a`, `--agent <ids>` | Choose agents (`claude-code`, `gemini-cli`, `codex`, ...) |
| `-s`, `--skill <names>` | Choose skills by name (here only `heritagegraph-contribute`) |
| `-g`, `--global` | Install for your user account instead of the current project |
| `-l`, `--list` | List the skills in the source without installing |
| `-y`, `--yes` | Non-interactive: skip all prompts |
| `--copy` | Copy files into each agent folder instead of symlinking |
| `--all` | All skills, all agents, no prompts |

Example, non-interactive and global: `npx skills add CAIRNepal/hg-skill -a claude-code -g -y`.

### Versions and updates

The default install tracks `main`. To pin a release tag, append `@tag`:

```bash
npx skills add CAIRNepal/hg-skill@v1.0.0 -a claude-code
```

The skill's `VERSION` file is set to the same tag, so the bootstrap clones matching tooling. To update, run `npx skills update` (add `-g` or `-p` for one scope) and `npx skills check` to see whether updates exist.

**Cutting a release (maintainers).** Run `python scripts/release.py vX.Y.Z`, then `git push origin vX.Y.Z`. The script builds a release commit with `VERSION` set to the tag on top of your current commit and tags it, without moving your branch, so `main` keeps `VERSION=main` and installs from `main` keep tracking `main`. The tag push triggers the release workflow.

### Telemetry

The skills CLI sends anonymous install telemetry to skills.sh. Opt out with `DISABLE_TELEMETRY=1` or `DO_NOT_TRACK=1` in the environment.

---

## Quick start (development install)

This is for working on the repository itself. To use the skill, see [Installation](#installation).

Requires **Python 3.10+** (CI runs on 3.11, on Linux and Windows).

```bash
git clone https://github.com/CAIRNepal/hg-skill.git
cd hg-skill

pip install -e ".[dev]"      # editable install: the `hg` command, pinned dependencies, pytest

hg doctor                    # check Python, packages, cache and connectivity
hg sync                      # fetch ontology assets and the latest KG snapshot
hg run runs/<run_id>         # run Stages 02-06 on a prepared run directory
```

Install in **editable mode only**. The CLI finds `skills/`, `schemas/` and `runs/` relative to the checkout, so a regular `pip install .` is not supported, and `hg doctor` and `hg run` say so when the layout is missing.

`hg run` expects the extraction step (Stage 01) to have produced `01_extracted.json` first. Extraction is performed by an AI agent following the [`01_heritage-extract`](skills/01_heritage-extract/SKILL.md) skill. If it is missing, `hg run` stops with a "Stage 1 extraction required" message. See [Running stages by hand](#running-stages-by-hand) for the full sequence.

If you are using Claude Code or another skills-aware agent, point it at [`skills/heritagegraph-contribute`](skills/heritagegraph-contribute/SKILL.md). It is the single entry point for contributors and walks through readiness checks, the pipeline, the duplicate check and packaging.

---

## How it works

```mermaid
flowchart LR
    Raw["Raw data<br/>PDF, CSV/TSV/XLSX, JSON, text"] --> S0["00 Ingest<br/>chunk, clean, scan"]
    S0 --> S1["01 Extract<br/>AI agent writes a LinkML Container"]
    S1 --> S2["02 Resolve<br/>link entities to URIs"]
    S2 --> S3["03 Map<br/>deterministic triplification"]
    S3 --> S4{"04 SHACL<br/>quality gate"}
    S4 -- violations --> S1
    S4 -- conforms --> S5{"05 Diff<br/>vs local KG mirror"}
    S5 -- duplicates --> S2
    S5 -- clean --> S6["06 Bundle<br/>N-Quads + PROV-O + rights"]
    S6 --> PR["Contribution pull request"]

    Vocab[("Local gazetteers<br/>KG mirror<br/>Wikidata, Getty, LUX")] -.-> S2
    Shapes[("HeritageGraph.shacl.ttl")] -.-> S4
    Mirror[("KG snapshot<br/>(hg sync)")] -.-> S5
```

| Stage | Skill | What it does | Artifact |
|---|---|---|---|
| **00/01** | [`01_heritage-extract`](skills/01_heritage-extract/SKILL.md) | Ingests PDFs (with OCR line repair), spreadsheets, JSON catalogs, plain text (`.txt`) and TEI-XML editions (`.xml`/`.tei`); tags living-heritage candidates; an AI agent structures the content into a schema-validated LinkML `Container`. | `00_preprocessed.json`, `01_extracted.json` |
| **02** | [`02_heritage-entity-resolution`](skills/02_heritage-entity-resolution/SKILL.md) | Grounds entities against the local KG mirror, curated gazetteers, Wikidata, Getty (AAT/ULAN) and LUX. Anything uncertain goes to a human review queue; `--interactive` opens a terminal review. | `02_resolved.json`, `02_review_queue.json` |
| **03** | [`03_heritage-rdf-mapper`](skills/03_heritage-rdf-mapper/SKILL.md) | Deterministic triplification using the [native HeritageGraph mapping](skills/03_heritage-rdf-mapper/assets/mappings/heritagegraph.yaml), generated from the LinkML schema. CIDOC-CRM is available as an alternate mapping. | `03_graph.ttl` |
| **04** | [`04_heritage-shacl-validate`](skills/04_heritage-shacl-validate/SKILL.md) | Validates the graph with pySHACL against `HeritageGraph.shacl.ttl`. Empty graphs are rejected as vacuous passes. | `04_shacl_report.json` |
| **05** | [`05_heritage-diff`](skills/05_heritage-diff/scripts/diff_graph.py) | Compares the new graph with the local KG mirror (embedded Oxigraph) and flags suspected duplicate entities before they are minted. | `05_diff_report.json` |
| **06** | [`06_heritage-contribute`](skills/06_heritage-contribute/scripts/package_bundle.py) | Packages a named-graph N-Quads file, PROV-O provenance, evidence and rights metadata, and checksums. | `06_contribution_bundle/` |

[`00_heritage-to-rdf`](skills/00_heritage-to-rdf/SKILL.md) is the orchestrator that runs stages 02-04 end to end inside a run directory.

---

## The `hg` command

`hg` is a small facade over the stages. After `pip install -e .` it is on your path (`python -m hg.cli` works too).

| Command | Purpose |
|---|---|
| `hg doctor [--no-network]` | Checks the Python version, required packages, repository layout, cache contents and, unless `--no-network`, connectivity to the remote endpoints. |
| `hg sync [--offline] [--ontology-only \| --snapshots-only]` | Downloads the ontology, SHACL shapes and the latest KG snapshot from the CAIR-Nepal open-data bucket (anonymous access), verifying checksums. A checksum mismatch is always an error. |
| `hg run <input-or-run-dir> [--interactive] [--mirror SNAPSHOT] [--force]` | Runs the pipeline stages on that run directory, then the diff gate (if a mirror is available) and the bundle. `--force` re-initialises an existing run and archives its previous manifest. |
| `hg diff <graph-or-run-dir> --mirror SNAPSHOT [--no-fail]` | Stage 05 on its own. Exits non-zero when suspected duplicates are found. |
| `hg bundle <run-dir> [--out DIR] [--public-only]` | Stage 06 on its own. Warns when entities come from restricted source material; `--public-only` leaves them (and links to them) out of the graph. |

Run `hg <command> --help` for every option.

**Cache location.** `sync`, `run` and `doctor` all use the same folder: `--cache-dir`, else `$HG_CACHE_DIR`, else `~/.cache/heritagegraph`. Unless you pass `--mirror`, `hg run` uses the snapshot named in the verified `snapshots/latest-manifest.json`, and refuses a snapshot whose checksum does not match.

---

## Curating a run

The pipeline turns what it is unsure about into questions, and the contributor answers them. Every answer is saved in the run's `decisions.jsonl`, replayed on the next run, and reversible.

| Command | Purpose |
|---|---|
| `hg status`, `hg next`, `hg decide`, `hg undo` | Where the run stands; one question at a time; record or revert the answer |
| `hg edit`, `hg explain`, `hg check`, `hg conflicts` | Change a fact (logged); show its source; run all checks |
| `hg find`, `hg schema`, `hg date` | Find an entity across scripts and spellings; allowed fields; NS, VS, Shaka and CE |
| `hg gaps`, `hg links`, `hg impact` | What the graph is missing, what connects, what a contribution adds |
| `hg runs`, `hg diff --between`, `hg merge`, `hg recheck` | Work across many runs and TTL files |
| `hg complete`, `hg ui` | Completion checklist and sign-off; local review page on 127.0.0.1 |
| `hg ingest`, `hg mcp` | Scans (needs Tesseract) and field packets; local MCP server |

Every command takes `--json`. Exit codes: 0 done, 1 something needs attention, 2 wrong use.

**Safeguards at bundling.** Exact locations of movable objects (idols, paubhas) are left out unless the contributor chooses to publish them, oral histories are left out without a `consent.json` record, and `review_summary.json` tells the platform reviewer what was decided, overridden or not checked. Location detection reads the run's own links and names; a reviewer should still read notes.

## HeritageGraph MCP server (curation)

CAIR-Nepal runs a public, read-only MCP server over the live knowledge graph at `https://heritagegraph.cair-nepal.org/mcp`. This repository's [`.mcp.json`](.mcp.json) registers it for Claude Code. Agents use it to search entities, inspect them and browse the ontology while curating. `hg run` does not depend on it. See [curation-mcp.md](skills/heritagegraph-contribute/references/curation-mcp.md).

---

## Run workspace

Every execution is isolated under `runs/<run_id>/` (for example `runs/2026-10-25_idjmss-patan/`). Artifacts are numbered by stage, and `manifest.json` records provenance:

```
runs/<run_id>/
├── manifest.json            # provenance envelope (see below)
├── archive/                 # earlier manifests and artifacts kept by `hg run --force`
├── 00_preprocessed.json     # normalised text chunks and living-heritage candidate tags
├── 01_extracted.json        # schema-validated LinkML Container
├── 02_resolved.json         # entities reconciled with external or locally minted URIs
├── 02_review_queue.json     # candidate matches waiting for a human curator
├── 03_graph.ttl             # the RDF graph
├── 04_shacl_report.json     # conformance report and violation details
├── 05_diff_report.json      # duplicate check against the KG mirror
└── 06_contribution_bundle/  # N-Quads, provenance, evidence, rights, checksums
```

Because artifacts are never written to the repository root, several documents can be processed side by side without overwriting each other. See [ADR-0003](docs/adr/0003-structured-pipeline-runs-and-manifest.md).

**What the manifest records.** The source file's SHA-256, the git commit (and whether the working tree was dirty), the schema version, and hashes of the mapping, SHACL shapes and gazetteers used. When a mirror was used it records the snapshot's SHA-256 and whether it was verified. Each stage keeps an append-only `attempts[]` list with start and end times, status, any error, and the `{path, sha256}` of every input and output.

**Safe reruns.**
- Every artifact and bundle file is written atomically, so an interrupted run never leaves a half-written file.
- A stage that crashes is recorded as `failed` with its error, never left `in_progress`.
- If you edit `01_extracted.json` and rerun, Stage 02 and everything after it are regenerated from your edit. Stale output is never silently reused.
- Re-initialising a run directory that already has a manifest is refused unless you pass `--force`. Manifest updates are locked, so concurrent runs do not corrupt each other.

---

## Running stages by hand

```bash
# 00. Ingest a source into a new run directory (writes runs/<date>_<slug>/00_preprocessed.json)
python skills/01_heritage-extract/scripts/ingest_raw.py survey_report.pdf
python skills/01_heritage-extract/scripts/ingest_raw.py monuments.csv
python skills/01_heritage-extract/scripts/ingest_raw.py monuments.xlsx
python skills/01_heritage-extract/scripts/ingest_raw.py catalog.json
python skills/01_heritage-extract/scripts/ingest_raw.py transcription.txt   # paragraph-span evidence
python skills/01_heritage-extract/scripts/ingest_raw.py edition.xml         # TEI-XML: body text only, header and notes skipped

# 01. An AI agent writes 01_extracted.json (see the 01 skill), then validate it
python skills/01_heritage-extract/scripts/validate_extraction.py --run-dir runs/<run_id>

# 02. Resolve entities (batch, with review queue; or add --interactive for terminal review)
python skills/02_heritage-entity-resolution/scripts/resolve_entities.py --run-dir runs/<run_id>

# 03. Map to RDF
python skills/03_heritage-rdf-mapper/scripts/map_to_rdf.py --run-dir runs/<run_id>

# 04. SHACL validation
python skills/04_heritage-shacl-validate/scripts/validate.py --run-dir runs/<run_id>

# 02-04 in one go
python skills/00_heritage-to-rdf/scripts/run_pipeline.py --run-dir runs/<run_id> [--interactive]

# 05-06. Duplicate check and packaging
hg diff   --run-dir runs/<run_id> --mirror <snapshot.nt>
hg bundle runs/<run_id>
```

If Stage 04 reports violations, fix `01_extracted.json` (or the mapping inputs) and run again. If Stage 05 reports duplicates, resolve them in Stage 02 so the entity reuses the existing URI.

---

## Living heritage recognition

The ingestion step tags candidate mentions aligned with the enums in `schemas/HeritageGraph.yaml`, so the extractor starts from structured hints:

- **Guthi types:** `SiGuthi`, `RajGuthi`, `JatraGuthi`, `PujaGuthi`, `TempleGuthi`, `NashaGuthi`, `SanaGuthi`, `SanGuthi`
- **Architectural styles:** `Pagoda`, `Shikhara`, `Chaitya`, `Stupa`, `Dome`
- **Calendar eras:** Nepal Sambat (`NS`), Bikram Sambat (`VS`), Shaka Sambat (`ŚS`), Common Era (`CE`/`BCE`)
- **Religious traditions:** Buddhist, Shaiva, Vaishnava, Shakta, Newar syncretic

---

## Schemas and ontology versions

| Artifact | Location |
|---|---|
| LinkML source schema (v2.0.0) | [`schemas/HeritageGraph.yaml`](schemas/HeritageGraph.yaml) |
| LinkML `Container` root (imports the schema) | [`schemas/HeritageGraph-container.yaml`](schemas/HeritageGraph-container.yaml) |
| JSON Schema used by Stage 1 | [`schemas/HeritageGraph.schema.json`](schemas/HeritageGraph.schema.json) |
| Ontology (Turtle) | [`schemas/HeritageGraph.ttl`](schemas/HeritageGraph.ttl) |
| SHACL quality shapes | [`schemas/HeritageGraph.shacl.ttl`](schemas/HeritageGraph.shacl.ttl) |
| Upstream URLs and versions | [`schemas/SOURCES.md`](schemas/SOURCES.md) |
| Ontology documentation | <https://cairnepal.github.io/heritagegraphontology/> |

To fetch a different release, branch or commit of the ontology artifacts:

```bash
python scripts/update_ontology.py                  # latest from main
python scripts/update_ontology.py --ref v1.1.0     # a tag, branch or commit
```

**Namespace.** Since ontology 2.0.0 every HeritageGraph IRI is under `https://w3id.org/heritagegraph/` (it was `https://cair-nepal.org/heritagegraph/` up to 1.1.0). Local names are unchanged. A snapshot published under the old namespace is still usable: the KG mirror rewrites the old prefix to the new one while loading it ([ADR-0008](docs/adr/0008-w3id-namespace-and-ontology-2.0.0.md)).

The Stage 3 mapping is generated from the schema. After changing the schema, regenerate it and let CI check for drift:

```bash
python skills/03_heritage-rdf-mapper/scripts/generate_mapping.py          # write
python skills/03_heritage-rdf-mapper/scripts/generate_mapping.py --check  # exit 1 if stale
```

---

## Repository layout

```
skills/            one folder per pipeline stage (SKILL.md, scripts/, assets/)
  heritagegraph-contribute/   the contributor entry-point skill
  common/                     shared run-workspace helpers
src/hg/            the `hg` CLI: sync, doctor, cache, mirror (Oxigraph), run, diff, bundle
schemas/           LinkML schema, ontology and SHACL shapes, plus SOURCES.md
scripts/           maintenance scripts (ontology updates)
tests/             unit, end-to-end and golden-file tests
docs/adr/          architecture decision records
docs/              specs and agent guidelines
GLOSSARY.md        project vocabulary
AGENTS.md          instructions for coding agents
pyproject.toml     package metadata and pinned dependencies
runs/              pipeline run workspaces
```

---

## Development

```bash
pytest -q
```

CI runs on Linux and Windows for every pull request: `hg doctor`, the mapping drift check (`generate_mapping.py --check`), the test suite and the golden-fixture isomorphism checks. Work is tracked in [GitHub Issues](https://github.com/CAIRNepal/hg-skill/issues). Specs are written as issues and split into tickets, and `docs/agents/` describes the labels and conventions used.

---

## Further reading

- [`GLOSSARY.md`](GLOSSARY.md): the project's domain terms (Container, Run Manifest, Review Queue, Quality Gate and others)
- [`docs/adr/`](docs/adr/): why the pipeline is shaped the way it is
  - [ADR-0001](docs/adr/0001-heritagegraph-ontology-alignment.md) ontology alignment
  - [ADR-0002](docs/adr/0002-linkml-container-extraction.md) LinkML container extraction
  - [ADR-0003](docs/adr/0003-structured-pipeline-runs-and-manifest.md) run workspaces and the manifest
  - [ADR-0004](docs/adr/0004-native-heritagegraph-output.md) native HeritageGraph output
  - [ADR-0005](docs/adr/0005-yarrrml-rml-interoperability-and-pipeline-boundary.md) YARRRML/RML interoperability
  - [ADR-0006](docs/adr/0006-interactive-entity-resolution-and-review-queue.md) interactive resolution and the review queue
  - [ADR-0007](docs/adr/0007-stage2-owns-entity-identity.md) Stage 2 owns entity identity (reuse before mint)
- [`docs/spec-local-kg-mirror-pyoxigraph-contributions.md`](docs/spec-local-kg-mirror-pyoxigraph-contributions.md): the KG mirror and contribution design
- [HeritageGraph ontology documentation](https://cairnepal.github.io/heritagegraphontology/)
