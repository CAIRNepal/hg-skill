# HeritageGraph Authoritative Ontology Sources

This document records the official upstream repository and raw artifact URLs for the CAIR-Nepal **HeritageGraph** ontology. When the user requests a different version, release tag, or branch, use these URL patterns to fetch and update local schemas.

## Upstream Repository
- **Repository**: [CAIRNepal/heritagegraphontology](https://github.com/CAIRNepal/heritagegraphontology)
- **Documentation**: [https://cairnepal.github.io/heritagegraphontology/](https://cairnepal.github.io/heritagegraphontology/)
- **Default Branch**: `main`
- **Current Version in Repository**: `2.0.0`, fetched at upstream commit `8fe20d7c833686817e7f3dc1d3e249ba2ed99440` (2.0.0 is on `main` and not yet tagged; the latest tag is `v1.1.0`)
- **Namespace**: `https://w3id.org/heritagegraph/` (`hg:` / `heritageGraph:`). Ontology IRI `https://w3id.org/heritagegraph/ontology`, version IRI `https://w3id.org/heritagegraph/ontology/2.0.0`. Releases up to 1.1.0 used `https://cair-nepal.org/heritagegraph/`.

---

## Authoritative Raw Artifact URLs (Default: `main`)

| Artifact | Upstream Raw URL | Local Destination |
|---|---|---|
| **LinkML Schema YAML** | `https://raw.githubusercontent.com/CAIRNepal/heritagegraphontology/refs/heads/main/ontology/HeritageGraph.yaml` | `schemas/HeritageGraph.yaml` |
| **LinkML Container root** (imports the schema above) | `https://raw.githubusercontent.com/CAIRNepal/heritagegraphontology/refs/heads/main/ontology/HeritageGraph-container.yaml` | `schemas/HeritageGraph-container.yaml` |
| **JSON Schema** (generated from the Container) | `https://raw.githubusercontent.com/CAIRNepal/heritagegraphontology/refs/heads/main/ontology/HeritageGraph.schema.json` | `schemas/HeritageGraph.schema.json` and `skills/01_heritage-extract/assets/extraction.schema.json` |
| **Ontology TTL** | `https://raw.githubusercontent.com/CAIRNepal/heritagegraphontology/refs/heads/main/ontology/HeritageGraph.ttl` | `schemas/HeritageGraph.ttl` |
| **SHACL Shapes TTL** | `https://raw.githubusercontent.com/CAIRNepal/heritagegraphontology/refs/heads/main/ontology/HeritageGraph.shacl.ttl` | `schemas/HeritageGraph.shacl.ttl` & `skills/04_heritage-shacl-validate/assets/shapes/HeritageGraph.shacl.ttl` |

---

## Versioning & URL Templates

To download a specific version, release tag (e.g., `v1.0.0`, `v1.0.1`, `alpha.5`), or branch:

### URL Template Pattern
```text
https://raw.githubusercontent.com/CAIRNepal/heritagegraphontology/<REF>/ontology/HeritageGraph.<EXT>
```
Where:
- `<REF>`: Branch name (e.g. `refs/heads/main`), release tag (e.g. `v1.0.1`), or commit SHA.
- `<EXT>`: `yaml`, `ttl`, `shacl.ttl` or `schema.json`; the Container root is `HeritageGraph-container.yaml`.

`python scripts/update_ontology.py --ref <REF>` fetches all five files and copies the shapes and the JSON Schema to the stage assets. Prefer a tag or a commit SHA over `main`, so the version is reproducible.

### Fetch Command Pattern

**PowerShell**:
```powershell
$ref = "main" # or "v1.0.1", "alpha.5", etc.
$baseUrl = "https://raw.githubusercontent.com/CAIRNepal/heritagegraphontology/$ref/ontology"

Invoke-WebRequest -Uri "$baseUrl/HeritageGraph.yaml" -OutFile "schemas/HeritageGraph.yaml"
Invoke-WebRequest -Uri "$baseUrl/HeritageGraph.ttl" -OutFile "schemas/HeritageGraph.ttl"
Invoke-WebRequest -Uri "$baseUrl/HeritageGraph.shacl.ttl" -OutFile "schemas/HeritageGraph.shacl.ttl"
Copy-Item "schemas/HeritageGraph.shacl.ttl" -Destination "skills/04_heritage-shacl-validate/assets/shapes/HeritageGraph.shacl.ttl" -Force
```

**Python (Cross-platform)**:
```python
import urllib.request
import shutil

ref = "main"
base_url = f"https://raw.githubusercontent.com/CAIRNepal/heritagegraphontology/{ref}/ontology"

for filename in ["HeritageGraph.yaml", "HeritageGraph.ttl", "HeritageGraph.shacl.ttl"]:
    urllib.request.urlretrieve(f"{base_url}/{filename}", f"schemas/{filename}")

shutil.copy("schemas/HeritageGraph.shacl.ttl", "skills/04_heritage-shacl-validate/assets/shapes/HeritageGraph.shacl.ttl")
```

---

## Local Usage in Pipeline
- **Validation Stage ([skills/04_heritage-shacl-validate](file:///c:/Users/nabin/Desktop/myall/hg-skill/skills/04_heritage-shacl-validate))**: Uses `schemas/HeritageGraph.shacl.ttl`.
- **Mapping Stage ([skills/03_heritage-rdf-mapper](file:///c:/Users/nabin/Desktop/myall/hg-skill/skills/03_heritage-rdf-mapper))**: Uses predicates and classes derived from `schemas/HeritageGraph.yaml` and `schemas/HeritageGraph.ttl`.
