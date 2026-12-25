# Plan: a guided contributor copilot for hg-skill

Status: partly implemented on branch `feat/contributor-copilot`, 2026-12-25. See [Implementation status](#implementation-status).

## Goal

A contributor hands over a source and watches the work happen. The tool stops only for questions that need a
person, shows the evidence for each one, and offers concrete answers. The contributor decides when the dataset is
complete.

The pipeline already has run folders, a manifest with attempts, a review queue, SHACL with domain shapes, a
duplicate gate, evidence links and bundling. What is missing is one place where every problem becomes a question,
and one place where every answer is remembered. Most of this plan builds those two things. New libraries come second.

## Who decides

Decided 2026-12-25: **the contributor makes every decision about their dataset, uploads it to the platform, and a reviewer
reviews it there later.**

| Step | Who | What happens |
|---|---|---|
| Prepare | Contributor, with the AI | Answers questions, sets locations, access and consent, signs off as complete |
| Upload | Contributor | Sends the bundle to the HeritageGraph platform |
| Review | Reviewer, on the platform | Accepts, returns with comments, or rejects |
| Publish | Platform | Gives new entities their permanent IRIs and adds them to the graph |

What follows from this:

- The tool advises and warns, and the contributor can choose otherwise with a short reason. It refuses only what is technically
  broken, such as invalid RDF or a failed SHACL check.
- The bundle includes `review_summary.json`: every decision, warnings that were overridden, facts nobody checked, open
  questions, and choices about location or consent. The reviewer sees these first.
- New entities carry temporary ids in the bundle. The platform gives them permanent IRIs on acceptance. Entities already in the
  graph keep their existing IRI.
- Returned comments become new issues in the same run, so the contributor continues where they stopped.
- An uploaded bundle must stay private until it is accepted. **Confirm that the platform does this.**

## What was checked

These were tested on 2026-12-25 against the working tree and the live MCP server.

| # | Finding | Effect on a contributor |
|---|---|---|
| F1 | `hg sync` cannot get a snapshot: `snapshots/latest-manifest.json` in the S3 bucket returns 404. | No synced mirror, so `hg run` skips the duplicate check and still bundles. |
| F2 | All 454 typed entities in the live graph have IRIs under `https://api.heritagegraph.cair-nepal.org/<kind>/<n>`. Stage 2 reuses an IRI only if it starts with `https://w3id.org/heritagegraph/`. | A correct match is marked `linked`, but the entity keeps its new id. Stage 5 then reports it as a duplicate and fails. Reproduced with structure/72. |
| F3 | Stage 5 has no way to record "reviewed, not a duplicate". | The only way past a false alarm is to turn the whole gate off. |
| F4 | In interactive review, "keep minted URI" gets status `linked`, because the check looks for `cair-nepal.org` and the namespace is now `w3id.org`. | Two different "Narayan Mandir" temples, both kept as new, end up with the same IRI. Reproduced. |
| F5 | One row in `curated-links.csv` links every later entity with that label and kind, without checking context. | A decision about the Narayan Mandir in Hadigaun is applied to one in Patan. Reproduced. |
| F6 | A single exact label match in the mirror links without a context check. The live graph already has repeated names (Śivālaya four times). | Wrong merges as the graph grows. |
| F7 | Matching misses other spellings and scripts. The mirror finds nothing for "Pashupatinath Temple" against "Paśupatinātha Mandira", or for "तलेजु भवानी मन्दिर" against "Taleju Bhavānī Mandira". The MCP `hg_search` finds nothing for "Bhavani Mandira". | "Not found" is not reliable, so duplicates get minted. |
| F8 | Evidence links may carry a `quote`, but nothing checks that the quote is in the source chunk. | An invented quote passes. |
| F9 | The MCP server runs ontology 1.1.0; this repository uses 2.0.0. | Terms suggested by the server can differ from the ones we validate against. |
| F11 | `hg_ask` fails from Claude Code: the server has no language model and expects the client to supply one. | Plain-language questions do not work today. |
| F12 | Evidence links stop at the entity, and the PDF reader keeps no word positions. | A fact cannot be traced to its exact line. |

The live graph uses only seven predicates: types, labels, coordinates, status and notes. It has no links between
entities. A contributor who adds "this Guthi manages this temple" adds something the graph does not have at all.

## Design

### 1. One issue format

Every check writes the same kind of record to `issues.json`, whether it comes from resolution, SHACL, the ontology,
dates, evidence or rights.

```json
{
  "id": "dup-7f3a91",
  "kind": "possible_duplicate",
  "severity": "blocking",
  "entity": "heritageGraph:struct-taleju",
  "question": "Is 'Taleju Bhawani Mandir' (page 4) the temple already recorded as structure/72?",
  "evidence": [
    {"from": "source", "chunk_id": "chunk-011", "quote": "..."},
    {"from": "kg", "iri": "https://api.heritagegraph.cair-nepal.org/structure/72", "review_tier": "reviewed"}
  ],
  "options": [
    {"key": "same", "label": "Same temple", "effect": "Reuse structure/72 and add the new facts to it"},
    {"key": "different", "label": "Different temple", "effect": "Create a new entity and stop asking about this pair"},
    {"key": "unsure", "label": "Not sure", "effect": "Leave open for an expert"}
  ],
  "recommended": "same",
  "reason": "Names match after spelling is normalised; coordinates are 12 m apart"
}
```

The id is a hash of the kind, the entity and the values in question. The same problem keeps its id across reruns, and
a changed problem gets a new one.

### 2. One decision log

`decisions.jsonl` is append-only and holds who decided, when, which option, and why.

- `01_extracted.json` stays as the AI wrote it. Corrections are decisions, applied by code before Stage 2.
- A rerun replays the decisions, so nobody answers the same question twice.
- Undo appends a `revert` entry. Full history and restore need no extra database.
- Stage 5 reads the log, which fixes F3.
- The bundle includes the log as provenance.

A decision becomes a reusable rule only when the contributor says so, and the rule keeps its context (place, tole,
coordinates). That fixes F5.

### 3. One activity log

`events.jsonl` records what happened in plain words: "Read page 4", "Matched X to Y because...", "SHACL found 2
problems". `RunWorkspace.stage()` already wraps every stage, so start, finish and failure events come from one place.

### 4. The loop

```mermaid
flowchart LR
    A[Source] --> B[Agent runs the next stage]
    B --> C[Checks write issues]
    C --> D{Safe mechanical fix?}
    D -- yes --> E[Fix and log it]
    E --> B
    D -- no --> F[Ask the contributor]
    F --> G[Decision log]
    G --> B
    C -- no blocking issues --> H[Completion check]
    H --> I[Contributor signs off]
    I --> J[Upload to the platform]
    J --> K[Reviewer]
    K -- comments --> C
    K -- accepted --> L[Published]
```

| Command | Purpose |
|---|---|
| `hg status <run> --json` | Current stage, open issues, what is left |
| `hg next <run> --json` | The next question, blocking ones first, similar ones grouped |
| `hg decide <run> <issue> <option> [--note]` | Record the answer |
| `hg undo <run> [decision]` | Revert an answer |
| `hg complete <run>` | Run the completion check and record the sign-off |
| `hg explain <run> <entity>` | Show the source line and reasons behind a fact |
| `hg gaps [--for <run>]` | Show what the graph is missing |
| `hg impact <run>` | Summarise what the contribution adds |
| `hg ui <run>` | Open the local review page |

The contributor skill tells the agent to call `hg next`, ask the question with the host's own question tool, and call
`hg decide`. This works in Claude Code, Codex and Gemini CLI without any interface work.

**What the agent may fix alone:** formatting, broken references, missing required fields whose value is quoted in the
source. **What it must ask about:** identity, dates with no era, conflicting facts, deletions, sensitivity and licence.
The agent must never change data only to make SHACL pass.

The CLI cannot prove that a person gave an answer relayed by an agent. The log therefore records the channel (`agent` or
`ui`), and the final sign-off should happen in the UI or a terminal.

## Checks to add

| Check | Example question | Uses |
|---|---|---|
| Same entity in the graph | "Is this structure/72?" | Mirror, MCP `hg_describe` |
| Same entity twice in this run | "Are 'Taleju Mandir' p. 2 and 'Taleju Bhawani' p. 9 one temple?" | Same matcher, run against itself |
| Conflict with the graph | "The graph says Extant, your source says destroyed in 1934. Which applies?" | Mirror facts for reused entities |
| Sources disagree | "Page 3 says NS 822, page 7 says NS 824." | Evidence links |
| Quote not in source | "This sentence is not on page 4. Correct or drop the fact?" | `00_preprocessed.json` |
| Date without era | "Is 1934 BS or CE?" with both conversions shown | `calendar_convert.py` |
| SHACL failure | The shape message in plain words, the entity, the source line, possible fixes | `04_shacl_report.json` |
| Ontology fit | "'Trust' is not a class. Did you mean Guthi?"; person and place at once; wrong range | Local ontology, MCP `hg_ontology` |
| Rights | "This page is marked guthi-internal. Exclude these 4 facts?" | `evidence.py` |

When sources conflict, "keep both, each with its source" must always be an option. Disagreement between sources is normal in heritage
work, and the ontology already has `Assertion` for it.

### Better matching

Build one matching key and use it in the mirror, gazetteers and Stage 5:

1. Transliterate Devanagari and IAST to one plain Latin form.
2. Fold common spelling variants (bh/b, w/v, sh/s, final -a).
3. Set aside generic words (mandir, mandira, temple) and dates in names, such as "(1564 CE)".
4. Compare what is left, then weigh type, place and distance.

Names alone only propose a candidate. Linking without asking needs a second agreeing signal, such as place or coordinates. That fixes
F6 and F7.

## Managing the TTL files

Use Git plus the two RDF libraries already installed. No separate RDF version store is needed.

- **Stable output:** sort the Turtle so that a Git diff shows only real changes.
- **Meaningful diff:** `hg diff --between <runA> <runB>` lists facts added, removed and changed, by entity name.
- **Dataset view:** `hg runs` lists all runs with status, open issues and sign-off. `hg merge <runs>` combines signed-off
  runs and passes the result through the same checks, because two valid files can conflict when joined.
- **Ontology upgrades:** `hg recheck --all` re-validates earlier runs when the ontology or shapes change.
- **Large scans:** add DVC only if source files become too large for Git.

## Libraries

Versions and licences are from PyPI on 2026-12-25.

| Library | Decision | Why |
|---|---|---|
| indic-transliteration (MIT) | **Add in phase 2** | Needed for Devanagari matching |
| rapidfuzz (MIT, Python 3.11+) | **Add in phase 2** | Faster and better string scores than `SequenceMatcher` |
| FastAPI (MIT, Python 3.11+) | **Add in phase 3** as extra `[ui]` | Local review page |
| Docling (MIT), Tesseract (Apache-2.0) | **Trial in phase 4**, extra `[ocr]` | We have no OCR engine. Docling documents a Devanagari model that covers Nepali. Keep whichever scores better on our scans |
| Surya (package Apache-2.0) | Trial only if both do poorly | Check the model weights' licence separately |
| nepali-datetime (MIT) | Add when sources have day-level BS dates | `calendar_convert.py` already covers year-level NS, BS and Shaka. nepkit needs Python 3.12 |
| ExifTool | Phase 5 | Reads photo date and GPS, and strips GPS before publishing |
| Trafilatura | Later | Useful once contributors bring web pages |
| ffmpeg + IndicConformer Nepali | Phase 5, extra `[speech]` | Consent rules come first |
| Splink | Not now | 454 entities is too few to need it. Reconsider for large tables |
| Morph-KGC | Not in the core | Stage 3 is already a deterministic mapper generated from the schema |
| ROBOT | Ontology repository, not here | It checks the ontology, not contributions |
| Jena riot | Skip | rdflib and Oxigraph already give two independent parsers |
| Label Studio, HERITRACE | Skip; borrow ideas | Each would keep its own copy of decisions beside our log |
| Quit Store | Skip | Last PyPI release was in 2019, GPLv3+ |

Each optional tool gets an extra, a check in `hg doctor`, and its version in `manifest.json`. CI tests only Python 3.11,
so raise the minimum from 3.10 to 3.11.

## MCP development needed

### HeritageGraph server (remote, stays read-only at first)

| Priority | Change | Why |
|---|---|---|
| 1 | Agree on the permanent IRI for entities, and publish redirects or an alias map | F2. The predefined query examples use a third form, `cair-nepal.org/heritagegraph/resource/...` |
| 1 | `hg_snapshot`: download URL, SHA-256, date, ontology version | F1 |
| 1 | Make `hg_search` ignore diacritics and match Devanagari | F7 |
| 1 | Move the server to ontology 2.0.0 | F9 |
| 2 | `hg_match`: a batch of names with type, place and coordinates in; ranked candidates with reasons out | One call replaces dozens, within the 120 reads per minute limit |
| 2 | Add gap and connection queries to the predefined library | Shared by every agent and the website |
| 2 | Configure a language model for `hg_ask`, with a daily budget | F11. Needed for the website; agents can write SPARQL themselves |
| 3 | `hg_submit_contribution` and `hg_contribution_status`, with login | Upload from the agent and receive review comments. Until then, upload the bundle on the website |

Validation stays local. Sending unpublished or sacred material to a server for checking is not acceptable.

### Local server (`hg mcp`, new)

A thin wrapper over the commands above: `run_status`, `next_issue`, `decide`, `undo`, `completeness`. Build it after the CLI is
stable. MCP Apps could later show the review page inside a chat, but the official client list seen today does not include
Claude Code, so the local web page comes first.

## Review page

`hg ui` serves a page on localhost only. It reads and writes the same files as the CLI.

| View | Shows | Actions |
|---|---|---|
| Activity | Current step and recent events | Pause, rerun a stage |
| Facts | Source page beside the extracted facts | Accept, edit, reject |
| Questions | Open issues with evidence and a recommendation | Decide, undo, apply to similar |
| Timeline | Dated events in every era, with uncertainty | Open the source of a date |
| Map | New and existing structures by location | Spot duplicates and swapped coordinates |
| Completeness | The checklist below | Sign off |

## Superpowers

Each one is a feature on top of the issue, decision and activity logs. Together they form one loop: add a document, see
what it connects to, see what is still missing.

| Superpower | Already there | Missing | Phase |
|---|---|---|---|
| X-ray vision | Chunks with page and paragraph; entity-to-chunk links | Links per fact, exact position | 1 |
| Perfect memory | Mirror, gazetteers, Stage 5 | Working reuse (F2), spelling and script matching (F7) | 0 and 2 |
| Contradiction detector | `Assertion`, `Proposition` and `reconciliation_status` in the ontology and Container | The comparison itself | 2 |
| Gap radar | SPARQL on the mirror | Gap queries, matching gaps to the document | 2 |
| Connection finder | SPARQL, `hg_describe` with incoming links | Links in the graph; search across runs | 2 |
| Plain-language questions | `hg_ontology`, `hg_sparql`, 54 predefined queries | A route that works from the contributor's agent (F11) | 2 |
| Time travel | Era to CE conversion by year | CE to other eras, timeline view | 2 and 3 |
| Instant reader | PDF text, living-heritage tags | OCR, images, translation | 4 |
| Field mode | Oral history classes in the ontology | Capture, transcription, consent, Container support | 5 |

### X-ray vision

**Experience:** click any fact and see the exact line it came from.

1. Extend `01_evidence.json` from entity level to fact level: entity, field, chunk and quote. Keep reading the old form.
2. The AI supplies the quote. Code finds it in the chunk and stores its position. A quote that is not found becomes an
   issue (F8).
3. Add `hg explain <run> <entity> [field]`: the quote, page, date conversion, match reason and decisions behind a fact.
4. In `hg ui`, highlight the line on the page image. Text PDFs and OCR output both need word positions for this, which the
   current PDF reader does not keep. Until then, highlight the paragraph text.

### Perfect memory

**Experience:** "This temple may already be in the graph under another spelling. Same one?"

This is the matching key described above plus the decision log. Confirmed spellings become alternative names for
that entity, so the next contributor benefits.

### Contradiction detector

**Experience:** "Two sources disagree on the construction date." Both are kept, each with its source.

1. List the facts that should have one value: construction date, coordinates, existence status, current keeper.
2. Compare within the run, with other runs, and with the mirror. Compare meaning, not text: overlapping date ranges agree, and
   coordinates within a set distance agree.
3. Offer: first is right, second is right, keep both, or these are two different entities.
4. "Keep both" writes two `Assertion` records with their sources and `reconciliation_status: conflicting`. The entity
   gets no plain value unless a person picks a preferred one.

### Gap radar

**Experience:** "These 12 monuments have no date. Your document may fill two."

1. Define the expected facts per type in one small file, for example structure: date, place, coordinates, Guthi, deity.
2. `hg gaps` runs the queries on the mirror. `hg gaps --for <run>` keeps only entities the document mentions, and points to the
   passage that may hold the answer.
3. A gap is an invitation, never an error. The AI must not fill one without a source.

The live graph shows how much there is to gain. Of 380 structures, only 4 lack coordinates, but none has a date, place, deity or
Guthi recorded as data. About 115 have a year or century only inside the name, such as "Taleju Bhavānī Mandira (1564 CE)".
Turning those into proper dates, with human review, is a good first project.

### Connection finder

**Experience:** "This Guthi also appears in three other records."

1. After Stage 2, look one and two steps out from every matched entity: same Guthi, deity, festival, patron or place.
2. Search the mirror and the contributor's other runs. Say which connections come from unreviewed records.
3. Show stated links and possible links separately. Sharing a name is only a possible link.

The live graph has no links between entities today, so early results will come from the contributor's own runs.

### Time travel

**Experience:** Nepal Sambat, Bikram Sambat and CE side by side, with a monument's history on a timeline.

1. Extend `calendar_convert.py` to go from CE back to each era. Show a range where one year spans two, and always show
   the date as written first.
2. Use nepali-datetime only for full BS dates within the range it supports.
3. Draw each event as a bar as wide as its uncertainty, so "17th century" never looks like an exact year. Conflicting dates
   appear as separate bars.

### Plain-language questions

**Experience:** ask in Nepali, Newar or English, with no SPARQL.

`hg_ask` failed for both test questions, one in Nepali and one in English. The server has no language model, and it relies on a
client feature ("sampling") that this Claude Code session does not offer.

1. **Now, with no server work:** the contributor's agent writes the query itself. The skill tells it to resolve
   names with `hg_search`, check terms with `hg_ontology`, prefer a predefined query, then run `hg_sparql`.
2. Every answer states how the question was understood, links the records, says which are unreviewed, and offers the
   query. An empty result is reported as "not recorded", not as "does not exist".
3. **Later, for the website:** configure a model on the server with a daily budget.
4. Test with real questions in each language. Newar needs Newar speakers to judge it; do not advertise it before that.

### Instant reader

**Experience:** drop in a scan or photo and get text, translation, and highlighted people, places and dates.

1. Accept images, and detect PDF pages that have no text.
2. Run local OCR and store text, word positions and confidence. Show uncertain words beside the image for correction.
3. Reuse `recognize_heritage.py` for highlights.
4. Keep translation in its own file, marked as machine translation. Evidence quotes always come from the original text.

Printed Nepali comes first. Handwriting, inscriptions and old scripts such as Ranjana need a separate trial, so make no promise yet.

### Field mode

**Experience:** take a photo, record an elder's story, and get a draft record.

1. **Field packet first:** a folder with photos, audio, a short form and a consent record, which `hg run` accepts. Any phone
   can produce it, and it tests the idea without an app.
2. **Mobile page second:** it belongs on the HeritageGraph platform, because `hg ui` runs only on the contributor's computer. It
   must work offline and export the same packet.
3. **Speech to text:** AI4Bharat's Nepali IndicConformer is listed under MIT and takes 16 kHz mono audio, which ffmpeg can
   produce. For Newar, a 2026 paper reports about 18% character error after training on 5.39 hours of speech, so a
   speaker must correct every transcript. Its licence appears to be non-commercial; check before use.
4. **Container change:** `OralHistoryInterview` and `OralHistoryRecording` exist in the ontology, but the Container has no
   collection for them.

## Impact and credit

After sign-off, `hg impact <run>` prints a short summary from the Stage 5 report and the decision log:

> You added 14 facts, linked 3 monuments and resolved 1 conflict. HeritageGraph can now answer 2 more questions.

- Label the numbers "proposed" until a reviewer accepts the contribution.
- Credit finding errors, resolving conflicts and reviewing, as well as adding facts.
- No points or rankings for volume.
- Public profiles are opt-in, with a chosen name and optional ORCID, never an email address.
- Give each accepted dataset a citation file. A DOI per dataset or per release needs a decision on who issues it.
- Name knowledge holders only if their consent record says so.

Profiles and citation pages are platform work; `hg impact` and the citation file belong here.

## Safeguards

These are requirements, not features. They ship before the feature that creates the risk.

### AI suggestions stay labelled

Every fact has a status: `ai_suggested`, `human_confirmed` or `human_corrected`. The page, the summary and the bundle all show
it. Signing off a dataset after checking a sample does not turn the unchecked facts into confirmed ones.

### Vulnerable objects have no exact location in public

- By default, withhold exact locations for idols, paubhas and other movable objects. The contributor can choose to show one; the
  bundle flags that choice for the reviewer.
- Publish the district or municipality only. Removing coordinates is not enough: a link from an idol to a temple gives the
  location away, as do notes, quotes and photo GPS data.
- Check all of these before bundling, and ask the contributor about each one found. Withheld data stays in a private file on
  their computer.
- Do this before anything reaches a public Git repository, because history keeps deleted text.

### Consent comes before publishing

- Oral histories and restricted rituals need a consent record: who agreed, to what (recording, transcript, publication, naming), when,
  and how to withdraw. The contributor confirms this. Without a record, the
  material is left out unless they decide otherwise, and the reviewer is told.
- One person's consent may not be enough for knowledge a Guthi or community holds. Ask who else must agree.
- Say before recording that copies already downloaded cannot be recalled.
- Local Contexts TK Labels are chosen by communities. The tool may show them but must not assign them.
- **Ask before AI reads it.** A hosted AI agent sends source text to its provider. For restricted sources, get agreement first
  or process them by hand or with local tools.

Three sets of access levels exist today: this pipeline (`public`, `guthi-internal`, `restricted-sacred`), the ontology's
`AccessProtocol` (`Open`, `CommunityUseOnly`, `InitiatesOnly`, `SecretSacred`, `Seasonal`) and the server
(`sensitive_indigenous`, `community_only`). Agree on one mapping. When unsure, use the stricter level.

## When a dataset is complete

The contributor decides. The tool shows this checklist, and anything unmet goes into the review summary. Only a failed SHACL
check blocks the upload:

- every chunk is processed, or skipped with a reason
- every fact links to a source, and every quote is found there
- SHACL passes and is not vacuous
- no blocking issue is open; items sent to an expert are left out of the bundle and listed
- the duplicate check ran against a snapshot; "skipped" does not count
- every restricted fact has a rights decision, and every oral history has a consent record
- no exact location of a vulnerable object is in the public files
- a person has checked a random sample

Sample size matters. If 20 random facts are all correct, the true error rate could still be about 14% (95% confidence).
It takes 59 correct facts to say it is below 5%. Check everything when a run has fewer facts than the sample.

If the files change after sign-off, the sign-off becomes invalid.

## Build order

| Phase | Work | Done when |
|---|---|---|
| 0. Repair and protect | F1–F6 and F8; loud warning when the duplicate check is skipped; temporary ids for new entities; location and consent checks at bundling | A run containing structure/72 reuses its IRI and passes Stage 5; two Narayan Mandirs keep two IRIs; a test idol's location reaches the bundle only if the contributor chose it |
| 1. Ask and remember | Issue format, logs, `status`/`next`/`decide`/`undo`, fact status, **X-ray vision** | A contributor finishes a run by answering questions in chat; a rerun asks nothing twice; every fact shows its line |
| 2. Think ahead | **Perfect memory, contradictions, gaps, connections, plain-language questions**, era conversion both ways, `hg impact` | Better duplicate recall on the test set with no more wrong merges; planted conflicts are all found |
| 3. See and sign | `hg ui` with timeline and map, completion check, sign-off, `hg runs`, `hg merge` | Two or three contributors finish a real document without help |
| 4. Read anything | **Instant reader**: OCR trial, images, translation | The chosen engine beats the current PDF path on our scans |
| 5. Go to the field | **Field mode**, `hg_match`, submission tools, `hg mcp`, profiles and citations | One interview goes from recording to reviewed draft with consent on file |

Start the test set in phase 0: 20–30 real documents with checked answers, scored by the existing `hg eval`. Until it exists, we cannot
tell whether a new tool helps.

For the period before the snapshot is published, `hg sync` can build a mirror from the public endpoint. The live graph
has about 1,700 triples, so this is small.

## Further ideas

- **Ask the most useful question first.** One answer about a place may settle ten temples.
- **Second reader.** For risky facts, extract twice independently and raise an issue where the results differ.
- **Learn from corrections.** Track which fields people correct most, and improve that part of the extraction skill.

## Risks

- **Too many questions.** People will click through them. Group similar ones, and track questions per 100 facts.
- **Trusting the recommendation.** Show the evidence before the recommendation, and never preselect an answer.
- **Features ahead of data.** Connections and plain-language questions will look weak while the graph is sparse. Gap radar
  comes in the same phase to help fill it.
- **Restricted material.** Questions and logs can contain sacred or internal text. Keep both local, and filter them when
  bundling with `--public-only`.

## Decisions

**Settled:** the contributor decides on identity, conflicts, locations, consent and completeness, and a reviewer checks the
result on the platform.

**Defaults this plan will use unless someone objects:**

- New entities get temporary ids; the platform assigns permanent ones.
- `hg sync` builds its mirror from the public endpoint until a snapshot is published.
- Public location for vulnerable objects defaults to the municipality.
- DOIs, if wanted, are issued by the platform after acceptance.

**To confirm with the platform team:**

1. Are uploads private until accepted?
2. Which file format does the upload accept, and can it take the review summary?
3. Will `api.heritagegraph.cair-nepal.org` stay the permanent address for entities?
4. How is published material removed when someone withdraws consent?

## Implementation status

| Phase | Done | Not done |
|---|---|---|
| 0 | F1 (mirror built from the public endpoint while no snapshot exists), F2-F6, F8, warning when the duplicate check is skipped, location and consent checks at bundling | The 20-30 document test set, which needs real documents and checked answers |
| 1 | Issues, decision and activity logs, `status`/`next`/`decide`/`undo`/`edit`, fact status, quote checks, skill update | Word positions on the page image |
| 2 | Matching across scripts, conflicts, date questions, gaps, connections, era conversion, impact, review summary | Matching by distance and place; measuring duplicate recall (needs the test set) |
| 3 | `hg ui` with timeline and position plot, checklist, sign-off, `runs`, `merge`, `diff --between`, `recheck` | A base map; trials with contributors |
| 4 | `hg ingest` for images through a local Tesseract | OCR engine trial on real scans, translation, scanned-PDF detection |
| 5 | Field packet folders, consent records, `hg mcp`, citation file | Speech to text, mobile page, photo GPS handling, direct submission, profiles |

Choices that differ from the plan:

- Transliteration and name matching are written in `hg/matching.py`; no new dependency, so Python 3.10 still works.
- `hg ui` uses the standard library, not FastAPI.
- A unique exact name in the graph still links, and raises a `confirm_link` question, because the graph has little to
  corroborate it with yet. Two entities that share a name in any spelling are always asked about.
- Changes to the HeritageGraph MCP server belong to the platform repository and are all still open.

