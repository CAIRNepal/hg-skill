"""B1 baseline: B0 + mirror candidates + SHACL repair loop (issue #72). Seam: generate_b1 / run_b1.
The LLM is a scripted stub; no network."""
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from eval.baseline_b1 import generate_b1, run_b1  # noqa: E402
from hg.cli import main  # noqa: E402
from hg.mirror import OxigraphMirror  # noqa: E402

FIXTURE = REPO_ROOT / "eval" / "fixtures" / "tiny_benchmark"
PFX = ("@prefix heritageGraph: <https://w3id.org/heritagegraph/> .\n@prefix crm: <http://www.cidoc-crm.org/cidoc-crm/> .\n"
       "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n")
GOOD = PFX + ('heritageGraph:place-patan a crm:E53_Place ; rdfs:label "Patan" .\n'
              'heritageGraph:struct-km a heritageGraph:ArchitecturalStructure ; rdfs:label "Krishna Mandir" ;\n'
              '    crm:P55_has_current_location heritageGraph:place-patan .\n')
BAD = PFX + "heritageGraph:struct-km a heritageGraph:ArchitecturalStructure .\n"   # no label
BROKEN = PFX + "heritageGraph:x a ;;; .\n"
NT = ('<https://w3id.org/heritagegraph/place-patan-mirror> '
      '<http://www.w3.org/2000/01/rdf-schema#label> "Patan" .\n')
DOC = "Krishna Mandir is a stone temple in Patan Durbar Square, Patan."


class Scripted:
    model_id = "stub-b1"
    settings = {"temperature": 0.0}

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def complete(self, prompt):
        self.prompts.append(prompt)
        return self.replies[min(len(self.prompts), len(self.replies)) - 1]


def mirror(tmp_path):
    p = tmp_path / "m.nt"
    p.write_text(NT, encoding="utf-8")
    return OxigraphMirror(p)


def test_stops_early_on_conformant_draft(tmp_path):
    llm = Scripted(GOOD)
    res = generate_b1(DOC, llm, mirror=mirror(tmp_path))
    md = res.metadata
    assert len(llm.prompts) == 1
    assert md["condition"] == "B1" and md["attempts"] == 1 and md["max_rounds"] == 3
    assert md["rounds"][0]["conforms"] is True and md["stopped"] == "conformant"
    assert md["model_id"] == "stub-b1" and len(md["rounds"][0]["prompt_sha256"]) == 64
    assert len(md["card_sha256"]) == 64 and len(md["rounds"][0]["draft_sha256"]) == 64


def test_candidates_and_violations_appear_in_prompts_and_repair_succeeds(tmp_path):
    llm = Scripted(BAD, GOOD)
    res = generate_b1(DOC, llm, mirror=mirror(tmp_path))
    assert "place-patan-mirror" in llm.prompts[0]          # top-k mirror candidate for "Patan"
    assert "place-patan-mirror" in llm.prompts[1]
    assert BAD.strip() in llm.prompts[1]                    # previous draft
    assert "label" in llm.prompts[1].lower() and "violation" in llm.prompts[1].lower()
    assert [r["conforms"] for r in res.metadata["rounds"]] == [False, True]
    assert res.metadata["attempts"] == 2 and res.turtle.strip() == GOOD.strip()


def test_loop_stops_at_k_and_handles_unparseable_draft(tmp_path):
    llm = Scripted(BROKEN, BAD)
    res = generate_b1(DOC, llm, mirror=mirror(tmp_path), max_rounds=2)
    assert len(llm.prompts) == 3                            # initial draft + 2 repair rounds
    assert res.metadata["attempts"] == 3 and res.metadata["stopped"] == "max_rounds"
    assert not any(r["conforms"] for r in res.metadata["rounds"])
    assert res.metadata["rounds"][0]["parse_error"]
    assert res.turtle.strip() == BAD.strip()


def test_no_mirror_means_no_candidate_block():
    llm = Scripted(GOOD)
    generate_b1(DOC, llm)
    assert "CANDIDATE" not in llm.prompts[0]


def test_run_b1_output_scores_end_to_end(tmp_path):
    out = tmp_path / "b1"
    run_b1(FIXTURE, out, Scripted(BAD, GOOD), mirror=mirror(tmp_path))
    for d in ("doc-001", "doc-002", "doc-003"):
        assert (out / f"{d}.ttl").is_file()
        assert json.loads((out / f"{d}.meta.json").read_text())["condition"] == "B1"
    mp = tmp_path / "m.json"
    assert main(["eval", "score", "--gold", str(FIXTURE), "--system", str(out), "--out", str(mp)]) == 0
    assert json.loads(mp.read_text())["documents"]["doc-001"]["triples"]["with_types"]["tp"] >= 2
