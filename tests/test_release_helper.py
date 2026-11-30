"""Release helper (scripts/release.py): sets the VERSION marker, commits and tags."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release", ROOT / "scripts" / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

MARKER = Path("skills/heritagegraph-contribute/VERSION")


def git(repo, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=repo, check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "t")  # runners have no global identity
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "tag.gpgsign", "false")
    git(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / MARKER).parent.mkdir(parents=True)
    (tmp_path / MARKER).write_bytes(b"main\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "init")
    return tmp_path


@pytest.mark.parametrize("tag", ["1.2.3", "v1.2", "vx.y.z", "v1.2.3 ", "main"])
def test_bad_tag_format_refused(repo, tag):
    with pytest.raises(release.ReleaseError, match="tag"):
        release.cut_release(tag, repo)
    assert git(repo, "tag") == ""


def test_dirty_tree_refused(repo):
    (repo / "stray.txt").write_text("x")
    with pytest.raises(release.ReleaseError, match="clean|dirty|uncommitted"):
        release.cut_release("v1.0.0", repo)
    assert git(repo, "tag") == ""


def test_existing_tag_refused(repo):
    git(repo, "tag", "v1.0.0")
    with pytest.raises(release.ReleaseError, match="exists"):
        release.cut_release("v1.0.0", repo)
    assert (repo / MARKER).read_bytes() == b"main\n"


def test_success_tags_a_commit_off_the_branch_and_leaves_branch_untouched(repo):
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    before = git(repo, "rev-parse", "HEAD")
    release.cut_release("v1.2.3", repo)
    # the working branch, HEAD and working tree are exactly as they were
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == branch
    assert git(repo, "rev-parse", "HEAD") == before
    assert git(repo, "rev-parse", branch) == before
    assert git(repo, "show", f"{branch}:{MARKER.as_posix()}") == "main"
    assert (repo / MARKER).read_bytes() == b"main\n"
    assert git(repo, "status", "--porcelain") == ""
    # the tag points at a release commit whose parent is the original tip
    assert git(repo, "tag") == "v1.2.3"
    assert git(repo, "show", "v1.2.3:" + MARKER.as_posix()) == "v1.2.3"
    assert git(repo, "rev-parse", "v1.2.3^{commit}~1") == before
    assert git(repo, "branch", "--list") .replace("*", "").split() == [branch]  # no stray branch


def test_release_works_from_a_detached_head(repo):
    head = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "--detach")
    release.cut_release("v1.2.3", repo)
    assert git(repo, "rev-parse", "HEAD") == head
    assert git(repo, "show", "v1.2.3:" + MARKER.as_posix()) == "v1.2.3"


def test_instructions_push_only_the_tag():
    assert "git push origin HEAD" not in release.__doc__
    assert "git push origin v1.2.3" in release.NEXT_STEPS.format(tag="v1.2.3")
    assert "HEAD" not in release.NEXT_STEPS.format(tag="v1.2.3")


def test_prerelease_tag_accepted(repo):
    release.cut_release("v1.2.3-rc.1", repo)
    assert git(repo, "tag") == "v1.2.3-rc.1"


def test_marker_already_equal_still_tags(repo):
    (repo / MARKER).write_bytes(b"v2.0.0\n")
    git(repo, "commit", "-qam", "marker")
    head = git(repo, "rev-parse", "HEAD")
    release.cut_release("v2.0.0", repo)
    assert git(repo, "rev-parse", "v2.0.0^{commit}") == head
