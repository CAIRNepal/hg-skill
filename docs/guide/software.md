# Software used

## Programs you install

| Software | Role |
|---|---|
| AI coding agent (Claude Code, Codex, Gemini CLI) | Reads sources, drafts records, asks you questions. Commercial products with their own terms |
| Python 3.10+ | Runs the `hg` tools |
| Git | Downloads and versions the project |
| Node.js | Installs the skill (`npx skills`) |
| [HeritageGraph CLI](https://github.com/CAIRNepal/heritagegraph/tree/main/cli) and uv (optional) | Searches published records and submits runs |
| Tesseract (optional) | Reads text in images, on your computer |

## Python libraries

| Library | Version | Used for |
|---|---|---|
| rdflib | 7.6.0 | Reading and writing RDF |
| pyoxigraph | 0.5.11 | Embedded graph database for the local copy of HeritageGraph |
| pyshacl | 0.40.1 | Checking data against the SHACL rules |
| jsonschema | 4.26.0 | Checking the AI's draft against the schema |
| pypdf | 6.21.0 | Reading text from PDF files |
| openpyxl | 3.1.5 | Reading Excel files |
| pyyaml | 6.0.3 | Reading mapping and schema files |
| requests | 2.34.2 | Downloads and lookups |
| pytest, linkml-runtime | dev only | Tests and schema tooling |

The review page and the local MCP server use only Python's standard library.

## Standards and ontology

| Standard | Role |
|---|---|
| [HeritageGraph ontology](https://cairnepal.github.io/heritagegraphontology/) 2.0.0 | Classes and properties |
| [LinkML](https://linkml.io/) | The language the schema is written in |
| [CIDOC CRM](https://cidoc-crm.org/) | Cultural heritage model the ontology builds on |
| RDF, Turtle, N-Quads | Data formats |
| SHACL | Data rules |
| PROV-O | Provenance |
| DCAT, VoID | Dataset description |
| SPARQL | Querying graphs |

## Online services

| Service | Used for | What is sent |
|---|---|---|
| [HeritageGraph](https://heritagegraph.xyz) MCP server | Looking up the graph; building the local copy | Search terms and queries |
| Wikidata, Getty vocabularies, Yale LUX | Finding matching identifiers | Entity names |
| CAIR-Nepal open data bucket, GitHub | Downloading the ontology and snapshots | Ordinary download requests |
| Your AI agent's provider | The assistant itself | Text the assistant reads |

Name lookups can be switched off with `--no-network` on the resolution step.
