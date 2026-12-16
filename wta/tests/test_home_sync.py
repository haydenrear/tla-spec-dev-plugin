"""Sync is an operation on two independently registered worktrees, never a directory copy."""
import pytest

from .gitworld import W, assert_refused, g, run, scratch_env  # noqa: F401


@pytest.fixture()
def pair(tmp_path):
    w = W(tmp_path / "world")
    w.add("root")
    w.add("project", parent_checkout=str(w.checkout("root")))
    return w


def sync(w, *arguments):
    doc = run(["sync", "--source", str(w.checkout("project")), "--checkout", str(w.checkout("root")), *arguments])
    assert doc["outcome"] == "ok", doc
    return doc["result"]["status"]


def test_divergence_requires_merge_and_preserves_both_histories(pair):
    w = pair
    a, b = w.commit("root", "a-only"), w.commit("project", "b-only")
    root = w.checkout("root")
    assert sync(w) == "HELD_BACK"
    before = set((w.store / "objects").rglob("*"))
    assert sync(w, "--merge", "--check") == "MERGED"
    assert set((w.store / "objects").rglob("*")) == before
    assert g(root, "rev-parse", "HEAD") == a and not (root / "b-only").exists()
    assert sync(w, "--merge") == "MERGED"
    assert g(root, "rev-parse", "HEAD^1") == a and g(root, "rev-parse", "HEAD^2") == b
    assert sync(w) == "UNCHANGED"


def test_conflict_leaves_both_indexes_and_branches_clean(pair):
    w = pair
    w.commit("root", "shared")
    child = w.checkout("project")
    (child / "shared").write_text("different")
    g(child, "add", "shared")
    g(child, "commit", "-qm", "different")
    before = w.refs()
    assert sync(w, "--merge") == "CONFLICTED"
    assert w.refs() == before
    for hid in ("root", "project"):
        assert not g(w.checkout(hid), "status", "--porcelain")


@pytest.mark.parametrize("hid", ["root", "project"])
def test_dirty_either_side_holds_back_even_with_merge(pair, hid):
    w = pair
    w.commit("project")
    dirty = w.checkout(hid)
    (dirty / "dirty").write_text("staged")
    g(dirty, "add", "dirty")
    (dirty / "dirty").write_text("edited again")
    before = w.refs()
    assert sync(w, "--merge") == "HELD_BACK"
    assert w.refs() == before and g(dirty, "show", ":dirty") == "staged"


def test_cross_store_sync_is_refused(pair, tmp_path):
    w = pair
    other = W(tmp_path / "other")
    other.add("root")
    assert_refused(run(["sync", "--source", str(w.checkout("project")), "--checkout",
                        str(other.checkout("root"))]), "WTA-USAGE-INVALID")


@pytest.mark.parametrize("path", ["private", "private/local"])
@pytest.mark.parametrize("diverged", [False, True])
def test_sync_does_not_overwrite_ignored_local_data(pair, path, diverged):
    w = pair
    root = w.checkout("root")
    project = w.checkout("project")
    (w.store / "info").mkdir(exist_ok=True)
    (w.store / "info/exclude").write_text("private\n")
    for unit, text in [(root, "local only"), (project, "child")]:
        (unit / path).parent.mkdir(exist_ok=True)
        (unit / path).write_text(text)
    g(project, "add", "-f", path)
    g(project, "commit", "-qm", "tracked in child")
    if diverged:
        w.commit("root", "root-only")
    before = w.refs()
    assert sync(w, "--merge", "--check") == "HELD_BACK"
    result = run(["sync", "--source", str(project), "--checkout", str(root), "--merge"])
    assert result["outcome"] == "error" or result["result"].get("status") == "HELD_BACK", result
    assert (root / path).read_text() == "local only" and w.refs() == before
