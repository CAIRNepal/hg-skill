# HeritageGraph Domain Glossary

Ubiquitous language for the **HeritageGraph** platform and the cultural heritage transformation pipeline.

## Platform & Project Concepts

### HeritageGraph
The CAIR-Nepal open knowledge platform for digitizing, modeling, and preserving cultural heritage data across Nepal and the Himalayan region. Data contributed to HeritageGraph is serialized as validated RDF Turtle (`.ttl`).
- **Namespace**: `heritageGraph:` `<https://w3id.org/heritagegraph/>`
- **Documentation**: [heritagegraphontology](https://cairnepal.github.io/heritagegraphontology/)
- **LinkML Source Schema**: [schemas/HeritageGraph.yaml](schemas/HeritageGraph.yaml)
- **Core Ontology TTL**: [schemas/HeritageGraph.ttl](schemas/HeritageGraph.ttl)
- **Quality Shapes**: [schemas/HeritageGraph.shacl.ttl](schemas/HeritageGraph.shacl.ttl)
- **Upstream Sources**: [schemas/SOURCES.md](schemas/SOURCES.md)

### HumanMadeObject (cultural heritage object)
A physical monument, temple, chaitya, sculpture, manuscript, artifact, or historic structure.
- **HeritageGraph Class**: `HumanMadeObject`, whose `class_uri` is `crm:E22_Human-Made_Object`. Subclasses: `ArchitecturalStructure` (and below it `ReligiousStructure`, `Temple`, `Stupa`, `Chaitya`, `RestHouse`, `Pati`, `Sattal`, `Dharmashala`, `WaterStructure`, `DhungeDhara`, `Pokhari`, `KumariHouse`) and `IconographicObject` (`Paubha`, `Murti`).
- **Container collections**: `human_made_objects`, `structures`, `iconographic_objects`. The Container has no type-designator slot yet, so every structure is emitted as `heritageGraph:ArchitecturalStructure`, never as a subclass.

### Production
An event representing the creation, carving, casting, founding, or construction of a cultural heritage object or monument.
- **HeritageGraph Class**: `Production`, whose `class_uri` is `crm:E12_Production` (Container collection `production_events`).
- **Standard Predicates**:
  - `crm:P108i_was_produced_by`: links object to production event.
  - `crm:P14_carried_out_by`: links production event to creator actor.
  - `crm:P4_has_time-span`: links event to dating interval.
  - `crm:P7_took_place_at`: links event to location/place.

### Actor
An artisan, sculptor, guild, royal patron, donor, or historical entity responsible for commissioning, creating, or transferring a heritage asset.
- **HeritageGraph Classes**: `Actor` (`crm:E39_Actor`), with subclasses `Person` (`crm:E21_Person`), `Guthi`, `CasteGroup` and `DataCustodian`. The schema has no separate Group class.

### Place
A geographical or administrative location (e.g., Patan, Bhaktapur, Kathmandu, specific tole, ward, or complex).
- **HeritageGraph Class**: `Place`, whose `class_uri` is `crm:E53_Place`. Coordinates use `crm:P168_place_is_defined_by` (a GeoSPARQL WKT literal, since ontology 1.1.0; `geo:asWKT` is not valid on a place) as `POINT(lon lat)`.

### Assertion & Provenance
A structured proposition capturing historical, archaeological, or scholarly consensus alongside its verbatim documentary evidence.
- **Ontology Predicates**: `crminf:J4_that`, `prov:wasDerivedFrom`, `prov:wasAttributedTo`

### Local Minting
Proposing a fallback URI under the project base (`https://w3id.org/heritagegraph/<kind>/<slug>`) when an entity matches nothing in the KG mirror or gazetteers. The proposal is recorded in `resolution.uri` and the Review Queue. The graph subject is still the Container id until the minting scheme is settled (see ADR-0007).

### Reuse Before Mint
When Stage 2 links an entity to an IRI that already exists in HeritageGraph (a KG mirror hit, or a curator's choice), that IRI replaces the Container id and every reference to it. The old id is kept in `resolution.original_id`. Links to external authorities (Wikidata, Getty, LUX) never replace the id; they become `skos:*Match` triples. See ADR-0007.

### Resolution Status
`linked` (an existing KG entity, or a confident gazetteer match), `ambiguous` (several candidates, or a lone label hit the context does not support), or `local` (nothing found). `ambiguous` and `local` entities are staged in the Review Queue. `confidence_basis` records where `confidence` comes from: `exact-uri`, `human`, `rule-prior` (a fixed value per rule, not a calibrated probability) or `none`.

### Container
The top-level LinkML `tree_root` class in [schemas/HeritageGraph.yaml](schemas/HeritageGraph.yaml) that anchors intermediate JSON extraction datasets into organized collections (`structures`, `iconographic_objects`, `persons`, `guthis`, `festivals`, `production_events`, `places`).

### Guthi
A traditional Newar socio-religious institution responsible for the governance, ritual maintenance, worship, and physical preservation of monuments and temples in the Kathmandu Valley.
- **HeritageGraph Class**: `heritageGraph:Guthi`, a subclass of `Actor` (`crm:E39_Actor`). The schema does not align it with `crm:E74_Group`.

### Living Heritage
Intangible and active ritual expressions tied to physical structures, including periodic worship (`heritageGraph:RitualEvent`), chariot processions and festivals (`heritageGraph:Festival`), and caste-specific custodial duties.

### Quality Gate (SHACL)
The final validation phase ensuring that generated Turtle files (`graph.ttl`) strictly conform to [HeritageGraph.shacl.ttl](schemas/HeritageGraph.shacl.ttl).

### Pipeline Run
An isolated, deterministic, end-to-end transformation execution on a raw cultural heritage dataset, scoped inside a dedicated run directory (`runs/<run_id>/`).

### Run Manifest
A machine-readable provenance metadata envelope (`manifest.json`) stored in each run directory, recording source file checksums, tool signatures, LinkML schema versions, stage execution timestamps, and entity validation metrics.

### Stage Artifact
A versioned intermediate or final dataset produced by an individual pipeline stage, named using ordered stage prefixes (`00_preprocessed.json`, `01_extracted.json`, `02_resolved.json`, `03_graph.ttl`, `04_shacl_report.json`).

### Review Queue
A staged artifact (`02_review_queue.json`) containing unlinked, ambiguous, or low-confidence entity resolutions flagged for domain expert human curation.

### Curated Gazetteer
A project gazetteer (`curated-links.csv`) capturing approved entity resolutions confirmed by human curators to compound institutional knowledge across future pipeline runs.


### Native HeritageGraph Mapping
The default Stage 3 mapping (`skills/03_heritage-rdf-mapper/assets/mappings/heritagegraph.yaml`), **generated** from `schemas/HeritageGraph.yaml` by `generate_mapping.py` so that `graph.ttl` is typed with the ontology's own `class_uri` / `slot_uri`. Hand-written exceptions go in `heritagegraph.overrides.yaml`. The CIDOC-CRM mapping (`cidoc-crm.yaml`) is the optional alternate. See ADR-0004.

### Vacuous Pass
A Quality Gate result of `CONFORMS` that validated nothing because no `heritageGraph:` instance matched any SHACL shape. Stage 4 fails it (`"vacuous": true`) and reports per-shape coverage.
