"""MRC-60: observe the Git data each deletion step would destroy, including the act window."""
from pathlib import Path

import pytest

from wta import plan
from .gitworld import W, act, announce, assert_refused, g, ids, scratch_env  # noqa: F401
from .test_only_here import clone, commit_file, hook, item_at


@pytest.fixture()
def w(tmp_path: Path) -> W:
    return W(tmp_path / "world")


def test_release_after_remove_includes_the_deleted_branch_reflog(w, monkeypatch):
    """R2I-E5: even after HEAD is gone, the branch still holds a local commit."""
    w.add("A")
    w.add("B")
    tree = w.checkout("A")
    lost = w.commit("A")
    g(tree, "reset", "--hard", "HEAD~1")
    rm = ["remove", "--checkout", str(tree)]
    assert act(rm, announce(rm))["outcome"] == "ok"
    release = ["release", "--store", str(w.store), "--home-id", "A"]
    ann = announce(release)
    branch, = ann["result"]["delete"]["branches"]
    assert branch["only_here"] == [lost]
    assert lost[:12] in ann["result"]["text"]

    def new_reflog(step):
        if step["op"] == "branch":
            w.advance(branch["ref"])
            g(w.store, "update-ref", branch["ref"], branch["sha"])

    hook(monkeypatch, new_reflog)
    assert "WTA-STEP-FAILED" in ids(act(release, ann))
    assert g(w.store, "rev-parse", branch["ref"]) == branch["sha"]


def _stage(repo, content):
    path = repo / "README.md"
    path.write_text(content)
    g(repo, "add", path.name)
    path.write_text("same working file\n")


@pytest.mark.parametrize("nested", [False, True])
def test_store_users_staged_content_is_described_and_rechecked(w, monkeypatch, nested):
    """R2I-E9: the linked index goes with the common gitdir, even outside the removed tree."""
    main = clone(w, w.tmp / "main")
    repo = clone(w, main / "dep") if nested else main
    user = w.tmp / "user"
    g(repo, "worktree", "add", "-qb", "linked", str(user))
    _stage(user, "staged one")
    argv = ["remove", "--checkout", str(main)]
    ann = announce(argv)
    store = item_at(ann, repo) if nested else ann["result"]["store_states"][0]
    u, = store["users"]
    assert u["changes"] == u["staged"] == 1 and u["index"]
    assert "1 staged" in ann["result"]["text"]
    _stage(user, "staged two")
    assert_refused(act(argv, ann), "WTA-PLAN-CHANGED")
    new = announce(argv)
    hook(monkeypatch, lambda step: _stage(user, "late") if step["op"] == "store" else None)
    assert "WTA-STEP-FAILED" in ids(act(argv, new))
    assert g(user, "show", ":README.md") == "late"


def test_missing_store_user_keeps_an_index(w):
    main = clone(w, w.tmp / "main")
    user = w.tmp / "user"
    g(main, "worktree", "add", "-qb", "linked", str(user))
    _stage(user, "staged only")
    user.rename(w.tmp / "moved")
    ann = announce(["remove", "--checkout", str(main)])
    u, = ann["result"]["store_states"][0]["users"]
    assert u["state"] == "missing" and u["staged"] == 1 and u["index"]


def test_directory_removal_detects_a_late_index_only_change(w, monkeypatch):
    """R2I-E4: the branch was removed already. Compare against the announced tip."""
    w.add("A")
    tree = w.checkout("A")
    (tree / "README.md").write_text("same working file\n")
    argv = ["close-out", "--worktree", str(tree)]
    ann = announce(argv)
    hook(monkeypatch, lambda step: _stage(tree, "late") if step["op"] == "worktree" else None)
    assert "WTA-STEP-FAILED" in ids(act(argv, ann))
    assert g(tree, "show", ":README.md") == "late"


def test_nested_history_beyond_display_cap_changes_the_plan(w, monkeypatch):
    """R2I-E1: no count or tip changes and no change to the displayed prefix."""
    monkeypatch.setattr(plan, "ONLY_HERE_MAX", 1)
    main = clone(w, w.tmp / "main")
    repo = clone(w, main / "nested")
    tip = commit_file(repo, "visible")
    base = g(repo, "rev-parse", "origin/main")
    g(repo, "branch", "x", base)
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2000-01-01T00:00:00Z")

    def swap(label):
        value = g(repo, "commit-tree", "HEAD^{tree}", "-p", base, "-m", label)
        g(repo, "update-ref", "refs/heads/x", value)
        g(repo, "update-ref", "refs/heads/x", base)

    swap("old")
    argv = ["remove", "--checkout", str(main)]
    ann = announce(argv)
    g(repo, "reflog", "expire", "--expire=now", "refs/heads/x")
    swap("new")
    for proposal in (ann, announce(argv)):
        item = item_at(proposal, repo)
        assert item["only_here"] == [tip] and item["only_here_count"] == 2
    assert_refused(act(argv, ann), "WTA-PLAN-CHANGED")
    assert repo.exists()


def test_grafts_and_unconfigured_tracking_refs_cannot_hide_commits(w):
    """R2I-E2/E3: use real parentage, with local evidence from configured remotes only."""
    repo = clone(w, w.tmp / "main")
    first = commit_file(repo, "first")
    tip = commit_file(repo, "second")
    g(repo, "reflog", "expire", "--expire=now", "--all")
    (repo / ".git/info/grafts").write_text(f"{tip} {g(repo, 'rev-parse', 'origin/main')}\n")
    g(repo, "update-ref", "refs/remotes/unknown/main", tip)
    argv = ["remove", "--checkout", str(repo)]
    assert set(announce(argv)["result"]["store_states"][0]["only_here"]) == {first, tip}
    g(repo, "remote", "add", "unknown", str(w.remote))
    assert announce(argv)["result"]["store_states"][0]["only_here"] == []
