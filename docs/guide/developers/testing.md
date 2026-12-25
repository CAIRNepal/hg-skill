# Testing, CI and releases

## Tests

```bash
python -m pytest tests/                 # everything; slow
python -m pytest tests/test_copilot.py  # one area
python scripts/lint_skills.py
hg doctor --no-network
```

The full suite takes many minutes. Test files are independent, so they can be run as separate processes in parallel.

Golden files in `tests/golden` check that the graph output stays the same (isomorphic). Update them only when a change in
output is intended.

## Continuous integration

| Workflow | When | Does |
|---|---|---|
| `contributions-ci.yml` | Push and pull requests on `main` and `integration/**` | `hg doctor`, mapping drift check, full tests on Ubuntu and Windows |
| `validate-skills.yml` | Push to `main`, pull requests | Skill lint, skill listing, bootstrap from the checkout |
| `release.yml` | Tags `v*` | Checks the version marker and creates a GitHub release |
| `docs.yml` | Changes to this site on `main` | Builds with `--strict` and deploys to GitHub Pages |

Windows is a supported platform: use `pathlib`, set encodings explicitly and avoid shell-specific commands.

## Releases

```bash
python scripts/release.py vX.Y.Z
git push origin vX.Y.Z
```

The script builds a tagged commit whose `VERSION` matches the tag, without moving `main`. Installs from `main` follow
`main`; installs from a tag stay pinned.
