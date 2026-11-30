"""The install surface: only the contributor skill is public to the skills CLI."""
from pathlib import Path

import pytest
import yaml

SKILLS = Path(__file__).resolve().parents[1] / "skills"
STAGES = sorted(p for p in SKILLS.glob("0[0-4]_*"))


def frontmatter(skill_md):
    text = skill_md.read_text(encoding="utf-8")
    assert text.startswith("---"), f"{skill_md} has no frontmatter"
    return yaml.safe_load(text.split("---", 2)[1])


def test_five_stage_skills_found():
    assert len(STAGES) == 5


@pytest.mark.parametrize("stage", STAGES, ids=lambda p: p.name)
def test_stage_skill_is_internal_and_otherwise_valid(stage):
    fm = frontmatter(stage / "SKILL.md")
    assert fm["metadata"]["internal"] is True
    assert fm["name"].strip() and fm["description"].strip()
    assert fm["disable-model-invocation"] is True


def test_contributor_skill_makes_bootstrap_its_first_step():
    body = (SKILLS / "heritagegraph-contribute" / "SKILL.md").read_text(encoding="utf-8")
    assert "scripts/bootstrap.py" in body
    assert body.index("scripts/bootstrap.py") < body.index("**Check Readiness")
    assert "VERSION" in body and "stage skills" in body.lower()


def test_contributor_skill_is_public():
    fm = frontmatter(SKILLS / "heritagegraph-contribute" / "SKILL.md")
    assert fm["name"] == "heritagegraph-contribute"
    assert fm["description"].strip()
    assert not (fm.get("metadata") or {}).get("internal")
