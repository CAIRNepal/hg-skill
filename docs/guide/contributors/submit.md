# Finishing and uploading

## The checklist

`hg complete <run folder>` (or the Completeness tab of the review page) shows:

| Check | Meaning |
|---|---|
| Data rules pass | **Required.** You cannot sign while this fails |
| All decisions applied | **Required.** Run the pipeline again after answering |
| Every passage used or set aside | Nothing in your source was silently skipped |
| Every item has a source | Each record points to where it came from |
| No blocking question open | Your doubts are settled |
| Duplicate check ran | A copy of the graph was available |
| Sample checked by hand | Up to 59 facts, or all if there are fewer |

Unmet items do not stop you, except the required ones. They are written into the summary the reviewer reads.

**Why 59?** If 59 randomly chosen facts are all correct, we can be fairly confident (95%) that fewer than 1 in 20 facts is
wrong. It is a floor, not a guarantee.

## Sign

```bash
hg complete <run folder> --sign "Your Name"
hg bundle <run folder>
```

If you change anything afterwards, the signature no longer counts. Sign again.

## What you upload

The folder `06_contribution_bundle`:

| File | What it is |
|---|---|
| `contribution-graph.nq` | The records themselves |
| `review_summary.json` | Your decisions, warnings you overrode, what was left out |
| `evidence.json` | Which page or passage supports each item |
| `rights.json` | Access level and licence |
| `provenance.ttl`, `manifest.json` | How and when it was made |
| `diff_report.json`, `shacl_report.json` | Duplicate and rule checks |
| `CITATION.cff` | How to cite your dataset (only when signed) |
| `bundle.json` | List of files with checksums |

!!! warning "Before uploading"
    Open `contribution-graph.nq` and `review_summary.json` in a text editor and skim them for names, places or notes that
    should not leave your computer. `manifest.json`, `bundle.json` and `provenance.ttl` also contain file paths from
    your computer, which may include your user name.

Upload it on the [HeritageGraph platform](https://heritagegraph.xyz), or with the platform's command line tool below.
If you are unsure where the upload is on the website, ask the CAIR-Nepal team.

## Uploading with the command line tool

!!! warning "Not fully available yet"
    Signing in and submitting need server features that were not released when this page was written. Until then the
    tool answers "not found".

[Install it](start.md#optional-the-platform-tool), then:

```bash
hg bundle <run folder> --public-only
heritagegraph submit <run folder> --dry-run
```

The dry run uploads nothing. **Read its report:**

- **Only some kinds of record are accepted:** structures, Buddhist monuments, festivals, deities, people, Guthis and
  ritual events. Places, objects, dates and other records are left out, and so can be the links to them. Keep your run
  folder so nothing is lost.
- **"Updates existing"** means the record already in the graph will be changed, including its spelling.

Then upload it yourself:

```bash
heritagegraph auth login
heritagegraph submit <run folder> --title "..." --institution "..." --licence cc-by \
  --review-summary <run folder>/06_contribution_bundle/review_summary.json
```

!!! danger "Bundle first, every time"
    Without a bundle the tool uploads the unfiltered draft, including locations you chose to withhold. If you change an
    answer, run the pipeline and bundle again before submitting.

## After review

A reviewer accepts it, returns it with comments, or rejects it. For comments, keep your run folder, tell the assistant
what the reviewer said, correct the records, sign again and upload again.

To see what your contribution adds: `hg impact <run folder>`. The figures are proposals until the reviewer accepts.

## Working on several documents

| Command | Does |
|---|---|
| `hg runs` | Lists your documents, their open questions and sign-off |
| `hg diff --between <run A> <run B>` | Shows what differs |
| `hg merge <run A> <run B> --out all.ttl` | Combines signed runs and reports contradictions between them |
| `hg gaps --for <run folder>` | Missing facts that your document might supply |
| `hg links <run folder>` | What connects to your other documents and the graph |
