"""Split file format and the test-split lock (#74)."""
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from eval.splits import SplitError, select_split  # noqa: E402

TINY = REPO_ROOT / "eval" / "fixtures" / "tiny_benchmark"


def test_dev_is_selectable_and_test_is_locked():
    assert select_split(TINY, "dev") == ["doc-001", "doc-002"]
    with pytest.raises(SplitError, match="--lock-test"):
        select_split(TINY, "test")
    assert select_split(TINY, "test", lock_test=True) == ["doc-003"]


def test_overlap_unknown_doc_and_missing_file_rejected(tmp_path):
    (tmp_path / "d1").mkdir()
    (tmp_path / "d1" / "gold.json").write_text("{}")
    with pytest.raises(SplitError, match="splits.json"):
        select_split(tmp_path, "dev")
    (tmp_path / "splits.json").write_text(json.dumps({"dev": ["d1"], "test": ["d1", "nope"]}))
    with pytest.raises(SplitError) as e:
        select_split(tmp_path, "dev")
    assert "both dev and test" in str(e.value) and "'nope'" in str(e.value)
