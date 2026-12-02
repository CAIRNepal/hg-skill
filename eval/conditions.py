"""Eval-condition API for the experiment runner (#74).

    from eval.conditions import CONDITIONS, set_condition, get_condition
    set_condition(run_dir, "A-noKG")     # records manifest["eval"]; enables eval mode
or  python -m eval.conditions --run-dir RUN --condition A-noFeedback
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

_COMMON = str(Path(__file__).resolve().parents[1] / "skills" / "common")
if _COMMON not in sys.path:
    sys.path.insert(0, _COMMON)

from eval_condition import CONDITIONS, EvalModeError, get_condition, set_condition  # noqa: E402,F401


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Select an eval condition for a run directory.")
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--condition", required=True, choices=list(CONDITIONS))
    a = ap.parse_args(argv)
    set_condition(a.run_dir, a.condition)
    print(f"Run {a.run_dir} set to eval condition {a.condition}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
