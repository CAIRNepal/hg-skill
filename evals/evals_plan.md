# hg-skill: Evaluation, Dataset and Paper Plan

Dec 2, 2026 · @Nabin Oli

**Scope.** This plan comes from reading `CAIRNepal/hg-skill` at commit `89d3ac4` (30 Nov 2026) and from public sources about candidate datasets. I read the code but did not run the test suite. Facts checked online are marked *verified* in Section 5. Anything marked *uncertain* needs checking or a conversation with the data provider. No results here are invented. Every number in Sections 4 to 7 is either a fact about the repository or a stated planning estimate.

## 1. Understanding of the actual implementation

### 1.1 What each stage really does

| Stage | Code | What it does (from the code) | Notes that matter for evaluation |
| --- | --- | --- | --- |
| 00 Ingest | `skills/01_heritage-extract/scripts/ingest_raw.py`, `ingest_pdf.py`, `ingest_tabular.py`, `recognize_heritage.py` | Splits PDFs (pypdf text layer, conservative OCR-noise repair), CSV/TSV/XLSX and JSON into chunks with `evidence_span` (page and paragraph). It flags scanned pages (`is_scanned`) but does not run OCR on them. A regex scanner tags Guthi types and architectural styles, both loaded from the LinkML enums, plus NS/VS/ŚS/CE dates with ISO bounds, eras and religious traditions. | `ingest_raw.py` rejects any suffix other than `.pdf .csv .tsv .xlsx .json` (around line 102), even though the README says raw text is supported. TEI-XML or `.txt` sources need converting first. Scanned PDFs without a text layer cannot be ingested. |
| 01 Extract (the only LLM step) | `skills/01_heritage-extract/SKILL.md`, `assets/extraction.schema.json`, `validate_extraction.py` | Whatever coding agent runs the skill writes a LinkML `Container`. The JSON Schema is generated from `schemas/HeritageGraph.yaml` v1.0.1: the `Container` has 44 top-level slots and the schema has 82 definitions. Validation is JSON Schema Draft 2020-12 plus semantic checks: id uniqueness, `heritageGraph:` prefix and referential integrity. | **The model, agent, prompt and sampling settings are not recorded anywhere.** `run_workspace.py` has no fields for them. Stage 1 is the non-deterministic stage, and it is the one left out of the provenance record. |
| 02 Resolve | `skills/02_heritage-entity-resolution/scripts/resolve_entities.py`, `gazetteer_match.py`, `src/hg/mirror.py`, `lookup_{wikidata,getty,lux}.py` | Order of checks: (1) the entity's URI already exists in the KG mirror → `linked`, confidence 1.0; (1B) an exact label/type match in the mirror → `linked`; (1C) only near matches in the mirror → a local URI is minted and the entity goes to the review queue; (2) exactly one same-kind gazetteer hit on the diacritic-folded, case-folded label → `linked`, 0.95; (3) otherwise a local URI `<base>/<kind>/<slug>` is minted and the entity is queued with Wikidata, Getty and LUX candidates. Mirror candidate scoring drops generic words (*temple, mandir, stupa, chowk…*) and keeps matches with a similarity score of at least 0.6. | In batch mode, **Wikidata, Getty and LUX never produce a link automatically**. They only supply candidates for a human. Linking is therefore deterministic exact-label matching against the mirror and gazetteers. `confidence` is a constant, not a probability (a local mint is stamped 1.0), so it cannot be calibrated. The repo ships one 4-row example gazetteer (`example-nepal.csv`, `example.org` URIs). `monuments.csv` and `places.csv`, which `SKILL.md` names, are not in the repo. Interactive review appends to `curated-links.csv`, a feedback loop that will **leak test answers** if it is not controlled. |
| 03 Map | `skills/03_heritage-rdf-mapper/scripts/map_to_rdf.py`, `generate_mapping.py`, `assets/mappings/heritagegraph.yaml` (+ overrides) | Deterministic triplification. The mapping is generated from the LinkML schema, and `--check` detects drift. Ids stay URIs, external links become `skos:exactMatch`, and no language tags are written. Unmapped fields are reported, and `--strict` exits with 1 when any exist. A CIDOC-CRM mapping and a YARRRML export are also available. | The mapper is correct *by construction relative to the LinkML schema*. Nothing yet checks that the schema's class and property choices fit the documents' meaning. |
| 04 SHACL | `skills/04_heritage-shacl-validate/scripts/validate.py` | pySHACL against `HeritageGraph.shacl.ttl`, which has 75 `sh:NodeShape`s. A graph fails as vacuous when no shape matched any node or it has no HeritageGraph instances. Coverage is reported per shape. | The vacuity guard is good engineering. Conformance still says nothing about whether the triples are true. |
| 05 Diff | `skills/05_heritage-diff/scripts/diff_graph.py` | Each new `heritageGraph:` subject whose label has a mirror candidate scoring ≥ 0.85 becomes a `suspected_duplicate`, and the gate fails unless `--no-fail-on-duplicates` is passed. | Precision and recall of this gate have never been measured. It only sees the first label found per URI. |
| 06 Bundle | `skills/06_heritage-contribute/scripts/package_bundle.py` | Named-graph N-Quads, PROV-O, evidence, rights and checksums. | Packaging, not a quality claim. |
| Provenance | `skills/common/run_workspace.py` | `manifest.json` stores the source SHA-256, git commit and dirty flag, schema version, hashes of the mapping, shapes and gazetteers, and the snapshot SHA-256. Each stage keeps a list of `attempts[]` with input and output `{path, sha256}`. `changed_inputs()` forces regeneration downstream. Writes are atomic and file-locked. | Strong for Stages 0 and 2–6. Stage 1 cannot be reproduced from the manifest. |

### 1.2 What the existing tests establish

There are 36 test files and about 252 test functions. Examples: `tests/test_golden_fixture_isomorphism.py` checks isomorphism, determinism, URI idempotence against `tests/fixtures/mirror_snapshot.nt` (4 triples), SHACL without a vacuous pass, and the diff gate. `tests/test_stage3_container_mapping.py` checks byte-for-byte output against `tests/golden/stage3_structure.ttl`. Other files test the manifest, reruns, staleness, bundles, the scanner and the review queue.

The golden inputs are tiny and hand-written: `golden_container.json` has 2 entities and `golden_monuments.csv` has 2 rows. They are **software-correctness oracles, not evaluation data**. A search of the repository for *precision, recall, F1, benchmark* finds **no evaluation code**.

### 1.3 Evidence inventory

| Status | Items |
| --- | --- |
| **Exists and is tested (software correctness)** | Deterministic mapping, golden isomorphism, schema-driven mapping generation, vacuity guard, rerun and staleness logic, atomic writes, manifest hashing, diff gate behaviour on fixtures, review-queue mechanics. |
| **Exists but has never been measured (quality)** | Extraction accuracy, hallucination rate, class and property choice, linking accuracy, false merges and splits, recall of the duplicate gate, size and precision of the review queue, human effort, run-to-run variance of Stage 1. |
| **Claimed, not demonstrated** | "Accuracy takes precedence over completeness"; "a wrong link is worse than no link" being achieved in practice; compounding benefit of the curated gazetteer; reproducibility of a whole run (Stage 1 is not captured); the README's support for raw text input. |

Passing these tests and producing SHACL-valid RDF shows the pipeline behaves as specified. It does **not** show that the graphs say true things about the documents.

## 2. Recommended research question and hypotheses

### Central research question

**RQ1. When the same language model, documents and ontology are used, does restricting the LLM to schema-constrained extraction, followed by deterministic ontology-generated mapping, KG-grounded conservative resolution and validation gates, produce HeritageGraph contributions that are more semantically correct and contain fewer identity errors than having the LLM write the RDF directly, even when that LLM also gets SHACL feedback?**

This is the question to choose because it tests the one idea that makes hg-skill distinctive: *an LLM only where it is needed* (README, ADR-0002, ADR-0004). The other candidate questions are either parts of this one (validation, resolution) or engineering properties (provenance) that should be verified rather than framed as hypotheses.

