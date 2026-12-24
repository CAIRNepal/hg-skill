# Curating with the HeritageGraph MCP server

The HeritageGraph platform runs a public, read-only [MCP](https://modelcontextprotocol.io) server over the **live** published knowledge graph. Use it during curation to look things up. It does not replace the pipeline.

- **Endpoint**: `https://heritagegraph.cair-nepal.org/mcp` (streamable HTTP, no authentication)
- **Server name / version seen when this was written**: `heritagegraph` 1.30.0. Run `hg_status` for the current ontology version and graph size.

## Connect

This repository ships a project-level [`.mcp.json`](../../../.mcp.json). In a clone of `hg-skill`, Claude Code offers to enable the `heritagegraph` server the first time you open the project.

In any other folder (for example after `npx skills add`, which installs only the skill), add it yourself:

```bash
claude mcp add --transport http heritagegraph https://heritagegraph.cair-nepal.org/mcp
```

Other agents (Codex, Gemini CLI): add a streamable-HTTP MCP server with that URL, following the agent's own MCP documentation.

## Tools and when to use them

| Tool | Use it for |
|---|---|
| `hg_search` `text` | Find entities by label, in any language. Returns IRIs. Use this to **check whether an entity already exists** before you accept a `local` resolution or mint a new one. |
| `hg_describe` `iri` | Everything the graph states about one entity, optionally with incoming links. Use it to confirm that a candidate is the same thing (location, Guthi, dates), especially for homonyms. |
| `hg_ontology` `term` / `search` | Look up a class or property: definition, hierarchy, domain, range, and the properties SHACL expects. Use it to choose the right class and slot when editing `01_extracted.json`. |
| `hg_qa_list`, `hg_qa_run` | Predefined and competency queries, with validated parameters. |
| `hg_ask` `question` | A plain-language question. The server picks a predefined query or writes SPARQL, and returns the SPARQL it ran. |
| `hg_generate_sparql` | Draft a validated read-only query without running it. |
| `hg_sparql` | Hand-written read-only SPARQL (`SELECT`, `ASK`, `CONSTRUCT`, `DESCRIBE`). Updates and `SERVICE` are refused. |
| `hg_learned_queries` | The generated-query library (pending or approved). |
| `hg_status` | Backend, ontology version, graph size, limits. |
| `hg_save_query` | **Curator write tool.** Adds or approves a library query. See the rules below. |

## Where it fits in the pipeline

| Stage | Use |
|---|---|
| 01 extract | `hg_ontology` to pick classes and slots. `hg_search` to find an existing entity IRI to reference instead of inventing an id. |
| 02 review queue | For each `ambiguous` or `local` item in `02_review_queue.json`: `hg_search` the label, then `hg_describe` each hit. If one is the same entity, record it with `--interactive` (a curator decision) so it is stored in `curated-links.csv`. |
| 05 diff | When `05_diff_report.json` lists `suspected_duplicates`, `hg_describe` the candidates before deciding. |

The review step stays a curator decision. The MCP server supplies evidence; it does not make the link.

## Rules

1. **Live graph vs your mirror.** The server answers from the current published graph. `hg run` and Stage 05 use the snapshot you synced with `hg sync`. If a result from the server contradicts the mirror, the snapshot is probably older: run `hg sync`, then rerun, so the diff gate sees the same graph you reasoned from.
2. **Unreviewed records.** Most records were imported from Wikidata and not reviewed by a person. Each answer carries `records` and `provenance_note` saying which. When you rely on an unreviewed record, say so, and cite the record page the answer links to.
3. **Do not send restricted material.** `hg_ask` and `hg_generate_sparql` are answered by a server-side language model, and every tool call leaves your machine. Never put text from a source marked `guthi-internal` or `restricted-sacred`, or unpublished contributor material, in a question or query. Search with the entity's label only.
4. **`hg_save_query` only on request.** It changes the shared query library. Call it only when the user asks you to save or approve a specific query, and say which one.
5. **Do not paste results into extraction as facts without a source.** A fact in the knowledge graph is not evidence from the document being processed. `evidence_span` must still point at the source.
6. **Namespace.** The live graph and its MCP server reported ontology 1.1.0 and IRIs under `https://cair-nepal.org/heritagegraph/` when this was written; the pipeline now uses `https://w3id.org/heritagegraph/` (ADR-0008). When you take an IRI from a `hg_*` result into `01_extracted.json` or the review queue, replace the prefix with `https://w3id.org/heritagegraph/` (local names are identical). `hg_status` shows the ontology version the server is on.
7. **Answers can fail.** If the server is unreachable, continue with the local mirror and the review queue. Nothing in `hg run` depends on this server.
