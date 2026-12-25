# Developer guide

## Set up

```bash
git clone https://github.com/CAIRNepal/hg-skill.git
cd hg-skill
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
hg doctor
python -m pytest tests/
```

Use an editable install. The `hg` package imports scripts from `skills/` and reads `schemas/` relative to the checkout,
so a non-editable wheel will not work.

## Repository layout

| Path | Contents |
|---|---|
| `skills/00_heritage-to-rdf` | Pipeline orchestrator |
| `skills/01_heritage-extract` to `skills/06_heritage-contribute` | One folder per stage: `SKILL.md` and scripts |
| `skills/heritagegraph-contribute` | The only skill contributors install; bootstraps the rest |
| `skills/common` | Run workspace, evidence and rights (installed as `hg_common`) |
| `src/hg` | The `hg` command line tool |
| `schemas` | Ontology (LinkML, Turtle, SHACL, JSON Schema). Sources in `schemas/SOURCES.md` |
| `eval` | Benchmark harness and fixtures |
| `tests` | pytest suite, golden files, competency questions |
| `scripts` | Lint, release, ontology update |
| `docs/adr` | Architecture decision records |
| `docs/guide` | This site |

Vocabulary used in code and reviews is defined in `GLOSSARY.md`.

## Where to go next

- [Architecture](architecture.md): stages, artifacts, issues and decisions
- [Extending the project](extending.md): add a check, a command or an ontology release
- [Testing, CI and releases](testing.md)
- [Command reference](../commands.md)
