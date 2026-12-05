# ADR-0007: Stage 2 Owns Entity Identity (Reuse Before Mint)

## Status
Accepted for reuse of existing HeritageGraph IRIs. The minting scheme for new entities is **open** (see "Open question" below).

## Context
ADR-0004 (native output) made Container ids the graph's subject IRIs and had Stage 2 only *add* `skos:exactMatch` links. The ids are written by the extraction agent (`heritageGraph:struct-nyatapola`), so an LLM chose every subject IRI. Three problems followed:

1. **Duplicates of entities the KG already has.** When the KG mirror held Nyatapola as `heritageGraph:struct-nyatapola` and the agent wrote `heritageGraph:struct-tmp-1`, the graph gained a second HeritageGraph IRI for the same temple, joined to the first by `skos:exactMatch`. The URI policy (`skills/heritagegraph-contribute/references/uri-policy.md`) requires the existing IRI to be reused as the subject.
2. **A fake `ambiguous` status.** Mirror results with several candidates were recorded as `local`, so the Review Queue, the manifest and the reports always showed zero ambiguous entities.
3. **Label-only gazetteer links.** One gazetteer row with the same folded label was linked automatically at confidence 0.95, although homonyms (many "Narayan Mandir", two "Balkumari Temple"s) are the domain's main resolution hazard (ADR-0006).

## Decision
1. **Reuse before mint.** When an entity's resolution is `linked` to an IRI under the HeritageGraph base (a KG mirror hit, or a curator choosing an existing entity), Stage 2 replaces the Container id with that IRI and rewrites every reference to the old id, in CURIE or expanded form, at any depth. The old id is kept in `resolution.original_id`. Links to external authorities (Wikidata, Getty, LUX) never replace the id: HeritageGraph does not make statements with someone else's IRI as subject, and the mapper emits `skos:*Match` for them as before.
2. **Three real statuses.** `linked`, `ambiguous` (several mirror candidates, or a gazetteer label hit that the rules below reject) and `local` (nothing found). `ambiguous` entities get the mapper's `rdfs:comment` review flag.
3. **Gazetteer homonym guard.** A gazetteer row links automatically only if its `kind` equals the entity's kind, and either it comes from `curated-links.csv` (a human decision) or it is the only same-kind row and, for homonym-prone kinds (structure, object, person, group, event), it shares a non-generic context word with the mention.
4. **Honest confidence.** Every resolution records `confidence_basis`: `exact-uri`, `human`, `rule-prior` (a fixed value per rule, not a calibrated probability) or `none`. Local proposals carry no confidence (`null`).
5. **Visible lookup failures.** A failed mirror, Wikidata, Getty or LUX lookup is recorded in the review-queue item's `lookup_errors` instead of looking like "no candidates".
6. **Curated links carry provenance.** `curated-links.csv` rows record `curator`, `curated_at`, `mapping_justification` (`semapv:ManualMappingCuration`) and `source_run`, following SSSOM's `author_id`, `mapping_date` and `mapping_justification`. Older 6-column files are upgraded in place.

## Open question: the minting scheme for new entities
New entities still use the agent-written Container id as subject; the `<kind>/<slug>` URI Stage 2 computes is only a proposal in `resolution.uri`. Two problems remain and need a project decision, because published IRIs cannot change:

- **Collisions.** Label slugs collide for homonyms (two "Narayan Mandir" in different toles get one IRI).
- **Policy and code disagree.** `uri-policy.md` asks for ASCII-folded / IAST slugs; `slugify` keeps Unicode and percent-encodes it.

Options: (a) opaque, never-reused identifiers (for example `structure/hg-01J…`) minted by Stage 2, with names only in labels; (b) slugs disambiguated by place (`structure/narayan-mandir-hadigaun`), with a collision check against the mirror. Option (a) is the usual practice for cultural-heritage identifiers because names change and slugs must not.

## Consequences
- Contributions about an entity the KG already has now add facts to that entity, and Stage 5 counts them as existing references, not new entities.
- Fewer automatic gazetteer links, more review-queue items: a deliberate trade, since a wrong link is worse than none.
- `02_resolved.json` ids can differ from `01_extracted.json` ids; `resolution.original_id` maps back.
