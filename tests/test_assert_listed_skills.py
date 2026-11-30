"""scripts/assert_listed_skills.py parses `skills add --list` output (ANSI, box drawing)."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("assert_listed_skills", ROOT / "scripts" / "assert_listed_skills.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

SAMPLE = (
    "[?25l│\n◇  Found 1 skill\n[?25h\n│\n◇  Available Skills\n│\n"
    "│    heritagegraph-contribute\n│\n│      Transform and contribute records.\n\n"
    "│\n└  Use --skill <name> to install specific skills\n"
)


def test_extracts_names_and_ignores_descriptions():
    assert mod.listed_skills(SAMPLE) == ["heritagegraph-contribute"]


def test_strips_ansi_colours():
    colored = SAMPLE.replace("heritagegraph-contribute", "\x1b[36mheritagegraph-contribute\x1b[39m")
    assert mod.listed_skills(colored) == ["heritagegraph-contribute"]


def test_extra_skill_is_listed():
    extra = SAMPLE.replace("│\n│      Transform", "│\n│    heritage-extract\n│\n│      Transform")
    assert mod.listed_skills(extra) == ["heritagegraph-contribute", "heritage-extract"]


def test_main_exit_codes(tmp_path, monkeypatch):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(SAMPLE))
    assert mod.main(["heritagegraph-contribute"]) == 0
    monkeypatch.setattr("sys.stdin", io.StringIO(SAMPLE))
    assert mod.main(["other"]) == 1


def test_tolerates_ascii_pipes_and_different_indent_width():
    out = "Available Skills\n|  heritagegraph-contribute\n|\n|      Transform and contribute records.\n|\n"
    assert mod.listed_skills(out) == ["heritagegraph-contribute"]


def test_footer_after_the_box_is_not_a_skill():
    out = SAMPLE + "\nDone in 1s\n"
    assert mod.listed_skills(out) == ["heritagegraph-contribute"]


def test_unrecognised_output_is_reported_with_the_raw_text(capsys, monkeypatch):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO("something entirely different\n"))
    assert mod.main(["heritagegraph-contribute"]) == 1
    assert "something entirely different" in capsys.readouterr().err
