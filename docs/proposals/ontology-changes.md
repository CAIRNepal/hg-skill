# Proposed changes for the HeritageGraph ontology repository

These cannot be fixed in `hg-skill`: `schemas/` is copied from
[CAIRNepal/heritagegraphontology](https://github.com/CAIRNepal/heritagegraphontology) by
`scripts/update_ontology.py`, so an edit here would be overwritten. Each item says what the pipeline already does
to cope, so the ontology change can retire that workaround. Written against ontology v1.0.1.

Ordered by how much a consumer of the published data is affected.

## 1. Make the IRIs resolve (deployment, not modelling)

**Problem.** On 2026-12-07 `https://w3id.org/heritagegraph/`, the ontology IRI `…/heritagegraph/ontology`,
a sample instance IRI and `https://w3id.org/heritagegraph/` all returned HTTP 404. The documentation site
(<https://cairnepal.github.io/heritagegraphontology/>) does publish `ontology.ttl`, `.owl`, `.jsonld`, `.json` and
`provenance.ttl`, and says the ontology IRI "supports content negotiation when deployed with the generated server
configuration", so the generated configuration exists and the missing step is deploying it.

**Proposal.**
1. Register `https://w3id.org/heritagegraph/` with the generated redirect rules (pull request to
   [perma-id/w3id.org](https://github.com/perma-id/w3id.org)), pointing at the GitHub Pages files. w3id is
   independent of whoever hosts `cair-nepal.org`.
2. Split the namespace so terms and data cannot collide: keep `…/heritagegraph/` for terms, mint instances under
   `…/heritagegraph/id/`. Today `…/heritagegraph/Temple` (a class) and `…/heritagegraph/struct-nyatapola` (an
   entity) share one flat namespace. This must be decided together with the minting scheme (ADR-0007), because
   published instance IRIs cannot change.
3. Make `owl:versionIRI` (`…/ontology/1.0.1`) resolve to the matching release file.

## 2. Say what may be inferred (axioms)

**Problem.** The Turtle has 520 `owl:Restriction`s and 149 object properties but no `rdfs:domain` (134 have
`rdfs:range`), one `owl:disjointWith` and one `owl:equivalentClass`. A reasoner cannot detect an entity that is both
a Person and a Place; every such check falls to SHACL.

**Proposal.** Declare disjointness for the core kinds, and a domain for each property that has one, then say
plainly in the documentation that this is an application profile of CIDOC-CRM, with SHACL as its checking layer.
In LinkML, per class: `disjoint_with: [Place, HumanMadeObject, Production, ...]` for `Person` / `Guthi`; check that
the generator emits `owl:disjointWith` before relying on it.

**Workaround today.** `skills/04_heritage-shacl-validate/assets/shapes/HeritageGraph.domain.shacl.ttl` checks
ordering and plausibility rules; nothing checks kind-disjointness.

## 3. Names as first-class, multilingual data

**Problem.** Names are one `rdfs:label` string (`name` has `slot_uri: rdfs:label`, range `string`). Heritage data has
several names per entity in several scripts and languages (Nepali, Nepal Bhasa, Sanskrit, Latin transliteration),
each with its own source. ADR-0004 (native output) strips language tags because the shapes require `xsd:string`.

**Proposal.**
- Allow `rdf:langString` for text slots: `sh:or ([sh:datatype xsd:string] [sh:datatype rdf:langString])`, and use
  BCP 47 tags (`ne`, `new`, `sa`, `ne-Latn`, `new-Deva`).
- Add `skos:altLabel` (and `skos:prefLabel`) as multivalued slots.
- Where a name needs provenance, model it as `crm:E41_Appellation` through `crm:P1_is_identified_by` with
  `crm:P190_has_symbolic_content` and a language, and keep `rdfs:label` as the preferred display string.

**Workaround today.** None. Once the shapes allow language tags, `eval/triples.py` already ignores tags when
comparing literals, and `map_to_rdf.py` can emit them (`Mapper(language=…)` exists).

## 4. Sensitivity, licence and evidence on entities

**Problem.** The Container-level `Metadata` class has a `license` string, but no entity class has `license`,
`sensitivity` or a source-span slot. The extraction schema forbids extra properties (75 of 82 definitions are
`additionalProperties: false`), so these facts cannot be attached to an extracted entity at all.

**Proposal.**
- `access_rights`: `slot_uri: dcterms:accessRights`, range enum `AccessTier` (`public`, `guthi-internal`,
  `restricted-sacred`), on `Entity`. Align the enum to Local Contexts TK labels where they exist.
- `license`: `slot_uri: dcterms:license` on `Entity`.
- Per-statement evidence: reuse the existing CRMinf `Assertion` / `Proposition` with `prov:wasDerivedFrom` a
  `DataSource`, plus an optional span (`oa:hasSelector`) on the assertion. Decide whether the span belongs in the
  graph or stays a sidecar.

**Workaround today.** `01_evidence.json` links each entity to its source chunks; the bundle resolves tier, licence
and span from the chunks, emits `dcterms:accessRights` / `dcterms:license` in the contribution's `/meta` graph, and
offers `--public-only` (see `skills/common/evidence.py`). With the slots above, Stage 3 could write them
into the content graph and the sidecar could shrink to the chunk links.

## 5. Typed instances and defined enum values

**Problem.** `Temple`, `Stupa`, `Chaitya`, `Pati`, `DhungeDhara`, `Paubha`, `Murti` exist as classes, but no Container
slot selects them, so every structure is emitted as `ArchitecturalStructure`. The 7 enums have no `meaning:`, so values
such as `…/GuthiType#SiGuthi` are IRIs the mapper builds that the ontology publishes only as individuals typed
`skos:Concept`.

**Proposal.** Add a type-designator slot (LinkML `designates_type: true`) to `ArchitecturalStructure` and
`IconographicObject`; add `meaning:` to enum values, aligned to AAT (Pagoda, Stupa, Shikhara, Chaitya are in AAT) and
Wikidata; publish the 7 enums as `skos:ConceptScheme`s. Use `/` or `#` consistently in value IRIs.

## 6. Provenance of the thing vs. of the record about it

**Problem.** `Entity` carries `prov:wasDerivedFrom`, `wasAttributedTo`, `wasGeneratedBy` and `generatedAtTime`, and
`HumanMadeObject`, `Place`, `Guthi` and others mix `Entity` in. A temple is not derived from a PDF; the *description* of
it is. Asserting `prov:wasDerivedFrom` on the temple conflates the two.

**Proposal.** Keep PROV on `DataSource`, `Assertion` and the contribution graph; remove the mixin from physical and
agent classes, or document it as "the record's provenance". The named-graph-per-contribution design in the bundle
already carries statement-level provenance.

## 7. Calendar conversion data

**Problem.** `CalendarSystem.year_offset_from_gregorian` is one integer, but a Nepal Sambat, Vikram Sambat or Shaka
year spans two Common Era years.

**Proposal.** Replace it, or add beside it, `epoch_start_month_day` and a window description, so the offset is not
misread as exact. `skills/01_heritage-extract/scripts/calendar_convert.py` documents the windows it uses.