### Supporting questions

- **RQ2 – Extraction.** How accurately does Stage 1 recover the entities, core attributes, relations and dates that experts annotate? Where does it fail, by source type, heritage class, and calendar or date expression?
- **RQ3 – Identity.** Does exact-match-first resolution against the KG mirror, combined with the diff gate, reduce false merges and duplicate minting compared with identity assigned by the LLM? What does it cost in false splits and in items sent to the review queue?
- **RQ4 – Validity vs correctness.** How far does SHACL conformance overstate semantic correctness, for hg-skill and for the baselines?
- **RQ5 – Human effort (smaller study).** Does reviewing hg-skill output take experts less time and fewer edits to reach a correct contribution than reviewing baseline output?

Provenance and reproducibility are reported as **verified system properties** (experiment E6), not as a research question. The one exception is the measured run-to-run variance of Stage 1, which is an empirical finding.

### Hypotheses (directional, to be tested on a locked test set)

- **H1 (RQ1):** Full hg-skill (no human) gets a higher triple-level F1 against expert gold than B1 (LLM-direct RDF with a SHACL repair loop), with the same model.
- **H2 (RQ1, RQ4):** At similar SHACL conformance rates, hg-skill has a lower rate of unsupported (hallucinated) triples and of wrong class or property choices than B1.
- **H3 (RQ3):** hg-skill makes fewer false merges than the LLM-direct baselines. It may make *more* false splits, and those should be caught partly by the diff gate and the review queue.
- **H4 (RQ5):** Experts need fewer edits and less time to correct hg-skill output than B1 output to the same quality.

### What the evaluation must show for these claims to be credible

1. Correctness is measured against an **independent expert gold standard** and never inferred from SHACL conformance.
2. **Same model, same documents, same ontology version (1.0.1), same tuning budget** for every condition, with prompts frozen on a development split before the test set is touched.
3. **Scoring does not depend on URIs:** system entities are aligned to gold entities by content, so a baseline is not penalised for minting different URI strings.
4. **Paired, per-document statistics** with confidence intervals, and repeated runs to capture LLM variance.
5. **No leakage:** the test documents' facts must not already be in the KG snapshot, the gazetteers or `curated-links.csv` used at test time, unless that is the condition being measured.
6. **Memorisation is ruled out as the explanation:** a second model, or a stratum of documents about obscure entities, shows that the result is not just the model remembering famous monuments.

## 3. Evaluation matrix

| RQ | Experiment | Data | Systems compared | Primary metric | Secondary metrics | Evidence that would support the claim |
| --- | --- | --- | --- | --- | --- | --- |
| RQ2 | **E1** Extraction quality | Benchmark test split (Section 5) | Full Stage 1 vs B0/B1 entity layer (from the RDF they produce) | Entity F1 (type + label, relaxed match) | Attribute accuracy, relation F1, date accuracy, hallucination rate | Per-type F1 with CIs; error taxonomy showing failure modes are understood |
| RQ1, RQ4 | **E2** Ontology alignment and RDF quality | Same test split + gold reference graphs | Full, B0, B1 | Triple-level F1 after entity alignment | Class accuracy, property accuracy, SHACL conformance rate, validity–correctness gap, information preservation | hg-skill gets higher triple F1 *and* a smaller validity–correctness gap than B1 |
| RQ3 | **E3** Entity resolution and duplicates | Test split + gold KG links/NIL + frozen snapshot (full and with gold entities removed) | Full, B1, A-noKG ablation | False-merge rate | Link accuracy, NIL F1, false-split rate, duplicate-gate precision/recall, review-queue rate and precision | Fewer false merges at an acceptable false-split rate; the gate catches a measured share of splits |
| RQ1 | **E4** End-to-end comparison and ablations | Test split | Full, B0, B1, A-noKG, A-noFeedback | Triple F1 (same as E2, reported once as the headline) | Successful processing rate, cost (tokens, wall time) | Paired per-document difference Full−B1 > 0 with a CI excluding 0; ablations show which component carries the gain |
| RQ5 | **E5** Human-in-the-loop effort | 20 test documents, 2–3 experts | Correct-from-hg-skill vs correct-from-B1 (counterbalanced) | Edits to reach gold-quality output | Minutes per document, final quality vs gold, quality gain from review | Fewer edits and less time with no loss of final quality |
| — (system property) | **E6** Reproducibility and provenance | Dev + test runs | Full only | Byte/isomorphism identity of Stages 2–6 across reruns and OS | Stage-1 run-to-run F1, traceability rate of sampled triples, fault-injection detection rate | Deterministic stages reproduce exactly; Stage-1 variance is quantified; every sampled triple can be traced to a source span |

**Baselines (defined in 4.4):** **B0** = LLM writes Turtle directly from the ontology and the document. **B1** = B0 plus up to *k* SHACL repair rounds (the strongest feasible baseline). **Full** = hg-skill batch mode. **Full+HITL** appears only in E5.

## 4. Detailed experimental protocols

The same rules apply to every experiment:

- **Unit of analysis:** the document. Metrics are pooled over entities and triples for headline numbers, and computed per document for paired tests.
- **Repetition:** each LLM-dependent condition runs *r* = 3 times per test document with the provider's default sampling settings, which are recorded. The mean is reported, plus the across-run spread. If only one run is affordable, say so and treat variance as a limitation.
- **Statistics:** 95% CIs come from a paired bootstrap over documents (10,000 resamples). System comparisons use a paired permutation test or Wilcoxon signed-rank test on per-document scores, with Holm correction across the pre-registered primary comparisons. Effect sizes are reported, not just *p*-values.
- **Entity alignment for scoring:** before scoring, each predicted entity is matched to at most one gold entity. The match uses type compatibility, folded-label similarity and evidence-span overlap, solved as a maximum-weight bipartite assignment. Every triple metric is computed over the aligned entities, so scoring does not depend on URI strings. The alignment threshold is set on the dev split and frozen.

### E1 — Extraction quality (RQ2)

- **Hypothesis:** Stage 1 reaches usable entity recall on core classes and keeps unsupported content low. This is mainly descriptive and diagnostic.
- **Procedure:** ingest each test document (Stage 0), run Stage 1 with the frozen skill and model, validate with `validate_extraction.py`, and score `01_extracted.json` against the gold Container. For B0 and B1, score the entities read back from their Turtle (subjects with `rdf:type` and label) using the same scorer.
- **Independent variable:** system. **Dependent variables:** the metrics below.
- **Metrics:**
  - *Entity P/R/F1:* a predicted entity is a true positive if it aligns to a gold entity of a compatible type. Report **strict** (exact Container collection and exact folded label) and **relaxed** (compatible type, label similarity ≥ τ, or span overlap). Give micro scores and macro scores over collections.
  - *Attribute accuracy:* over aligned entities, the share of gold core attributes (Section 5.4) whose predicted value is correct. Enums and controlled values need an exact match. Free text uses normalised string equality plus an *acceptable-alternatives* list from the gold.
  - *Date accuracy:* two scores. (a) The written form is preserved verbatim. (b) The ISO bounds are correct. Give an exact score and an interval-overlap score, plus a separate count of **invented bounds**: ISO dates given where the source has no verifiable date, which `SKILL.md` forbids.
  - *Relation P/R/F1:* over (head, slot, tail) triples whose head and tail both align. The slot must match exactly.
  - *Hallucination rate:* the share of predicted entities, attributes and relations that are unmatched **and** judged unsupported by the source in blind adjudication (see the pooling note below).
