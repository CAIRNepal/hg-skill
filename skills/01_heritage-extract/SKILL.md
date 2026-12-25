---
name: heritage-extract
description: >-
  Extract structured records from raw cultural-heritage material into schema-validated JSON.
  Stage 1 of the heritage-to-rdf pipeline, capturing objects, structures, living heritage, and provenance.
disable-model-invocation: true
metadata:
  internal: true
---

# Heritage Extraction (Stage 1)

Transform unstructured text, field notes, inscriptions, or tabular heritage records into `extracted.json` conforming to `assets/extraction.schema.json` (compiled natively from `schemas/HeritageGraph.yaml`).

Accuracy takes absolute precedence over completeness: downstream stages mint URIs and triples directly from this output, so unverified inferences permanently corrupt the knowledge graph.

## Workflow

1. **Ingest & Preprocess**: Run the ingestion CLI to parse raw inputs (.pdf, .txt, TEI-XML `.xml`/`.tei`, .csv, .tsv, .xlsx, .json), clean OCR noise, and discover living heritage candidate tags:
   ```bash
   python skills/01_heritage-extract/scripts/ingest_raw.py raw_input.pdf --out preprocessed.json
   ```
   `.txt` and TEI-XML are chunked by paragraph; each chunk's `evidence_span` carries `source_file`, `paragraph_span`, and `format` (no page numbers). TEI `<teiHeader>` and `<note>` are skipped; non-TEI or malformed XML and other extensions fail with a clear error.
2. **Extract Entities**: Guided by `preprocessed.json` and its candidate tags, structure records into typed collections within the LinkML `Container` following the **Extraction Rules** below. Output to `extracted.json`.
3. **Link entities to their sources**: write `01_evidence.json` beside `01_extracted.json`, listing for each entity the `chunk_id`s of `00_preprocessed.json` it came from. The extraction schema has no field for this, and the chunk is what carries the page or paragraph span, the sensitivity tier and the licence. An entity's tier is the most restrictive tier among its chunks; an entity left unlinked in a run that has restricted chunks is treated as restricted, not public. `validate_extraction.py --run-dir` checks the links.
   ```json
   {"links": {"heritageGraph:struct-nyatapola": ["chunk-001"], "heritageGraph:guthi-x": ["chunk-001", "chunk-004"]}}
   ```
   Cite the sentence behind each fact when you can: `{"chunk_id": "chunk-001", "field": "existence_status", "quote": "<words copied exactly from the chunk>"}`. A quote that is not in the chunk is raised as a question.
4. **Validate**: Run the quality gate script.
   ```bash
   python skills/01_heritage-extract/scripts/validate_extraction.py extracted.json
   ```
   **Completion Gate**: Must exit with code `0` (`OK: N entity/record(s) valid`). Remediate all schema and referential errors in `extracted.json`; never loosen the schema.
5. **Record provenance**: After writing the Container, record how it was produced in the Run Manifest. Pass what you know (model id and version, your agent and harness, the skill and prompt files to hash, sampling settings, token counts, start and end timestamps); omit what you do not know and it is recorded as absent. Rerun it whenever you re-author `01_extracted.json`; a changed record makes later stages stale.
   ```bash
   python skills/01_heritage-extract/scripts/record_extraction_provenance.py --run-dir runs/<run_id>      --model-id <id> --model-version <ver> --agent <agent> --harness <harness>      --skill-file skills/01_heritage-extract/SKILL.md --prompt-file <prompt.txt>      --temperature <t> --input-tokens <n> --output-tokens <n> --started-at <iso> --finished-at <iso>
   ```
6. **Report**: Summarize results using the **Reporting Format**.

## Extraction Rules

- **Container Structure**: Output a single JSON object representing the LinkML `Container` with an `id` (e.g., `heritageGraph:batch-<name>`) and typed entity arrays (`structures`, `human_made_objects`, `iconographic_objects`, `places`, `persons`, `actors`, `guthis`, `festivals`, `ritual_events`, `production_events`, `assertions`).
- **Entity Identification**: Every entity must have a unique CURIE `id` with prefix `heritageGraph:` (e.g., `heritageGraph:struct-nyatapola`, `heritageGraph:place-bhaktapur`).
- **Living Heritage Modeling**: Explicitly capture living cultural heritage:
  - **Guthis**: Extract social/religious trusts into `guthis` with `guthi_type` (`SiGuthi`, `JatraGuthi`, `PujaGuthi`, `TempleGuthi`, `NashaGuthi`, `SanaGuthi`, `SanGuthi`, `RajGuthi`).
  - **Festivals & Rituals**: Extract Jatras and rites into `festivals` or `ritual_events` and link structures via `participates_in_ritual`.
  - **Architectural Style**: Assign controlled values to `has_architectural_style` (`Pagoda`, `Shikhara`, `Dome`, `Chaitya`, `Stupa`).
- **Verbatim Fidelity**: Copy names and labels exactly as written. Disambiguating text (century, role, caste, context) goes into `note` or `description`. Never normalize or translate indigenous terms.
- **Dual Date Representation**:
  - `text` / `note`: Date string as written (e.g., `"c. 1702 CE"`, `"NS 822"`).
  - Bounds (`date_earliest`, `date_latest` on a `time_spans` entry) come **only** from the converter, never from your own arithmetic. A year of Nepal Sambat, Vikram Sambat or Shaka spans two CE years, so the bounds are an interval:
    ```bash
    python skills/01_heritage-extract/scripts/calendar_convert.py "NS 822"
    ```
    Copy its `date_earliest`, `date_latest` and `date_precision` into the time span and link the era's `calendar_system`. If it exits 1 (no era written, a regnal date, "in the reign of ..."), record the text only and leave the bounds empty. Never assume a bare year is CE: in Nepali sources it is often VS.
- **Referential Integrity**: Cross-references (e.g. `has_current_location`, `managed_by_guthi`, `was_produced_by_event`) must resolve to declared entity IDs within the container or canonical URIs.
- **Edge Cases**: For OCR noise, complex attribution language, lots, or conflicting records, consult [references/edge-cases.md](references/edge-cases.md).

## Output Template

```json
{
  "id": "heritageGraph:batch-bhaktapur-001",
  "structures": [
    {
      "id": "heritageGraph:struct-nyatapola",
      "name": "Nyatapola Temple",
      "note": "A five-tiered pagoda temple dedicated to Siddhi Lakshmi in Taumadhi Square, built by King Bhupatindra Malla.",
      "has_architectural_style": "Pagoda",
      "has_current_location": "heritageGraph:place-taumadhi",
      "managed_by_guthi": ["heritageGraph:guthi-siddhi-lakshmi"],
      "participates_in_ritual": ["heritageGraph:ritual-bisket-jatra"]
    }
  ],
  "places": [
    {
      "id": "heritageGraph:place-taumadhi",
      "name": "Taumadhi Square, Bhaktapur"
    }
  ],
  "guthis": [
    {
      "id": "heritageGraph:guthi-siddhi-lakshmi",
      "name": "Siddhi Lakshmi Guthi",
      "guthi_type": "SiGuthi"
    }
  ],
  "ritual_events": [
    {
      "id": "heritageGraph:ritual-bisket-jatra",
      "name": "Bisket Jatra Festival"
    }
  ]
}
```

## Reporting Format

Conclude the run with:
1. Total entities extracted and categorized by collection type.
2. Cross-references resolved and verified.
3. Summary of skipped, damaged, or unresolvable entries with explicit citations.
