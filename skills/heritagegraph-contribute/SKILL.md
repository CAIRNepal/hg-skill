---
name: heritagegraph-contribute
description: "Transform and contribute Nepalese cultural heritage records (PDF, CSV, JSON) into validated HeritageGraph RDF Turtle. Automatically checks environment readiness, mirrors existing graph data via embedded Oxigraph, diffs entities to prevent duplicate minting, and packages PR-ready contribution bundles."
---

# HeritageGraph Contributor Skill (`hg`)

End-to-end transformation of archival documents, field surveys, and catalogs into validated, ontology-aligned RDF graphs for CAIR-Nepal's **HeritageGraph**.

## When to Use

Activate this skill when:
- The user provides cultural heritage files (monument surveys, temple catalogs, Guthi lists, festival calendars, inscriptions).
- The user wants to convert PDFs, CSVs, or JSON records into Linked Data / RDF Turtle.
- The user wants to check environment health (`hg doctor`), sync the latest graph snapshot (`hg sync`), or prepare a contribution pull request (`hg bundle`).

## Quick Workflow

0. **Bootstrap (always first)**: this skill ships only its own folder; the `hg` CLI, schemas and stage skills live in the HeritageGraph repository. Run the bootstrap from this skill's folder (use `python3` if `python` is not on PATH):
   ```bash
   python scripts/bootstrap.py
   ```
   It clones `CAIRNepal/hg-skill` at the ref named in this skill's `VERSION` file (`main` by default, a release tag in tagged releases) into `~/.heritagegraph/hg-skill`, creates a virtual environment beside it (`~/.heritagegraph/hg-skill-venv`, outside the clone; this avoids "externally managed environment" pip errors), and runs `pip install -e .` there. Re-running is safe: an existing clone is reused and moved to the `VERSION` ref, and local changes are never discarded (if the clone has local changes or has diverged, it stops and says what to do). It fails with a clear message if git, Python (3.10+) or pip is missing.

   Output contract: the **last line of stdout is the bare clone path**. The line above it gives the exact `hg` invocation, the venv's own Python, for example `~/.heritagegraph/hg-skill-venv/bin/python -m hg.cli <command>` (`Scripts\python.exe` on Windows). Use that full invocation wherever this skill says `hg`; do not rely on `hg` being on PATH.
   Overrides: `--repo` / `HG_SKILL_REPO`, `--dest` / `HG_SKILL_DIR`, `--ref` / `HG_SKILL_REF`, `--no-venv` (install into the running interpreter instead; use only when it is already a virtual environment or pip allows it).

   From here on, run every `hg` command from the clone (the printed path), using the printed invocation, and read the stage skills there: `skills/00_heritage-to-rdf/SKILL.md` through `skills/04_heritage-shacl-validate/SKILL.md`. They are not installed alongside this skill.

1. **Check Readiness & Sync (Pre-flight)**, from the clone:
   ```bash
   hg doctor
   hg sync
   ```
   Ensures schemas, SHACL shapes, and the published knowledge graph snapshot are cached locally.

2. **Run Transformation Pipeline (Stages 01–06)**, from the clone:
   ```bash
   hg run <input_document> --interactive
   ```
   Orchestrates:
   - **01 Extract**: Ingests document, extracts entities with evidence spans (page/line/cell), scans Living Heritage (Guthi, styles, Nepal Sambat eras).
   - **02 Resolve**: Queries local `pyoxigraph` mirror *first* (exact URI check, label/type SPARQL search), then external LOD (Getty/Wikidata/LUX). Reuses existing URIs before minting.
   - **03 Map**: Generates native HeritageGraph RDF (`03_graph.ttl`).
   - **04 Validate**: Enforces non-vacuous SHACL conformance against `HeritageGraph.shacl.ttl`.
   - **05 Diff**: Compares against mirror snapshot, flagging duplicate candidates.
   - **06 Bundle**: Packages named graph N-Quads, PROV-O provenance, evidence spans, and rights metadata into `06_contribution_bundle/`.

