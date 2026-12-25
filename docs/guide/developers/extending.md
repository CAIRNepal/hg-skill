# Extending the project

## Add a check

1. In `src/hg/checks.py`, write a function that takes a `Run` and returns a list built with `issue(...)`. Put into
   `values` everything that should make it a *new* question when it changes.
2. Call it from `collect()`.
3. If an answer changes data, handle its kind in `apply.py`; if it changes what is published, in `safety.py`.
4. Write the question for a heritage expert, not a programmer. Show the source passage.
5. Add a test in `tests/test_copilot.py` that raises the issue, answers it and checks the outcome.

For a SHACL rule that contributors often hit, add a sentence to `PLAIN_RULES` in `checks.py`.

## Add a command

Register it in `src/hg/commands.py`. Support `--json`, and follow the exit codes in the
[command reference](../commands.md). Put the logic in a module, not in the command function, so the review page and the
MCP server can use it too.

## Change the ontology

```bash
python scripts/update_ontology.py --ref <branch or tag>
python skills/03_heritage-rdf-mapper/scripts/generate_mapping.py
python skills/03_heritage-rdf-mapper/scripts/generate_mapping.py --check
python -m pytest tests/
```

## Change a skill

`SKILL.md` files are instructions to an AI agent. Keep the contributor skill's rules intact: ask and do not guess, record
only answers the contributor gave, and never send restricted text to outside services. Then run
`python scripts/lint_skills.py`.

## Edit this site

```bash
pip install mkdocs-material
mkdocs serve
```

Pages are in `docs/guide`. A push to `main` that changes them deploys the site.

## Rules for contributions

- The repository and its issues are public. Never commit restricted material, real oral histories or personal data.
- Anything that leaves the contributor's computer must pass through `safety.py`.
- Record significant design choices as an ADR in `docs/adr`.
