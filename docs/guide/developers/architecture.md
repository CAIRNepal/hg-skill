# Architecture

## Design principle

The language model is used where judgement about text is needed, and its output is treated as a draft. Everything after
extraction is deterministic code that can be re-run and tested. Human answers are data, stored separately and replayed.

## Pipeline

```mermaid
flowchart TD
    S[Source] --> S0[00 ingest] --> S1[01 extract: AI agent]
    S1 --> S2[02 resolve] --> S3[03 map] --> S4[04 SHACL] --> S5[05 diff] --> S6[06 bundle]
    D[(decisions.jsonl)] -.replayed.-> S2
    M[(graph mirror)] -.-> S2
    M -.-> S5
```

| Stage | Input → output | Notes |
|---|---|---|
| 00 ingest | file → `00_preprocessed.json` | Chunks with page or row spans, sensitivity and licence |
| 01 extract | chunks → `01_extracted.json`, `01_evidence.json` | Written by the agent as a LinkML `Container` ([ADR-0002](https://github.com/CAIRNepal/hg-skill/blob/main/docs/adr/0002-linkml-container-extraction.md)) |
| 02 resolve | → `02_resolved.json`, `02_review_queue.json` | Owns entity identity ([ADR-0007](https://github.com/CAIRNepal/hg-skill/blob/main/docs/adr/0007-stage2-owns-entity-identity.md)) |
| 03 map | → `03_graph.ttl` | Deterministic RDF mapping |
| 04 validate | → `04_shacl_report.json` | pySHACL against `HeritageGraph.shacl.ttl` |
| 05 diff | → `05_diff_report.json` | Gate for suspected duplicates |
| 06 bundle | → `06_contribution_bundle/` | Applies safeguards, writes checksums |

`manifest.json` records stage attempts and hashes, so stale artifacts are detected
([ADR-0003](https://github.com/CAIRNepal/hg-skill/blob/main/docs/adr/0003-structured-pipeline-runs-and-manifest.md)).

## Issues and decisions

| Module | Responsibility |
|---|---|
| `checks.py` | Every doubt becomes an issue with options and evidence; writes `issues.json` |
| `decisions.py` | Append-only `decisions.jsonl` and `events.jsonl`; undo appends a revert |
| `apply.py` | Applies edits and identity answers to extracted data |
| `review.py` | Status, answering, completeness, sign-off, review summary |
| `safety.py` | What to leave out of a bundle |

- An issue id is `<kind>-<8 hex characters>`, a hash of the kind, entity and values. The same problem keeps its id across
  runs, so earlier answers still apply. If the values change, it becomes a new question.
- Issue kinds: `possible_duplicate`, `confirm_link`, `run_duplicate`, `conflict`, `date_era`, `quote`, `location`,
  `consent`, `rights`, `shacl`.
- `01_extracted.json` is never rewritten by a decision.
- A decision stores the curator from the `HG_CURATOR` environment variable, or `unknown`.

## Other modules

| Module | Responsibility |
|---|---|
| `mirror.py`, `remote_mirror.py`, `sync.py`, `cache.py` | Local graph copy (pyoxigraph), from S3 snapshots or the public endpoint |
| `matching.py` | Devanagari transliteration and name keys |
| `explore.py` | Gaps, connections, run comparison and merge |
| `ui.py`, `ui.html` | Review page on `127.0.0.1` |
| `mcp_server.py` | Local stdio MCP server |
| `ingest.py` | Images (Tesseract) and field packets |
| `schema_help.py` | Field help from the JSON Schema |
| `commands.py`, `cli.py` | Argument parsing |

## Namespaces

Ontology and new entities use `https://w3id.org/heritagegraph/`
([ADR-0008](https://github.com/CAIRNepal/hg-skill/blob/main/docs/adr/0008-w3id-namespace-and-ontology-2.0.0.md)).
Existing entities in the live graph use `https://api.heritagegraph.cair-nepal.org/<kind>/<n>`. Code that recognises
project IRIs must accept both.

## Platform CLI

[`heritagegraph-cli`](https://github.com/CAIRNepal/heritagegraph/tree/main/cli) lives in the platform repository. It
runs `python -m hg.cli` for pipeline commands, using its own environment if it has `hg`, else `HG_SKILL_VENV` or
`~/.heritagegraph/hg-skill-venv`. Changing a command name, exit code or `--json` output here can break it.

Both packages declare a console script named `hg`. Installed into one environment, the later one wins, so skills call
the pipeline as `python -m hg.cli`.

`submit` reads `06_contribution_bundle/contribution-graph.nq`, or `03_graph.ttl` when there is no bundle, and keeps only
the classes the platform catalog shows.

## HeritageGraph MCP server

The public server at `https://heritagegraph.cair-nepal.org/mcp` is read-only and lives in the platform repository. It
serves ontology 1.1.0 while this repository uses 2.0.0. `hg_sparql` returns pages of 500 rows with `next_offset`;
`remote_mirror.py` pages through them and verifies the count.

## Known limits

- Location protection covers movable-object collections, using names and links within the run.
- `hg complete --sign` is not technically restricted to a human.
- A unique exact name links automatically and raises `confirm_link`.
- Rule failures outside the two common cases are shown in SHACL wording, and offer no fix option.
- Bundle metadata contains local file paths.
- OCR depends on Tesseract and has not been trialled on real scans. There is no translation, speech-to-text, mobile page
  or direct submission.

The full roadmap is in the
[contributor copilot plan](https://github.com/CAIRNepal/hg-skill/blob/main/docs/proposals/contributor-copilot-plan.md).
