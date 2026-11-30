"""Frontmatter lint (scripts/lint_skills.py): the install surface rules CI enforces."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("lint_skills", ROOT / "scripts" / "lint_skills.py")
lint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lint)


def make_skill(root, dirname, name="x", description="d", internal=False, raw=None):
    d = root / dirname
    d.mkdir(parents=True)
    if raw is None:
        lines = ["---"]
        if name is not None:
            lines.append(f'name: "{name}"')
        if description is not None:
            lines.append(f'description: "{description}"')
        if internal:
            lines += ["metadata:", "  internal: true"]
        lines += ["---", "", "# body"]
        raw = "\n".join(lines)
    (d / "SKILL.md").write_text(raw, encoding="utf-8")


@pytest.fixture
def good(tmp_path):
    make_skill(tmp_path, "00_stage", name="stage", internal=True)
    make_skill(tmp_path, "heritagegraph-contribute", name="heritagegraph-contribute")
    return tmp_path


def test_valid_tree_has_no_errors(good):
    assert lint.lint_skills(good) == []


@pytest.mark.parametrize("field", ["name", "description"])
def test_missing_field_fails(good, field):
    kw = {"name": "n", "description": "d", field: None}
    make_skill(good, "extra", **kw)
    errs = lint.lint_skills(good)
    assert any("extra" in e and field in e for e in errs)


@pytest.mark.parametrize("field", ["name", "description"])
def test_empty_field_fails(good, field):
    kw = {"name": "n", "description": "d", field: "  "}
    make_skill(good, "extra", **kw)
    assert any("extra" in e and field in e for e in lint.lint_skills(good))


def test_no_frontmatter_fails(good):
    make_skill(good, "extra", raw="# no frontmatter")
    assert any("extra" in e for e in lint.lint_skills(good))


def test_stage_skill_not_internal_fails(good):
    make_skill(good, "01_other", name="other", internal=False)
    assert any("01_other" in e and "internal" in e for e in lint.lint_skills(good))


def test_contributor_skill_internal_fails(tmp_path):
    make_skill(tmp_path, "heritagegraph-contribute", name="heritagegraph-contribute", internal=True)
    assert any("heritagegraph-contribute" in e and "internal" in e for e in lint.lint_skills(tmp_path))


def test_missing_contributor_skill_fails(tmp_path):
    make_skill(tmp_path, "00_stage", name="stage", internal=True)
    assert any("heritagegraph-contribute" in e for e in lint.lint_skills(tmp_path))


def test_real_repo_passes():
    assert lint.lint_skills(ROOT / "skills") == []


def test_cli_exit_codes(good):
    script = str(ROOT / "scripts" / "lint_skills.py")
    ok = subprocess.run([sys.executable, script, str(good)], capture_output=True, text=True)
    assert ok.returncode == 0
    make_skill(good, "01_bad", name="bad")
    bad = subprocess.run([sys.executable, script, str(good)], capture_output=True, text=True)
    assert bad.returncode == 1 and "01_bad" in bad.stdout + bad.stderr


# --- block scalars ------------------------------------------------------------


def _fm(*body):
    return lint.parse_frontmatter("\n".join(["---", *body, "---", "# b"]))


@pytest.mark.parametrize("ind", [">", ">-", ">+", "|", "|-", "|+"])
def test_block_scalar_value_is_the_joined_continuation_text(ind):
    fm = _fm("name: x", f"description: {ind}", "  First line", "  second: has a colon", "metadata:", "  internal: true")
    assert "First line" in fm["description"] and "second: has a colon" in fm["description"]
    assert fm["description"].strip() not in (">", "|", ">-", "|-")
    assert "second" not in fm  # no bogus key from the continuation line
    assert fm["metadata"] == {"internal": "true"}


def test_empty_folded_description_fails_lint(good):
    make_skill(good, "extra", raw="---\nname: extra\ndescription: >-\n---\n# b")
    assert any("extra" in e and "description" in e for e in lint.lint_skills(good))


def test_blank_only_folded_description_fails_lint(good):
    make_skill(good, "extra", raw="---\nname: extra\ndescription: |\n\n   \nmetadata:\n  internal: true\n---\n# b")
    assert any("extra" in e and "description" in e for e in lint.lint_skills(good))


def test_folded_description_with_colon_passes_lint(good):
    make_skill(
        good, "extra",
        raw="---\nname: extra\ndescription: >-\n  Use when: the user asks\n  for things\n---\n# b",
    )
    assert lint.lint_skills(good) == []
