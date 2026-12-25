# Command reference

`<run>` is the run folder of one document. Most commands accept `--json`; `hg <command> --help` lists every option.

!!! note
    Contributors do not need to memorise these. The assistant runs them.

## Setup

| Command | Purpose |
|---|---|
| `hg doctor` | Check Python, dependencies, cache and connectivity (`--no-network` to skip the last) |
| `hg sync` | Download the ontology and a graph snapshot (`--offline`, `--ontology-only`, `--snapshots-only`) |

## Process a document

| Command | Purpose |
|---|---|
| `hg ingest <image or folder>` | Start a run from a scan, photo or field packet. PDF, text, CSV and Excel go through the extract skill's `ingest_raw.py` |
| `hg run <run>` | Run resolution, mapping, rule checks and duplicate check (`--force`, `-i`) |
| `hg diff <run>` | Duplicate check only; `--between <a> <b>` compares two runs |
| `hg bundle <run>` | Build the upload folder (`--public-only`, `--out`) |

## Review

| Command | Purpose |
|---|---|
| `hg status <run>` | Where the run stands and the next step |
| `hg next <run>` | The next question |
| `hg decide <run> <question id> <option>` | Answer it (`--note`, `--dry-run`) |
| `hg undo <run> [decision]` | Revert an answer |
| `hg edit <run> <entity> <field> <value>` | Change one fact, logged (`--delete`, `--remove-entity`, `--dry-run`) |
| `hg check <run>` | All checks |
| `hg conflicts <run>` | Where sources disagree |
| `hg explain <run> <entity>` | Source passage and decisions behind a fact |
| `hg ui <run>` | Review page in your browser, on your computer only (`--port`) |
| `hg complete <run> --sign "Name"` | Checklist and sign-off |

## Look things up

| Command | Purpose |
|---|---|
| `hg find "<name>"` | Search across spellings and scripts (`--kind`, `--limit`) |
| `hg date "NS 822"` | Convert between NS, BS, ŚS and CE |
| `hg schema <class or collection>` | Which fields are allowed |
| `hg gaps [--for <run>]` | What the graph is missing |
| `hg links <run>` | Connections to other runs and the graph |

## Several runs and reporting

| Command | Purpose |
|---|---|
| `hg runs [folder]` | All runs and their status |
| `hg merge <runs...> --out <file>` | Combine signed runs (`--dry-run`, `--allow-unsigned`) |
| `hg recheck` | Re-validate earlier runs |
| `hg impact <run>` | What a contribution adds |

## For tool builders

| Command | Purpose |
|---|---|
| `hg mcp` | Local MCP server over stdio: `run_status`, `next_issue`, `decide`, `undo`, `completeness` |
| `hg eval` | Evaluation harness |

## The platform CLI

A separate program, `heritagegraph` (also installed as `hg`), from the
[platform repository](https://github.com/CAIRNepal/heritagegraph/tree/main/cli). It passes `run`, `next`, `decide`,
`check`, `bundle` and the other pipeline commands through to this project. `find`, `search`, `date` and `doctor` go to
the platform instead; use `heritagegraph local <command>` to reach the pipeline versions. Run
`heritagegraph help --json` for its full list, and see [Finishing and uploading](contributors/submit.md).

Exit codes of the review commands: `0` success, `1` a check or gate did not pass, `2` wrong usage or missing input.