- **Partial matches:** strict and relaxed are reported side by side. A partial label (for example "Krishna Mandir" vs "Krishna Mandir, Patan") counts as relaxed-correct only when the spans overlap.
- **Ambiguity and missing information:** gold items marked *optional* count neither for nor against a system. A gold slot marked *not stated* turns any predicted value into a hallucination.
- **Gold incompleteness (pooling):** collect every unmatched prediction from *all* systems, shuffle them, remove system labels, and have an annotator judge each as *supported by the source* or *unsupported*. Supported items are added to the gold for every system at once, as in TREC-style pooling, so no system benefits from the extra annotation.
- **Expected outcomes and failure cases:** Expect high scores on named structures and places, and lower scores on events, Guthi relations and dates in local calendars. Expect failure on scanned PDFs, which cannot be ingested; report them as *processing failures*, not silently skipped.
- **What can be concluded:** how accurate Stage 1 is for this benchmark and model. **What cannot:** that the result generalises to other models, languages or heritage domains.
- **Status:** scorer *to implement*. Gold *manual*. Runs *automatic*.

### E2 — Ontology alignment and RDF quality (RQ1, RQ4)

- **Hypothesis:** H2.
- **Gold reference graph:** build it by running the **gold Container** through the deterministic mapper (`map_to_rdf.py`, frozen mapping hash). This makes the reference graph express the gold *facts* in HeritageGraph form. It is fair for scoring extraction plus mapping, but it is **circular for judging the mapper itself**. Add a separate **mapping-fidelity audit**: a second expert reviews a stratified sample of about 150 mapped gold triples (every collection that appears) against the ontology documentation and marks each as *appropriate*, *wrong class/property*, or *ontology gap*.
- **Metrics:**
  - *Triple P/R/F1* over aligned entities, after rewriting system URIs to their aligned gold entities. Literal objects are compared after normalisation. Report it with and without `rdf:type` triples.
  - *Class accuracy:* the share of aligned entities with the gold `rdf:type`. A superclass gets partial credit, reported separately.
  - *Property accuracy:* for aligned head–tail pairs, the share using the gold predicate.
  - *Structural validity:* SHACL conformance rate (the share of documents whose graph conforms and is not vacuous), violations per 100 triples, shapes matched, and `unmapped_fields` count from `map_to_rdf.py`.
  - *Validity–correctness gap:* among graphs that conform to SHACL, the share containing ≥ 1 wrong or unsupported triple, and the share of conformant triples that are wrong. This is the core RQ4 number.
  - *Information preservation:* gold-fact recall, plus the share of labels kept byte-exact, including Devanagari.
- **Expected outcomes and failure cases:** B1 may reach a similar or higher SHACL conformance rate because its repair loop optimises exactly that, while its triple F1 stays lower. That result would itself support RQ4. If hg-skill's triple F1 is limited by Stage 1, E1 will show it.
- **Can conclude:** whether deterministic mapping turns the same extracted knowledge into more correct RDF. **Cannot conclude:** that the HeritageGraph ontology itself is adequate, which is the job of the mapping audit and a separate claim.
- **Status:** mapper *exists*. Reference-graph generation *automatic*. Mapping audit *manual*. Scorer *to implement*.

### E3 — Entity resolution and duplicate detection (RQ3)

- **Hypothesis:** H3.
- **Gold:** each gold entity carries one link label: an **existing KG URI** from the frozen snapshot, an **external authority ID** (Wikidata QID or Getty ID, recorded but secondary because hg-skill never auto-links to them in batch mode), or **NIL** (new to the KG). Entities that are the same across documents get a shared cluster ID. Annotators search the snapshot (SPARQL) and Wikidata themselves, **without seeing system outputs**.
- **Controlled snapshot conditions:** run Stage 2 and Stage 5 against (a) the frozen snapshot S, and (b) S⁻, which is S with the triples of a random 30% of the gold in-KG entities removed. In S⁻ the correct answer for those entities becomes NIL, which tests whether the system **falsely merges** them with a similar-looking neighbour. This is the key test of "a wrong link is worse than no link".
- **Metrics:**
  - *Link accuracy* on gold in-KG entities.
  - *False-merge rate:* linked to the wrong existing entity, or two gold entities collapsed into one.
  - *False-split rate:* minted new when the entity exists, or one gold entity split into several.
  - *NIL precision and recall.*
  - *Cross-document clustering:* pairwise P/R/F1 or B³.
  - *Diff gate:* precision and recall of `suspected_duplicates` against gold false splits. Sweep the 0.85 threshold on the **validation** split only.
  - *Review queue:* share of entities queued, and *queue precision* (the share of queued items that really needed a human decision).
  - Do **not** plot calibration. `confidence` is a constant, not a probability.
- **Baselines:** B1 assigns identity itself and gets the same candidate list as a text block in its prompt (top-5 mirror candidates per mention, from the same `find_candidate_entities`), so the comparison is fair on information. A-noKG runs hg-skill with no mirror and an empty gazetteer.
- **Expected outcomes:** hg-skill should show few false merges and more false splits. The gate should catch some of the splits. B1 may link more but merge falsely more often.
- **Status:** resolution and gate *exist*. Snapshot S⁻ builder *to implement*. Link gold *manual*.

### E4 — End-to-end comparison and ablations (RQ1)

- **Conditions** (same model, same test documents, same frozen snapshot and gazetteers, same development-time prompt budget):
  - **Full** — Stages 0–6, batch mode, no human.
  - **B0** — the LLM gets the document plus a compact ontology card (classes, properties, domains and ranges, generated from `HeritageGraph.yaml`) and writes Turtle.
  - **B1** — B0 plus up to *k* = 3 rounds of feeding the pySHACL report back to the LLM for repair. Give it the same candidate list as in E3.
  - **A-noKG** — Full without the mirror or gazetteers. This isolates resolution.
  - **A-noFeedback** — Full where Stage 1 is a single shot: the agent does not see `validate_extraction.py` errors and gets no remediation loop. This isolates the validation feedback loop and makes the Full vs B1 contrast honest about who gets feedback.
  - *Optional:* **A-noHints** — Stage 1 without the `recognize_heritage.py` candidate tags. Run it only if the budget allows.
- **Primary metric:** triple F1 (E2). **Secondary:** hallucinated-triple rate, false merges, SHACL conformance, *successful processing rate* (share of documents reaching a non-vacuous conformant bundle without manual intervention), and cost (tokens and wall-clock time per document).
- **Isolating components:**

| Contrast | Isolates |
| --- | --- |
| Full vs B1 | LLM-only RDF generation vs the full architecture |
| Full vs A-noFeedback | Schema validation feedback during extraction |
| Full vs A-noKG | KG-grounded resolution (also measured in E3) |
| B0 vs B1 | What SHACL feedback alone buys an LLM-only workflow |
| E5: Full vs Full+HITL | Human review |

- **Ontology guidance itself** is not ablated with a no-ontology arm. A schema-free LLM output cannot be scored in HeritageGraph terms without a mapping that the ablation would remove. B0 already gives the LLM the ontology without the pipeline, which is the fair contrast.
- **Fairness:** run all conditions through the same agent harness with the model pinned. Give each condition the same number of prompt iterations on dev (for example 5 revisions), then freeze. Record tokens and runs. Run the test set once per condition per repetition.
- **Can conclude:** whether the architecture beats LLM-only generation *for this model and benchmark*, and which component carries the gain. **Cannot conclude:** a general superiority of pipelines over LLMs.
- **Status:** Full *exists*. B0, B1, ablation switches and harness *to implement*. Everything after annotation is *automatic*.

### E5 — Human-in-the-loop effort (RQ5)

- **Design:** 2–3 heritage experts (minimum 2) and 20 test documents. Each expert corrects 10 documents starting from hg-skill output (review queue plus editing `01_extracted.json`, then rerun) and 10 starting from B1 output (editing Turtle, or a Container view of it if you can build one). Document-to-condition assignment is counterbalanced with a Latin square so that no expert sees the same document twice. Condition order alternates.
- **Guidelines:** the aim is a contribution matching the annotation guidelines. Stop when satisfied, or after a 30-minute cap per document (recorded).
- **Measures:** time on task (logged), number of edit operations (triple insert/delete edit distance between the starting and final graphs), quality of the final graph vs gold (triple F1), quality gain from review (final minus starting F1), and review-queue items handled. Optionally add the NASA-TLX workload score.
- **Analysis:** a mixed-effects model with condition as a fixed effect and expert and document as random effects. With this few participants, report effect sizes and CIs, and present it as an **indicative usability study**.
- **Agreement:** for human annotation the agreement measures are in Section 5.4. Here, report the agreement between the two experts' final graphs on the 4–6 documents both corrected in the same condition, if the design allows that overlap.
- **Status:** fully *to run*. Needs logging of edits and time.

