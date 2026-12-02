# Experiment runner (`hg eval run`)

```
hg eval run --benchmark BENCH --out OUT [--split dev|validation|test] [--lock-test]
            --conditions Full,B0,B1,A-noKG,A-noFeedback --reps 3
            [--extractor SPEC] [--llm SPEC] [--snapshot snapshot.nt] [--seed 0] [--s-minus-share 0.3] [--resamples 10000]
```

## Splits and the test lock

`BENCH/splits.json` lists document ids per split; splits must be disjoint and every id a document directory:

```json
{"dev": ["doc-001", "doc-002"], "validation": ["doc-004"], "test": ["doc-003"]}
```

`dev` is the default. `--split test` is refused unless `--lock-test` is also given. Run the test split once per
condition per repetition, after prompts and thresholds are frozen on dev. `run.json` records `test_locked`.

## Conditions

- `B0`, `B1`: need `--llm SPEC`, an `eval.baseline_b0.LLMClient` (`module:attr` or `file.py:attr`; an object or a
  zero-argument factory). An optional cumulative `total_tokens` attribute gives tokens per document. B1 uses
  `--snapshot` for candidates.
- `Full`, `A-noKG`, `A-noFeedback`: need `--extractor SPEC`. Stage 1 is an agent, so the runner only calls a
  per-document `Extractor` (`eval.runner.ExtractionJob -> {"tokens": n} | None`) that must write
  `job.out_path` (`01_extracted.json`) in an initialised run directory whose manifest already records the
  condition (`eval.conditions`). The runner then runs Stages 2-6 with `hg run --run-dir`.
  SPEC is `module:attr`, `file.py:attr`, `cmd:<shell template>` (placeholders `{doc_id} {doc_dir} {source}
  {run_dir} {out} {condition}`), or `predicted` (copies `<doc_dir>/predicted.json`; fixtures and smoke tests).

To attach a real agent, write a wrapper that starts it on `job.source` with the Stage 1 skill, passes
`job.run_dir` so its `validate_extraction.py --run-dir` calls honour `A-noFeedback` (the manifest's
`stage1_feedback` flag), never shows it `gold.json`, and moves the final Container to `job.out_path`.
`job.condition` and `job.repetition` identify the arm and repetition.

## Reruns into an existing `--out`

Each condition x repetition starts by deleting `systems/<cond>/rep<k>/`, so a rerun never trips over existing run
directories and a document that fails this time is never scored from a previous run's output. Other
conditions' `systems/` and `results/` files are left alone; the rerun overwrites its own `results/<cond>.rep<k>.json`.

## Outputs

- `results/<cond>.rep<k>.json`: a superset of `hg eval score` output (usable with `hg eval compare`), plus `run`
  (condition, errors), `by_collection` entity counts and per document `derived` values (hallucinated-triple rate,
  SHACL conformance, success, false-merge rate under S and S-minus, seconds, tokens).
- `systems/<cond>/rep<k>/`: raw system outputs. `run.json`: configuration. `tables.md`, `tables.json`: T2 (main
  comparison), T3 (extraction by collection), T4 (identity under S and S-minus), T5 (ablation deltas vs Full).

Per-document `derived` fields:

- `success` is 1 when the document produced a SHACL-conformant, non-vacuous graph, the system output exists and the
  run recorded no error. `failed` is 1 when there is an error or no output.
- The Stage 5 diff gate is not a failure. If `hg run` stops there (Stages 2-4 finished, suspected duplicates found), the
  document is scored normally, has no error, and gets `diff_gate_failed = 1` and `suspected_duplicates = n`
  (`diff_gate_failed = 0` otherwise, for pipeline conditions). Any other non-zero exit is an error.
- `hallucinated_rate` and `wrong_rate` are `null` when the system emitted no triples; the tables skip them.

Statistics (`eval.tables`): per-document scores are averaged over repetitions, CIs are 95% bootstrap over
documents (`eval.stats.compare`), and Holm correction (`eval.stats.compare_metrics`) covers the primary
comparisons: Full vs B1 triple F1, and Full vs B1 false-merge rate under S-minus.
