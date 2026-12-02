"""B0 baseline (LLM-direct Turtle) and the ontology card (issue #70).
Seams: build_ontology_card, generate_turtle (the seam #72 extends), run_b0 + `hg eval score` on tiny_benchmark.
The LLM is always a stub; no network.
"""
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from eval.baseline_b0 import build_ontology_card, generate_turtle, run_b0  # noqa: E402
from hg.cli import main  # noqa: E402

FIXTURE = REPO_ROOT / "eval" / "fixtures" / "tiny_benchmark"

GOOD = """@prefix heritageGraph: <https://cair-nepal.org/heritagegraph/> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
heritageGraph:place-patan a heritageGraph:Place ; rdfs:label "Patan" .
heritageGraph:struct-km a heritageGraph:ArchitecturalStructure ; rdfs:label "Krishna Mandir" ;
    heritageGraph:hasCurrentLocation heritageGraph:place-patan .
"""


class StubLLM:
    model_id = "stub-model-1"
    settings = {"temperature": 0.0, "max_tokens": 1024}

    def __init__(self, reply=GOOD):
        self.reply, self.prompts = reply, []

    def complete(self, prompt):
        self.prompts.append(prompt)
        return self.reply


def test_card_is_deterministic_and_lists_schema_terms():
    card = build_ontology_card()
    assert card == build_ontology_card()
    for term in ("ArchitecturalStructure", "has_current_location", "Extant", "ExistenceStatus",
                 "https://cair-nepal.org/heritagegraph/"):
        assert term in card


def test_generate_turtle_returns_turtle_and_metadata_and_uses_prompt_hook():
    llm = StubLLM("Here you go:\n```turtle\n" + GOOD + "```\n")
    res = generate_turtle("Krishna Mandir is in Patan.", llm,
                          prompt_builder=lambda text, card: f"CUSTOM[{text}]{card[:20]}")
    assert res.turtle.strip().startswith("@prefix") and "```" not in res.turtle
    assert llm.prompts[0].startswith("CUSTOM[Krishna Mandir is in Patan.]")
    md = res.metadata
    assert md["condition"] == "B0" and md["model_id"] == "stub-model-1"
    assert md["settings"] == {"temperature": 0.0, "max_tokens": 1024}
    assert len(md["prompt_sha256"]) == 64 and len(md["card_sha256"]) == 64


def test_run_b0_output_is_scoreable_end_to_end(tmp_path):
    out = tmp_path / "b0"
    run_b0(FIXTURE, out, StubLLM())
    for d in ("doc-001", "doc-002", "doc-003"):
        assert (out / f"{d}.ttl").is_file()
        assert json.loads((out / f"{d}.meta.json").read_text())["model_id"] == "stub-model-1"
    metrics_path = tmp_path / "m.json"
    assert main(["eval", "score", "--gold", str(FIXTURE), "--system", str(out), "--out", str(metrics_path)]) == 0
    m = json.loads(metrics_path.read_text())
    d1 = m["documents"]["doc-001"]["triples"]["with_types"]
    assert d1["tp"] >= 2   # Patan and Krishna Mandir type triples match the gold