### E6 — Reproducibility and provenance (system property)

1. **Deterministic stages:** from a fixed `01_extracted.json`, rerun Stages 2–6 ten times on fresh clones on Linux and Windows, matching CI. Measure the share of runs with byte-identical `03_graph.ttl`, isomorphic graphs and identical bundle checksums.
2. **Stage 1 variance:** run extraction *r* = 5 times on 10 dev documents. Report pairwise F1 between runs (extraction agreement) and the spread of triple F1 against gold. This turns "the LLM step is non-deterministic" into a measured number.
3. **Traceability audit:** sample 100 output triples at random. For each, follow `manifest.json` and the Stage 0 `evidence_span` back to the source passage. Report the share traced and confirmed, and the median time per triple.
4. **Fault injection:** edit `01_extracted.json`, change a gazetteer row, replace the snapshot, and swap in a dirty working tree. Check that `changed_inputs()` and the manifest hashes detect each change and that stale outputs are regenerated. Report the detection rate per fault type.

- **Prerequisite:** **add Stage 1 provenance to the manifest** (model ID and version, agent and harness, hash of the skill and prompt, sampling settings, timestamps). Without it, item 2 cannot be tied back to runs and a reviewer will rightly say end-to-end runs are not reproducible.
- **Status:** mechanisms *exist*. Stage 1 manifest fields and the fault-injection script are *to implement*. Everything is *automatic* except the audit.

## 5. Datasets and the minimum viable evaluation

### 5.1 Candidate datasets (verified online, 2 Dec 2026)

The *Verdict* column uses three labels: **direct** (usable as it is), **adapt** (usable after preparation) and **unsuitable** (for this paper).

| # | Dataset and URL | Contents; size and format (verified) | Source text? | Gold? | hg-skill tasks it could support | Limitations and bias | Licence and access | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | **Documenta Nepalica** (Heidelberg Academy), nepalica.hadw-bw.de/nepal/ | A catalogue of pre-modern Nepalese legal and administrative documents and inscriptions (more than 65,000 entries in 2022), plus TEI-XML editions with translations or summaries (626 editions in Dec 2024). Also an automatically generated index of tagged person, place and organisation names (15,452 records) and a curated **Authority File** of disambiguated persons, places and institutions. | Yes: transcriptions (Devanagari and transliteration) plus English translations | **Partial:** name tags in the TEI, and authority-file identities. No heritage classes or relations. | E1 entity mentions (persons and places), E3 identity gold (authority file), and source documents for the new benchmark | 18th–20th c., legal and administrative documents, Kathmandu-centred. The index is explicitly not normalised or cross-checked. Topics follow the project team's research interests. `ingest_raw.py` does not accept XML. | Editions, translations and XML are **CC BY-SA 4.0**. Facsimile images need written permission from the National Archives of Nepal. | **Adapt** (best source of documents with partial gold) |
| 2 | **DANAM / Nepal Heritage Documentation Project**, danam.cats.uni-heidelberg.de; heiDATA DOI 10.11588/data/A9DCZA | Structured monument records: location, history, architecture, religious and social activities, photos, plans, inscription transcriptions, and historical and anthropological reports. Descriptions in English and Nepali. Built on Arches, with an earlier description as a hybrid system based on CIDOC-CRM. | Yes: free-text descriptions and reports | **Deterministic partial gold:** structured fields such as location, style, and dates where recorded | Source documents about monuments, festivals and rituals. E1/E2 attribute gold derived from the structured fields. E3 if DANAM IDs are in the KG. | Kathmandu Valley focus. Expert-written English descriptions are cleaner than real archival input. **High leakage risk:** ADR-0003 names "DANAM CSV dumps" as a pipeline input, so the HeritageGraph KG may already contain these monuments. | Described as openly accessible to the public. **The licence for record text is uncertain**, because I could not open the heiDATA record page. The site counters (2,046 and 10,380) are unlabelled where I read them. | **Adapt** (after a licence and overlap check) |
| 3 | **Text2KGBench**, github.com/cenguix/Text2KGBench; DOI 10.5281/zenodo.7916716 | Sentence-level KG extraction guided by an ontology. Wikidata-TekGen: 10 ontologies, 13,474 sentences. DBpedia-WebNLG: 19 ontologies, 4,860 sentences. A corrected version, Text2KGBench-LettrIA, documents annotation errors in the DBpedia part. | Sentences only | Yes (triples) | Only a mechanism check of ontology-guided extraction, after swapping the ontology | Not cultural heritage, not HeritageGraph, sentence-level. hg-skill's Stage 1 schema is fixed to HeritageGraph. Known errors in the gold. | CC BY 4.0 | **Unsuitable** for the first paper |
| 4 | **HIPE-2022**, github.com/hipe-eval/HIPE-2022-data; Zenodo 6089968 | NER and entity linking (to Wikidata) in historical newspapers and classical commentaries, multilingual, covering about 200 years | Yes | Yes (NER + EL) | Generic entity-linking capability only | European, not South Asian. hg-skill does exact-label resolution, not trained entity linking. | Open (per-dataset licences) | **Unsuitable** |
| 5 | **MHERCL** (musical heritage EL), huggingface.co/datasets/n28div/MHERCL | 875 sentences from 76 music periodicals (1823–1900), 1,805 unique entities of 58 types, Wikidata QIDs and NIL cases | Yes | Yes | Out-of-domain entity-linking stress test | European, English; not tied to HeritageGraph | Licence not verified | **Unsuitable** for paper 1 |
| 6 | **EverestNER**, github.com/nowalab/everest-ner | Nepali news NER: 15,798 sentences, 24,587 entities, 5 types, train/test split | Yes (Nepali) | Yes (NER) | Only Nepali-script NER robustness | News domain, not heritage | Licence not verified | **Unsuitable** |
| 7 | **NGMCP catalogue**, www-archiv.fdm.uni-hamburg.de/ngmcp/ | Descriptive catalogue of nearly 16,000 manuscripts (a title index of about 117,000). Colophons mention kings, monasteries and similar. | Catalogue text | No | Extra source documents (persons, places, works) | Metadata rather than narrative. Indological specialist content. | Licence not verified | **Optional** source |
| 8 | **Wikidata, Getty AAT/TGN/ULAN, LUX** | Authorities. Getty is ODC-By 1.0, with monthly N-Triples dumps and a SPARQL endpoint. | No | No (identifiers only) | External IDs for E3 gold | **Circularity:** hg-skill already queries all of them for review-queue candidates. The LLMs were also trained on Wikidata and Wikipedia text. | Wikidata CC0; Getty ODC-By | **Reference only**, never a source of documents |
| 9 | **Europeana**, **Smithsonian Open Access** | Europeana metadata in EDM, CC0, via API and SPARQL. Smithsonian: more than 17 million CC0 metadata records (about 47 GB of JSON) on AWS. | Short descriptions | No | An optional generalisation set for `human_made_objects` | Few Nepalese records. Record-style text is not archival prose. | CC0 metadata | **Optional**, not paper 1 |
| 10 | **HeritageGraph KG snapshot** (via `hg sync`) | The KG that hg-skill resolves against | — | — | Defines in-KG vs NIL for E3 | **Its provenance decides leakage.** I did not inspect its contents. | CAIR-Nepal open-data bucket | **Must audit** |

### 5.2 Is any existing dataset sufficient?

