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
  zero-argument factory). An optional cumulative `total_tokens` attribute gives tokens per document; an optional
  `seed` (attribute or `settings["seed"]`) is recorded in `run.json` as `llm.seed`. B1 uses `--snapshot` for
  candidates.
- `Full`, `A-noKG`, `A-noFeedback`: need `--extractor SPEC`. Stage 1 is an agent, so the runner only calls a
  per-document `Extractor` (`eval.runner.ExtractionJob -> {"tokens": n} | None`) that must write
  `job.out_path` (`01_extracted.json`) in an initialised run directory whose manifest already records the
  condition (`eval.conditions`). The runner then runs Stages 2-6 with `hg run --run-dir`.
  SPEC is `module:attr`, `file.py:attr`, `cmd:<shell template>` (placeholders `{doc_id} {doc_dir} {source}
  {run_dir} {out} {condition}`), or `predicted` (copies `<doc_dir>/predicted.json`; fixtures and smoke tests).

To attach a real agent, write a wrapper that starts it on `job.source` with the Stage 1 skill, passes
`job.run_dir` so its `validate_extraction.py --run-dir` calls honour `A-noFeedback` (the manifest's
`stage1_feedback` flag), never shows it `gold.json`, and moves the final Container to `job.out_path`.
`job.condition` and `job.repetition` identify the arm and repetition. If the wrapper records Stage 1 provenance
(`skills/01_heritage-extract/scripts/record_extraction_provenance.py --run-dir {run_dir} --model-id ... --temperature ...`,
which writes `01_extraction_provenance.json`), the runner copies it into `run.json` under
`extraction_provenance.<cond>.rep<k>.<doc_id>` and into the result's `run.extraction_provenance`.

## Reruns into an existing `--out`

Each condition x repetition starts by deleting `systems/<cond>/rep<k>/`, so a rerun never trips over existing run
directories and a document that fails this time is never scored from a previous run's output. Other
conditions' `systems/` and `results/` files are left alone; the rerun overwrites its own `results/<cond>.rep<k>.json`.

## Outputs

- `results/<cond>.rep<k>.json`: a superset of `hg eval score` output (usable with `hg eval compare`), plus `run`
  (condition, errors), `by_collection` entity counts and per document `derived` values (hallucinated-triple rate,
  SHACL conformance, success, false-merge rate under S and S-minus, seconds, tokens).
- `systems/<cond>/rep<k>/`: raw system outputs. `run.json`: configuration, LLM model/settings/seed, Stage 1
  provenance per document. `tables.md`, `tables.json`: T2 (main
  comparison), T3 (extraction by collection), T4 (identity under S and S-minus), T5 (ablation deltas vs Full).

Per-document `derived` fields:

- `success` is 1 when the document produced a SHACL-conformant, non-vacuous graph, the system output exists and the
  run recorded no error. `failed` is 1 when there is an error or no output.
- The Stage 5 diff gate is not a failure. If `hg run` stops there (Stages 2-4 finished, suspected duplicates found), the
  document is scored normally, has no error, and gets `diff_gate_failed = 1` and `suspected_duplicates = n`
  (`diff_gate_failed = 0` otherwise, for pipeline conditions). Any other non-zero exit is an error.
- `hallucinated_rate` and `wrong_rate` are `null` when the system emitted no triples, and `empty_output` is 1.
  T2 counts these documents (with failed ones) in "Failed or empty docs", so a system that emits nothing cannot
  look clean.

## Aggregation

- Triple P/R/F1 is end-to-end: TP = gold content triples reproduced, FN = all other gold content triples (missed
  entities included), FP = all other system content triples (invented entities and time-spans included). Triples
  about optional gold entities count neither way. The older number over aligned subjects only is kept as
  `triples.<mode>.conditional_on_alignment`. Literals match on lexical form and datatype; xsd:string, lang-tagged
  and plain literals are equivalent (language tags ignored; `validity.literal_language_tags` counts them). Blank
  nodes are skolemized to stable `urn:eval:skolem:` IRIs.
- Headline numbers are **micro** (counts pooled over documents): `hg eval score` reports `micro` and `macro`
  (mean of per-document values) for entities, triples and relations; T2 shows micro triple P/R/F1 and the micro
  hallucinated-triple rate (unsupported over emitted triples) with a bootstrap CI over documents that re-pools
  counts, and "Triple F1 (macro)" as the secondary number.
- Empty case rule (`eval.score.prf`): with nothing in the gold and nothing predicted (tp = fp = fn = 0),
  P = R = F1 = 1.0. Otherwise an empty denominator gives 0.0. Attribute macro accuracy averages only documents
  that have gold attributes to score.
- Paired tests use per-document scores. `eval.stats.compare` raises on unpaired documents; the tables restrict
  each comparison to the documents both systems scored and list the rest as `unpaired`.

Statistics (`eval.tables`): per-document scores are averaged over repetitions, CIs are 95% bootstrap over
documents (`eval.stats.compare`), and Holm correction (`eval.stats.compare_metrics`) covers the primary
comparisons: Full vs B1 triple F1 (per-document, end-to-end), and Full vs B1 false-merge rate under S-minus.

## Alignment threshold

`eval.align.THRESHOLD` (0.5, inclusive) is the minimum pair weight. Label similarity is a token Jaccard over
folded labels (NFC; Latin diacritics stripped, Indic vowel signs kept so Devanagari words stay whole) in which
generic heritage words (`GENERIC_TOKENS`: temple, mandir, guthi, jatra, ...) weigh 0.25. Tune it with
`python -m eval.tune_threshold --gold BENCH --system SYSTEM_ROOT --split dev`, which prints alignment (relaxed
entity) P/R/F1 per tau; then freeze the constant.
