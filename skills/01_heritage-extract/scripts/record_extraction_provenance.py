#!/usr/bin/env python3
"""Record Stage 1 provenance (model, agent, skill/prompt hashes, sampling, tokens) in the Run Manifest.

Call this after writing 01_extracted.json. Every field except --run-dir is optional;
omitted fields are recorded as absent (null). Changing the record marks later stages stale.
"""
import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "skills" / "common"))

from run_workspace import RunWorkspace, compute_sha256  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--model-id")
    ap.add_argument("--model-version")
    ap.add_argument("--agent")
    ap.add_argument("--harness")
    ap.add_argument("--skill-file", help="Skill file whose SHA-256 is recorded (e.g. SKILL.md)")
    ap.add_argument("--skill-sha256")
    ap.add_argument("--prompt-file", help="File holding the prompt; its SHA-256 is recorded")
    ap.add_argument("--prompt-sha256")
    ap.add_argument("--temperature", type=float)
    ap.add_argument("--top-p", type=float)
    ap.add_argument("--max-tokens", type=int)
    ap.add_argument("--input-tokens", type=int)
    ap.add_argument("--output-tokens", type=int)
    ap.add_argument("--started-at")
    ap.add_argument("--finished-at")
    a = ap.parse_args(argv)

    for flag in ("skill_file", "prompt_file"):
        f = getattr(a, flag)
        if f and not Path(f).is_file():
            print(f"Error: --{flag.replace('_', '-')} not found: {f}", file=sys.stderr)
            return 1

    ws = RunWorkspace.find(a.run_dir)
    ws.record_extraction_provenance({
        "model_id": a.model_id,
        "model_version": a.model_version,
        "agent": a.agent,
        "harness": a.harness,
        "skill_sha256": compute_sha256(a.skill_file) if a.skill_file else a.skill_sha256,
        "prompt_sha256": compute_sha256(a.prompt_file) if a.prompt_file else a.prompt_sha256,
        "sampling": {"temperature": a.temperature, "top_p": a.top_p, "max_tokens": a.max_tokens},
        "tokens": {"input": a.input_tokens, "output": a.output_tokens},
        "started_at": a.started_at,
        "finished_at": a.finished_at,
    })
    print(f"Recorded Stage 1 provenance in {ws.manifest_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