| Question | Documenta Nepalica | DANAM | Text2KGBench / HIPE / MHERCL |
| --- | --- | --- | --- |
| Can the ingestion and extraction stages process it? | After converting XML to PDF or JSON, or after adding `.txt` and `.xml` support | Yes (description text) | Only by replacing the HeritageGraph schema |
| Enough to evaluate semantic extraction? | Persons and places only | Some attributes only | Not in HeritageGraph terms |
| Independent gold? | Yes for name tags and authority IDs; it was produced before and apart from hg-skill | Structured fields were written by the same experts as the text, so they are independent of hg-skill | Yes, but for another ontology |
| Ontology alignment and RDF correctness? | No | Partly (it is CIDOC-CRM-based, but its Arches model differs) | No |
| Entity resolution? | Yes (authority file) | Yes, if DANAM IDs are in the KG | Only for Wikidata linking |
| End-to-end source → KG? | No | No | No |
| Overlap with the KG, gazetteers or authorities? | Probably low, but **check** | **Probably high** | Wikidata overlap |
| Risk of leakage or circular evaluation? | Low or medium | High unless the overlap is filtered out | Medium (pretraining) |
| Ontology differs from HeritageGraph? | TEI, not an ontology | Arches/CRM | Yes |

**Conclusion:** no existing resource provides *source document → gold HeritageGraph RDF with gold KG identity*. The existing datasets are useful for **testing the software** (ingest robustness, scale runs, entity-mention recall) but **cannot support the scientific claims in RQ1–RQ4 on their own**. Ontology differences also mean that scores on other benchmarks would measure a different task.

### 5.3 Decision: combine existing records with a small new benchmark

Build a **small expert-annotated benchmark from existing public records**, not from scratch. Use Documenta Nepalica editions and DANAM descriptions as the main sources, plus a handful of real CAIR-Nepal inputs (PDF survey reports and spreadsheets) so that every ingest path is exercised. Reuse existing annotations deterministically wherever they exist. Annotate by hand only what the paper's hypotheses need: core entities, core attributes and relations, HeritageGraph types, KG identity, and ambiguity flags. Do **not** annotate every one of the 44 Container slots.

The benchmark contains:

- the original documents, or their IDs and URLs where the licence prevents redistribution;
- gold entities, attributes and relations in Container JSON;
- the gold HeritageGraph classes and properties, implied by the Container plus the mapping audit;
- gold KG and authority matches, or NIL;
- expert-validated reference RDF;
- a log of ambiguous cases with the acceptable alternatives.

### 5.4 Annotation protocol

**Selecting documents.** Build a sampling frame of eligible documents and draw from it with a seeded script. Stratify on:

- (a) **source type:** TEI edition translation, DANAM monument description, PDF report, spreadsheet rows;
- (b) **subject:** temple or monument, Guthi, festival or ritual, music or performance, person or dynasty;
- (c) **period:** Licchavi, Malla, Shah, modern;
- (d) **language:** English, Nepali in Devanagari, and mixed or transliterated text;
- (e) **entity familiarity:** famous vs obscure, defined by whether the entity has an English Wikipedia article. This stratum is the memorisation control.

Cap documents at roughly 300–1,500 words, splitting long ones into self-contained segments. Record IDs, URLs, retrieval dates and SHA-256 hashes.

**Size for the minimum viable study (planning estimate, not a claim).** The primary test is a paired comparison of per-document triple F1, Full vs B1. If the standard deviation of per-document differences is about 0.15 and you want to detect a 0.07 difference with 80% power at α = 0.05, you need about ((1.96 + 0.84) × 0.15 / 0.07)² ≈ 36 documents. **Both numbers are assumptions.** Estimate the SD from a 10-document pilot, then fix *n*. Working plan: **dev 15 / validation 10 / test 40** documents. At an assumed 10–30 entities per document, that is roughly 400–1,200 test entities. Report the realised counts.

**What annotators label** (Container JSON plus a sidecar file):

1. Entity mentions: Container collection, verbatim label, evidence span. Core collections only: `structures`, `places`, `persons`, `actors`, `guthis`, `festivals`, `ritual_events`, `deities`, `human_made_objects`, `production_events`, `historical_events`.
2. About 10 core attributes chosen from the schema, for example name, `has_architectural_style`, `guthi_type`, `existence_status`, date text and ISO bounds, and material.
3. About 8 core relations, for example `has_current_location`, `managed_by_guthi`, `participates_in_ritual`, `was_produced_by_event`, deity dedication, and person–event roles.
4. Identity: a KG URI from the frozen snapshot, an external ID, or NIL, plus a cross-document cluster ID.
5. Flags: *optional*, *not stated*, *ambiguous* (with category: identity, type, date reading, attribution, OCR) and the acceptable alternatives.

**Ambiguous or incomplete sources.** Follow `references/edge-cases.md`: keep uncertain readings verbatim and do not infer. Annotators must cite the span for every value. Anything inferred from outside the document is either not gold or is marked *optional*.

**Creating and validating the gold RDF.** Map the gold Container with the frozen mapper. The gold graph must pass SHACL; a failure points to a guideline or shape problem, which is logged. A second expert then does the mapping-fidelity audit described in E2. Fix disagreements in the *guidelines or mapping*, never by quietly changing the gold.

**Inter-annotator agreement.** Double-annotate 25–30% of the test documents, blind. Report:

- span and type F1 between annotators for entities and relations (kappa does not suit span tasks);
- Cohen's κ or Krippendorff's α for attribute values and link decisions;
- α for the ambiguity flags.

Decide the agreement thresholds in advance, and report the figures whatever they turn out to be.

**Resolving disagreements.** A third, senior expert adjudicates, using a reason code for each decision. Release the raw annotations of both annotators alongside the adjudicated gold.

**Splits.** Split by document **and** group by site or entity cluster, so that the same monument or Guthi never appears in both dev and test. Dev is for prompt and guideline tuning. Validation is for thresholds (alignment τ, diff 0.85). Test stays locked until every system is frozen.

**Preventing contamination from the KG:**

1. Freeze the snapshot (record its SHA-256) before annotation starts.
2. Delete from it any named graphs or triples derived from the test documents. Match on source hashes in contribution provenance; if the KG has no such provenance, ask CAIR-Nepal.
3. Pin the gazetteers to a commit and reset `curated-links.csv` to its dev-only state.
4. Never run `--interactive` with gazetteer write-back on test documents, except inside E5 and on a copy.
5. Keep annotators blind to system outputs until the gold is frozen.
6. Run a closed-book memorisation probe: ask the model about each test entity *without* the document, and report scores separately for entities it already "knows".

**Workload estimate** (to recalibrate after timing the first 5 pilot documents):

| Task | Assumption | Hours |
| --- | --- | --- |
| Guidelines, training, pilot | 10 documents | \~20 |
| Entity, attribute and relation annotation | 65 docs × 60–90 min | \~65–95 |
| Identity linking | 65 docs × 30–45 min | \~35–50 |
| Double annotation | 12 test docs × \~2 h | \~24 |
| Adjudication and pooling judgements |  | \~25 |
| Mapping audit (\~150 triples) |  | \~6 |
| **Total** |  | **\~175–220 h (about 4–6 person-weeks)** |
| E5 expert sessions (separate) | 2–3 experts × \~10 h | \~20–30 |

**What can be automated without compromising independence:**

