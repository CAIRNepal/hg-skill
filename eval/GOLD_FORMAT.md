# Gold benchmark format

A benchmark is a directory of document directories. Each document directory holds:

| File | Purpose |
| --- | --- |
| `gold.json` | Gold Container (same collections as the extraction Container). Core collections only: `structures`, `places`, `persons`, `actors`, `guthis`, `festivals`, `ritual_events`, `deities`, `human_made_objects`, `production_events`, `historical_events`. Every entity needs `id`, `name` (verbatim label) and an `evidence_span` (`page_number`, 2-item `paragraph_span`). |
| `sidecar.json` | Identity and flags, keyed by container entity id. |
| `source.txt` | Optional source text. |
| `predicted.json`, `known_errors.json` | Fixture only: a system output with documented errors, for scorer tests. |

## Sidecar

```json
{
  "doc_id": "doc-001",
  "entities": {
    "heritageGraph:struct-krishna-mandir": {
      "identity": {"kg_uri": "https://...", "cluster_id": "cl-krishna-mandir"},
      "optional": false,
      "not_stated": ["has_architectural_style"],
      "ambiguous": {"category": "identity", "alternatives": ["..."]},
      "acceptable_alternatives": {"name": ["Krishna Temple"]}
    }
  }
}
```

- `identity` (required for every container entity): exactly one of `kg_uri` (an entity in the frozen snapshot), `external_id` (e.g. `wikidata:Q...`, secondary) or `nil: true` (new to the KG); plus a `cluster_id` shared by the same entity across documents.
- `optional`: the entity counts neither for nor against a system.
- `not_stated`: slots the source does not state; any predicted value is a hallucination.
- `ambiguous.category`: one of `identity`, `type`, `date reading`, `attribution`, `OCR`.
- `acceptable_alternatives`: slot -> accepted alternative values.
- `pooled`: provenance of an entity added by pooling (`eval.pooling`): `item_id`, `seed`, `systems` that predicted it. Informational; scoring ignores it.
- Unknown keys are errors.

## Reference graph

`eval.gold.build_reference_graph(doc, out.ttl)` maps `gold.json` with the deterministic mapper and checks it against `schemas/HeritageGraph.shacl.ttl`. A non-conformant or vacuous graph raises `GoldError`; fix the guidelines or mapping, never the gold quietly. SHACL conformance is validity only, not correctness.

## Loading

`eval.gold.load_benchmark(dir)` / `load_gold(doc_dir)` validate both files and raise `GoldError` listing every problem found.