3. **Inspect Output & Submit**:
   - Review `05_diff_report.json` for new vs. existing entities.
   - Verify `06_contribution_bundle/` contains complete provenance.
   - Submit to the platform's review queue. With the platform CLI, follow [platform-cli.md](references/platform-cli.md): bundle first, dry run, then the contributor uploads. Otherwise they upload `06_contribution_bundle/` on the website.

## Ask, do not guess (the contributor decides)

Once `01_extracted.json` exists, drive the run with these commands (add `--json`):

1. `hg run <run_dir>`, then `hg status <run_dir>`. It names the next step.
2. `hg next <run_dir>` returns one question with its evidence and options. Show the evidence first, then ask the contributor with your host's question tool. Never preselect an answer and never answer for them.
3. `hg decide <run_dir> <issue_id> <option> --note "<why>"`. `hg undo <run_dir>` reverts it.
4. When no blocking question is left, `hg run <run_dir>` again to apply the answers.
5. `hg complete <run_dir>` shows the checklist. The contributor signs with `--sign "<name>"` themselves, or in `hg ui <run_dir>`.
6. `hg impact <run_dir>`, then `hg bundle <run_dir> --public-only`, and the contributor uploads for review ([platform-cli.md](references/platform-cli.md)).

**You may fix alone:** formatting, broken references, a missing required field whose value is quoted in the source. **You must ask about:** identity, a date with no era, conflicting facts, deletions, sensitivity, location and consent. Never change data only to make SHACL pass. Correct data with `hg edit` (logged and reversible), not by rewriting `01_extracted.json`.

| Need | Command |
|---|---|
| Allowed fields of a class | `hg schema <collection>` |
| Is it already in the graph? | `hg find "<name>" --kind structure` |
| Convert a date | `hg date "NS 822"` |
| Why is this fact here? | `hg explain <run_dir> <entity> [field]` |
| What is missing, what connects | `hg gaps --for <run_dir>`, `hg links <run_dir>` |
| Many runs | `hg runs`, `hg diff --between <a> <b>`, `hg merge <runs> --out all.ttl`, `hg recheck` |
| Scan or field packet | `hg ingest <image or folder>` |

If the platform CLI is installed, `heritagegraph find "<name>"` also checks the live published records. It is a different program from `hg` in this skill.

A gap is an invitation: fill it only from a source. Before reading material the contributor marks as restricted, tell them a hosted AI agent sends the text to its provider, and get their agreement.

**Questions about the graph** (Nepali, Newar or English): resolve names with `hg_search`, check terms with `hg_ontology`, prefer a predefined query (`hg_qa_list`), otherwise write SPARQL for `hg_sparql`. Say how you understood the question, link the records, say which are unreviewed and show the query. An empty result means "not recorded", not "does not exist".

## Curating with the HeritageGraph MCP Server (optional)

If the `heritagegraph` MCP server is connected (tools named `hg_search`, `hg_describe`, `hg_ontology`, `hg_ask`, ...), use it to look up existing entities and ontology terms while extracting, resolving and reviewing duplicates. It is read-only over the live published graph and is not required by `hg run`. Never send `guthi-internal` or `restricted-sacred` source text to it, and call `hg_save_query` only when the user asks. Setup and rules: [curation-mcp.md](references/curation-mcp.md).

## Reference Guides

- **Platform CLI**: [platform-cli.md](references/platform-cli.md) — Searching published records and submitting a run for review.
- **Curation MCP**: [curation-mcp.md](references/curation-mcp.md) — Connecting to `https://heritagegraph.cair-nepal.org/mcp`, tools by stage, and data-handling rules.
- **Setup & S3 Sync**: [setup-and-sync.md](references/setup-and-sync.md) — Anonymous S3 sync layout and offline modes.
- **URI Minting Policy**: [uri-policy.md](references/uri-policy.md) — Transliteration, slug rules, and reuse-before-mint mandates.
- **Contribution Format**: [contribution-format.md](references/contribution-format.md) — Bundle structure, PROV-O traces, and cultural sensitivity tiers.
- **Troubleshooting**: [troubleshooting.md](references/troubleshooting.md) — Diagnostic remediation and SHACL shape failures.