| Derived deterministically (safe) | Needs expert judgment |
| --- | --- |
| TEI name tags → pre-filled person and place mentions with spans | Container collection for each entity (Structure vs Monument object vs Place) |
| Authority File IDs → cross-document clusters for persons and places | KG link or NIL against the snapshot |
| DANAM structured fields → candidate attribute values | Relations and roles |
| Calendar conversion of NS/VS/ŚS → ISO bounds (a separately verified converter, not hg-skill's scanner) | Whether a date refers to construction, renovation or an event |
| SPARQL candidate lists for linking (shown as search results, not as answers) | Ambiguity flags and acceptable alternatives |
| Hashes, splits, IDs, SHACL check of the gold | Mapping-fidelity audit |

**Never** pre-annotate with hg-skill or with the model under test; that anchors the gold to the system. If LLM pre-annotation is unavoidable, use a *different* model, annotate 10 documents both ways, and report the difference.

### 5.5 Hybrid strategy: are three components needed?

1. **Existing public benchmarks:** *not needed* for paper 1. The one worthwhile exception is a **secondary silver evaluation** at scale on Documenta Nepalica editions, covering person and place mention recall and authority-file identity over a few hundred editions with no new annotation. It answers a different, narrower question, so it gets its own table.
2. **The small independently annotated benchmark:** **essential**. It is the only basis for RQ1–RQ4.
3. **Real-world records processed by experts:** **recommended but small**. It is E5. Use real CAIR-Nepal backlog items where possible.

**Presenting results from different datasets together:** give each dataset its own table and caption naming *what it measures* (for example "Silver: person/place mention recall vs TEI tags" vs "Gold: HeritageGraph triple F1"). Never average across datasets, and never put them in one ranking.

### 5.6 Presenting the dataset in the paper

Proposed dataset table (one row per source subset plus a total):

| Dataset / source | Docs | Segments | Gold entities / relations | Formats | Languages / scripts | Heritage domains | Annotation types | Gold available | Dev / Val / Test | Licence and access |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Documenta Nepalica (editions) | … | … | … | TEI-XML → text | en; ne (Devanagari, IAST) | legal and administrative, Guthi, temples | E, A, R, ID, amb | yes (released) | … | CC BY-SA 4.0 |
| DANAM descriptions | … | … | … | HTML/JSON → text | en; ne | monuments, rituals | E, A, R, ID, amb | yes / IDs only\* | … | to confirm |
| CAIR-Nepal field reports | … | … | … | PDF, XLSX | en; ne | monuments, festivals | E, A, R, ID, amb | yes | … | to confirm |

**Report:**

- **selection:** the sampling frame, strata, seed, and exclusions with reasons;
- **annotation quality:** IAA per layer, adjudication counts, and the pooling additions per system;
- **representativeness:** the stratum distribution compared with the frame;
- **limitations:** region, period, language and source-type skew.

**Release:** yes, with a DOI (Zenodo). Use CC BY-SA 4.0 if Documenta Nepalica text is included, because ShareAlike carries over. Include:

- document IDs, URLs, hashes and the text where the licence allows;
- the guidelines;
- the raw and adjudicated annotations;
- the gold Containers and gold RDF;
- the KG snapshot ID and hash (and the snapshot itself, if CAIR-Nepal allows);
- the splits;
- the scorer and baseline harness;
- system outputs and manifests;
- a datasheet.

*Rows marked \* : release IDs only if the record licence does not allow redistributing the text.*

**Avoiding over-representation:** name the scope precisely in the title and abstract, for example "Kathmandu-Valley built heritage and 18th–20th-century administrative documents". Show the stratum distribution. Call it *a benchmark for HeritageGraph construction*, not a cultural-heritage benchmark.

### 5.7 Final dataset recommendation

1. **Three datasets to investigate first:** (1) Documenta Nepalica editions plus the Authority File; (2) DANAM monument records; (3) the HeritageGraph KG snapshot itself, to audit overlap and provenance.
2. **Tasks each supports:** Documenta Nepalica: E1 mention recall, E3 identity, and benchmark source documents. DANAM: E1/E2 attributes, benchmark source documents, and E3 if it overlaps with the KG (in which case it is used *only* in S⁻-style tests). Snapshot: defines in-KG vs NIL, and is the leakage audit for E3 and E4.
3. **Recommended for paper 1:** the new benchmark (gold, RQ1–RQ4) built from (1) and (2) plus CAIR-Nepal reports, with an optional Documenta Nepalica silver evaluation and E5 on real records.
4. **Is a custom benchmark necessary?** **Yes.** Nothing public has HeritageGraph-typed gold with KG identity.
5. **The smallest credible benchmark:** about 40 test documents (after a pilot confirms the variance assumption), 15 dev and 10 validation, with core entities, attributes, relations and identity, about 30% double-annotated, and a frozen and cleaned snapshot. Below about 30 test documents, report the results as a case study rather than a comparative evaluation.
6. **First concrete action:** email two groups. (a) The CAIR-Nepal KG maintainers: which sources the current snapshot includes (DANAM? Documenta Nepalica?) and whether contributions carry source hashes. (b) The Heidelberg teams: the licence for DANAM record text and bulk export, and bulk access to the Documenta Nepalica XML and Authority File. The answers decide which sources are usable before any annotation time is spent.

**Verified:** everything in the 5.1 table that has a figure or licence stated. **Uncertain:** the DANAM record licence, what DANAM's counters measure, the licences of MHERCL, EverestNER and NGMCP, and what the KG snapshot contains. **Needs direct contact:** the DANAM licence and export, overlap with the KG snapshot, use of National Archives facsimiles, and Documenta Nepalica bulk XML.

### 5.8 Minimum viable evaluation plan

**People:** 2 domain annotators who read English and Nepali (ideally Newar too), 1 senior adjudicator, and you for engineering. E5 reuses 2–3 of these experts *only* on documents they did not annotate.

**Order of work:**

1. **Weeks 1–2:** add Stage 1 provenance; audit the snapshot; contact the data providers; build the scorer and entity aligner; write guidelines v0.
2. **Weeks 3–4:** pilot 10 documents, measure IAA and time, revise guidelines, and fix *n*.
3. **Weeks 4–8:** annotate dev, validation and test; build the B0/B1 harness and ablation switches; tune on dev; freeze.
4. **Week 9:** run E4 (which yields E1 and E2), E3 including S⁻, and E6.
5. **Week 10:** E5 sessions, error analysis, writing.

**Do first:** E4 with E1 and E2 (the core claim), then E3. **Deferrable:** A-noHints, a second model (strongly recommended before submission if affordable: one proprietary and one open-weights model, on test only), the silver Documenta Nepalica evaluation, and generalisation to Europeana or Smithsonian records.

## 6. How to present the evaluation in the paper

### 6.1 Evaluation methodology section

Write it as a chain of reasoning, one paragraph per link: **claim → what would falsify it → the experiment that tests it**.

1. **Research questions and hypotheses** (RQ1–RQ5, H1–H4), each stated together with the evidence that would *refute* it.
2. **Systems.** Describe Full, B0, B1 and the ablations in one table: the LLM's role, what it sees (ontology card, candidate list), feedback rounds, and the model and its settings. State that all conditions share the model, documents, ontology v1.0.1, snapshot hash and tuning budget. Say why B1 is the strongest *feasible* baseline: it gets the same validator feedback that hg-skill relies on.
3. **Data.** The benchmark construction (5.4), the dataset table, IAA, and the contamination controls, the snapshot cleaning in particular.
4. **Metrics.** Define each formally: alignment, strict vs relaxed, triple F1, hallucination, false merge and split, the validity–correctness gap. Say explicitly that **SHACL conformance is reported as a validity metric, not a correctness metric**.
5. **Statistical analysis.** Paired bootstrap CIs, the test used, the multiple-comparison correction, the number of repeated runs, and which comparisons were pre-registered as primary (Full vs B1 on triple F1; false-merge rate).
6. **Reproducibility.** Commit hash, manifest contents (with Stage 1 provenance), released artifacts.

Justify the design choices in one sentence each. Examples: "URI-independent alignment, because baselines mint different URIs"; "S⁻ snapshot, to test false merges when the true entity is absent".

### 6.2 Results section

Order the results by research question, not by experiment number. Each subsection opens with the answer in one sentence, followed by the table and then the caveats:

- **5.1 RQ1 – End-to-end** (headline table and the paired-difference figure)
- **5.2 RQ2 – Extraction** (per-type table)
- **5.3 RQ4 – Validity vs correctness**
- **5.4 RQ3 – Identity**
- **5.5 Ablations** (which component carries the gain)
- **5.6 RQ5 – Expert effort**
- **5.7 Error analysis**

### 6.3 Interpreting the possible outcomes

| Outcome | How to interpret it and how to write it |
| --- | --- |
| Full beats the baselines | Report the effect size and CI. Attribute the gain only as far as the ablations show it. Write "for model *M* on this benchmark". |
| Some components help and others do not | Report this as a finding. For example, "resolution reduces false merges; scanner hints have no measurable effect". It justifies simplifying the pipeline. |
| SHACL conformance rises but correctness does not | This is the RQ4 result: validation guards form, not truth. Present it as a contribution about evaluation practice in KG construction, not as a failure. |
| Good on some source types, poor on others | Break the results down by stratum. Name the weak types (for example scanned PDFs or Devanagari text). Avoid an overall claim that hides this. |
| Human review helps but takes longer | Report quality per minute, and the review-queue size as the driver. That is a cost–quality trade-off, not a contradiction. |
| Full ≈ B1 | The architecture does not improve correctness for this model. The remaining contributions are the benchmark, the determinism and provenance properties (E6), and possibly lower variance or cost. Say this plainly (see 9.7). |

**Avoiding overstatement:**

- No "significantly" without a test.
- No "accurate" without a number and a CI.
- No claim about cultural heritage in general.
- Keep architectural arguments (auditability, schema-driven zero drift) in the Discussion, clearly labelled as design rationale, not as results.

### 6.4 Discussion and limitations

State these limitations:

- **Dataset representativeness:** region, period, language and source-type skew.
- **Model dependence:** one or two models, and versions change.
- **Annotation subjectivity:** IAA per layer, and the ambiguity log.
- **Ontology coverage:** findings from the mapping audit, such as slots with no fitting property, and unmapped fields.
- **Pipeline-specific limits:** no OCR for scanned pages, no direct XML or text ingest, constant confidence scores.
- **Gold built through the system's own mapper:** this is why the mapping audit exists.
- **Small expert study.**
- **Generalisation** to other heritage domains or ontologies has not been tested.

Keep three registers apart: **empirical findings** (numbers from E1–E6), **architectural arguments** (why deterministic mapping *should* help, and maintainability), and **future work** (calibrated confidence, OCR, automatic external linking, more languages).

## 7. Proposed results tables and figures

Only items that strengthen the argument are listed. **Essential** items are marked ★. The rest go in the appendix if space is short.

| ID | Content | Comparison it communicates | Claim it supports | How to read it |
| --- | --- | --- | --- | --- |
| **T1 ★ Dataset** | The 5.6 table: sources, documents, entities and relations, languages, domains, splits, IAA, licence | — | The benchmark is fit for purpose and its scope is stated | Read it for scope; it does not show representativeness |
| **T2 ★ Main comparison** | Rows: Full, B0, B1 (and A-noKG, A-noFeedback, or put those in T5). Columns: triple P/R/F1, hallucinated-triple rate, false-merge rate, SHACL conformance, processing success rate, tokens and time per document. Mean ± CI over *r* runs. | Architecture vs LLM-only, same model | H1, H2 | The headline is the triple F1 difference with its CI. SHACL appears next to it so that readers see validity and correctness side by side. |
| **F1 ★ Pipeline and evaluation points** | The stage diagram, marking LLM vs deterministic stages and where each experiment measures | — | Makes it clear what is being evaluated | Orientation only |
| **F2 ★ Paired per-document differences** | Per-document triple F1 (Full − B1), sorted, with the bootstrap CI band, coloured by source type | Consistency of the gain across documents | H1 is not driven by a few documents | Most points above 0 means a consistent gain. Clusters below 0 show where the pipeline loses. |
| **T3 ★ Extraction by type** | Entity P/R/F1 strict and relaxed, attribute accuracy, relation F1 and date accuracy, by collection and by source type | Strata within one system | RQ2 | Shows where Stage 1 fails |
| **F3 ★ Validity vs correctness** | A stacked bar per system: conformant and correct, conformant but wrong, non-conformant | B1's repair loop vs Full | RQ4 | A tall "conformant but wrong" segment means SHACL overstates quality |
| **T4 ★ Identity** | Link accuracy, false-merge and false-split rates, NIL F1, gate precision and recall, queue rate and queue precision, under snapshots S and S⁻ | Full vs B1 vs A-noKG | H3 | False merges under S⁻ test whether "a wrong link is worse than no link" holds in practice |
| **T5 Ablations** | Δ triple F1 and Δ false merges vs Full, with CIs | Component contributions | Which parts matter | A CI that includes 0 means no measurable contribution |
| **T6 Expert effort** | Minutes, edits, starting and final F1, queue items, per condition | Correcting hg-skill output vs B1 output | H4 | Indicative only, given the small *n* |
| **T7 ★ Error taxonomy** | Counts by category: missed entity, wrong type, wrong property, invented date, false merge, false split, ingest failure, ontology gap, each with an example | Where the errors come from | Honest diagnosis; motivates future work | Errors are attributed to a stage, which ties back to the architecture |
| **T8 Reproducibility** (can be prose) | Deterministic identity rate, Stage 1 run-to-run F1, traceability rate, fault detection | — | Provenance claims are measured, not asserted | Separates deterministic from stochastic behaviour |

Not recommended: per-class confusion matrices over all 44 collections (too sparse), calibration plots (confidence is a constant), and leaderboards against Text2KGBench or HIPE numbers (a different task).

## 8. Paper structure

**Working titles:**

- *"An LLM Only Where It Is Needed: Ontology-Grounded Knowledge Graph Construction for Nepalese Cultural Heritage"*
- *"Valid Is Not Correct: Evaluating Pipeline vs LLM-Direct Construction of a Cultural Heritage Knowledge Graph"*, if the RQ4 finding turns out to be the strongest.

**Central contribution (conditional on results):** a controlled comparison showing whether, and by how much, restricting the LLM to schema-constrained extraction with deterministic mapping and KG-grounded resolution improves semantic correctness and identity quality over LLM-direct RDF generation. Two further contributions come with it: (b) the first expert-annotated benchmark for HeritageGraph construction, and (c) an open, provenance-recording pipeline.

**Structure:**

1. **Introduction:** the problem (heritage KGs need correct identity and typing; LLM-direct output may be valid but wrong), the RQs, the contributions, and a one-sentence result.
2. **Background and related work:** CIDOC-CRM and HeritageGraph; ontology-guided KG construction (Text2KGBench, OSKGC and BLINKG); recent LLM pipelines for CIDOC-CRM heritage KGs; historical entity linking (HIPE, MHERCL); and "ground-truth-free" KG evaluations, which this paper contrasts with gold-based evaluation.
3. **System:** the stages, with only the details the experiments need (Section 1.1 here), and F1.
4. **Benchmark:** construction, annotation, IAA, contamination controls, T1.
5. **Experimental setup:** systems and baselines, metrics, statistics.
6. **Results:** organised by RQ (6.2 here), with T2–T7 and F2–F3.
7. **Discussion:** interpretation, where the design rationale holds and where it does not, threats to validity.
8. **Limitations and ethics:** community and sacred-site sensitivity (the schema has `sensitivity` fields), data licences, and expert labour.
9. **Conclusion.**
10. **Appendices:** guidelines, ontology card used by B0/B1, prompts, extra tables, datasheet.

**Conclusions the evidence *could* support** (choose after the results):

- "On *n* documents, with model *M*, the pipeline achieved a triple F1 of X versus Y for an LLM-direct baseline with SHACL repair (Δ, CI)."
- "SHACL-conformant graphs still contained Z% unsupported triples."
- "Exact-match-first resolution reduced false merges from A to B at a cost of C false splits, D% of which the diff gate flagged."

Do **not** claim general superiority, completeness, or applicability to all cultural heritage.

**Venue fit:** the in-use or resource tracks of semantic-web venues (for example ESWC or ISWC), journals such as *Semantic Web* or *ACM JOCCH*, or digital-humanities venues. Check current calls; I have not verified any deadlines.

## 9. Threats to validity and reviewer critique

### 9.1 Most important missing experiment

A **same-model LLM-direct baseline with validation feedback (B1), scored against independent gold**. Without it, nothing shows that the architecture, rather than the LLM, produces the quality. Today the repository has neither the baseline nor any gold.

### 9.2 Weakest part of the methodology

Two weaknesses stand out:

- **The gold RDF is produced by hg-skill's own mapper.** It cannot reveal mapping or ontology-fit errors, so the mapping audit has to carry that load, and it is a sample.
- **Sample size.** About 40 test documents and 2–3 experts give wide CIs for anything except large effects.

### 9.3 Strongest criticism a reviewer could make

*"Stages 2–6 are deterministic plumbing. All the semantic work happens in Stage 1, which is an uncontrolled coding agent whose model, prompt and settings are not recorded. Any difference from the baseline may reflect prompt-engineering effort or the schema-validation retry loop, not the architecture."*

The answers are the equal tuning budget, A-noFeedback, Stage 1 provenance in the manifest, repeated runs, and a second model.

### 9.4 Most likely sources of misleading results

1. **KG leakage:** test monuments that are already in the snapshot, for example through DANAM ingestion, inflate linking scores.
2. **Memorisation:** famous entities let the LLM "extract" facts the document does not state, which looks like recall.
3. **SHACL treated as a proxy for correctness.**
4. **URI-dependent scoring** that penalises baselines unfairly.
5. **Gold anchored on system output** through pre-annotation.
6. **`curated-links.csv` write-back** quietly turning test answers into gazetteer entries.

### 9.5 Minimum evidence before submission

- E4 (with E1 and E2) on a locked test set, Full vs B1, with *r* ≥ 3 runs, CIs, and the Holm-corrected primary test.
- E3 under S and S⁻.
- IAA for every annotated layer.
- The snapshot leakage audit and the memorisation stratum.
- E6 items 1 and 2 (determinism and Stage 1 variance).
- Stage 1 provenance recorded for every run.
- The released benchmark, scorer and outputs.

### 9.6 What would make the paper substantially more convincing

- A second model, ideally open-weights so the experiment can be reproduced.
- The E5 expert study on real backlog records.
- The Documenta Nepalica silver evaluation for scale.
- An error analysis that ties each error to a stage.
- A pre-registered analysis plan, for example a timestamped OSF entry made before the test runs.

### 9.7 If hg-skill shows no measurable advantage

Then the architectural thesis is **not supported for that model**, and the paper should say so. It is still publishable as:

1. a **resource paper**: the first HeritageGraph construction benchmark, plus an open, reproducible pipeline whose determinism and traceability are *measured* in E6;
2. an **evaluation-practice finding**, if RQ4 shows that SHACL-valid LLM output is often wrong;
3. a **negative result** with a diagnosis from the ablations and error taxonomy, for example "Stage 1 is the bottleneck, and deterministic mapping neither helps nor hurts".

It would also be a practical signal to simplify the pipeline or to redirect effort to extraction and resolution.

## 10. Prioritized next steps

| # | Action | Type | Exists today? |
| --- | --- | --- | --- |
| 1 | Add Stage 1 provenance to `manifest.json`: model ID and version, agent and harness, SHA-256 of `SKILL.md` and the prompt, sampling settings, token counts | Implement (small change in `skills/common/run_workspace.py`, plus a hook the agent calls when it writes `01_extracted.json`) | No |
| 2 | Email the CAIR-Nepal KG maintainers (snapshot sources, whether contributions carry source hashes) and the Heidelberg teams (DANAM licence and export; Documenta Nepalica bulk XML and Authority File) | Contact | — |
| 3 | Freeze and audit a KG snapshot (record its SHA-256); write the S⁻ builder | Implement + manual audit | `hg sync` and snapshot verification exist |
| 4 | Write annotation guidelines v0 (core collections, attributes and relations from 5.4) and the gold format (Container JSON + sidecar) | Manual | No |
| 5 | Build the scorer: entity aligner, strict and relaxed entity, attribute, date and relation metrics, triple F1, validity–correctness gap, identity metrics, bootstrap and permutation tests | Implement (for example under `eval/`, kept apart from `skills/`) | No evaluation code exists |
| 6 | Pilot 10 documents: time the annotation, measure IAA, estimate the variance of per-document differences, fix *n* and the splits | Manual + automatic | — |
| 7 | Build the B0/B1 harness (ontology card generated from `schemas/HeritageGraph.yaml`, SHACL repair loop through `validate.py`) and the ablation switches (no mirror or gazetteer; single-shot Stage 1) | Implement | Full pipeline exists |
| 8 | Add `.txt` and TEI-XML ingest (or a converter) so that Documenta Nepalica text enters through Stage 0 | Implement | No |
| 9 | Annotate dev, validation and test; tune on dev; freeze all systems | Manual | — |
| 10 | Run E4 (giving E1 and E2), E3 under S and S⁻, then E6, then E5 | Automatic (E5 manual) | — |
| 11 | Error analysis, writing, release (benchmark, scorer, outputs, manifests, datasheet) | Manual | — |

**Do not start annotating** until steps 1–3 are done. The answers about the snapshot and the licences decide which documents are usable at all.

## Sources

**Repository (read at commit `89d3ac4`):** `README.md`, `docs/adr/0001–0005`, `skills/*/SKILL.md`, `skills/01_heritage-extract/scripts/ingest_raw.py`, `skills/02_heritage-entity-resolution/scripts/resolve_entities.py`, `src/hg/mirror.py`, `skills/03_heritage-rdf-mapper/scripts/map_to_rdf.py`, `skills/04_heritage-shacl-validate/scripts/validate.py`, `skills/05_heritage-diff/scripts/diff_graph.py`, `skills/common/run_workspace.py`, `tests/`.

**Datasets and resources:**

- [Documenta Nepalica platform](https://nepalica.hadw-bw.de/nepal/)
- [Documenta Nepalica name index and Authority File](https://nepalica.hadw-bw.de/nepal/ontologies)
- [Documenta Nepalica digital editions licence (CC BY-SA 4.0)](https://hadw-bw.de/node/695)
- [Zotter 2026, edition count](https://heiup.uni-heidelberg.de/catalog/view/1634/2789/132777)
- [Tittel 2022, Documenta Nepalica as linked data](https://preview.aclanthology.org/author-url/2022.eurali-1.2.pdf)
- [DANAM](https://danam.cats.uni-heidelberg.de/danam/)
- [NHDP on B2FIND](https://b2find.eudat.eu/dataset/c03003d2-9405-514c-a022-a2888b3e3636)
- [NHDP CIDOC-CRM description](https://archiv.ub.uni-heidelberg.de/volltextserver/cgi/export/eprint/26742/RDFNT/heidok-eprint-26742.nt)
- [Text2KGBench (arXiv)](https://arxiv.org/abs/2308.02357v1)
- [Text2KGBench-LettrIA](https://ceur-ws.org/Vol-4041/paper3.pdf)
- [HIPE-2022 datasets](https://zenodo.org/record/6089968)
- [MHERCL](https://arxiv.org/pdf/2502.09168)
- [EverestNER](https://github.com/nowalab/everest-ner)
- [NGMCP on the INDOLOGY list](https://list.indology.info/pipermail/indology/2025-July/060838.html)
- [Getty Vocabularies licensing](https://www.getty.edu/research-conservation/tools-databases/vocabularies/data-services)
- [Europeana metadata (CC0)](https://www.europeana.eu/portal/en/rights/metadata.html)
- [Smithsonian Open Access on Source Cooperative](https://source.coop/harvard-lil/smithsonian-open-access)
- [HeritageGraph architecture page](https://cairnepal.github.io/CHLOD/heritage_graph_architecutre.html)
- [Ground-truth-free CIDOC-CRM pipeline (CEUR Vol-4307)](https://ceur-ws.org/Vol-4307/paper14.pdf)
- [BLINKG](https://arxiv.org/pdf/2605.19518)
- [OSKGC](https://ceur-ws.org/Vol-4041/paper1.pdf)
