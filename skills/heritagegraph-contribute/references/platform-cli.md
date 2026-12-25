# The platform CLI: reading the published graph and submitting a run

A second program, from [CAIRNepal/heritagegraph](https://github.com/CAIRNepal/heritagegraph/tree/main/cli), talks to the
HeritageGraph platform. It installs as `hg` and as `heritagegraph`. **In these skills always call it `heritagegraph`**;
`hg` means the pipeline (`<venv python> -m hg.cli`).

It is optional. The pipeline works without it.

## Install (ask the contributor first)

Needs [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.11 or newer.

```bash
uv tool install "heritagegraph-cli[runs] @ git+https://github.com/CAIRNepal/heritagegraph#subdirectory=cli"
heritagegraph doctor
```

It finds the pipeline in `~/.heritagegraph/hg-skill-venv` (where the bootstrap puts it), or in `HG_SKILL_VENV`.

## Which program answers

| Words | Through `heritagegraph` | Use for a run |
|---|---|---|
| `run`, `next`, `decide`, `undo`, `check`, `complete`, `bundle`, ... | passed to the pipeline | |
| `status <run>`, `gaps --for <run>` | passed to the pipeline | |
| `status`, `gaps` without a run | the platform | |
| `find`, `search`, `date`, `doctor` | the platform | pipeline `-m hg.cli`, or `heritagegraph local <command>` |
| `mcp serve`, `mcp install` | the platform's MCP tools | `heritagegraph local mcp` |

## Read published records (no sign-in)

```bash
heritagegraph search nyatapola
heritagegraph find "Nyatapola temple" --kind monument
heritagegraph record view hg-monument-12
```

A match is a suggestion, and no match does not mean the record is absent. Never put restricted text in a query.

## What needs sign-in

`auth login`, `submit`, `submission ...`, `changes`, `gaps` and `snapshot` depend on server endpoints that were not
released when this was written. A "not found" answer means that. In that case the contributor uploads the bundle on the
website instead.

## Submit a run

1. Finish the run: every blocking question answered, `hg run`, the contributor signs, then
   `hg bundle <run_dir> --public-only`.
2. **Never submit a run that has no bundle, or whose answers changed after bundling.** Without a bundle, `submit` reads
   the unfiltered `03_graph.ttl`, which contains withheld locations and excluded items.
3. Dry run, and show the contributor the whole report:
   ```bash
   heritagegraph submit <run_dir> --dry-run --out upload.ttl
   ```
4. Explain two things from the report:
   - **Left out:** only structures, Buddhist monuments, festivals, deities, people, Guthis and ritual events are
     accepted. Places, objects, dates and everything else stay behind, and so can links to them.
   - **Updates existing:** the record in the graph is updated with this run's values, including its spelling. Confirm
     that this is intended.
5. **The contributor runs the real upload in their own terminal:**
   ```bash
   heritagegraph auth login
   heritagegraph submit <run_dir> --title "..." --institution "..." --licence cc-by \
     --review-summary <run_dir>/06_contribution_bundle/review_summary.json
   ```
   The review summary is only attached when named. Evidence and rights files are attached from the bundle.

**Rules for agents:** do not add `--yes`, `--skip-checks` or `--include-restricted`, and do not call the MCP tool
`hg_submit` without `dry_run`. Licence and institution are the contributor's choice: ask.

## After submitting

```bash
heritagegraph submission view <id>
heritagegraph submission withdraw <id> --reason "..."
```

For requested changes, correct the run, bundle again and submit again from the same folder. The CLI links the new
submission to the returned one.
