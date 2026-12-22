"""R2I-E6/7/8/10: list missing Git data honestly, bind all surviving state on retry,
and refuse unreadable metadata even when Git silently skips a reflog.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from .gitworld import W, act, announce, assert_refused, g, run, scratch_env, wta_subprocess  # noqa: F401
from .test_only_here import add_submodule, clone, item_at


@pytest.fixture()
def w(tmp_path: Path) -> W:
    world = W(tmp_path / "world")
    world.add("A")
    return world


def close(w: W) -> list[str]:
    return ["close-out", "--worktree", str(w.checkout("A"))]


def test_missing_gitlink_is_announced_and_rechecked(w: W) -> None:
    copied = w.checkout("A") / "copied"
    copied.mkdir()
    target = w.tmp / "gone" / "modules" / "lib"
    (copied / ".git").write_text(f"gitdir: {target}\n")
    ann = announce(close(w))
    assert item_at(ann, copied, "gitlink")["registration"] == "gone"
    assert "orphan" in ann["result"]["text"]
    (copied / "notes").write_text("unsaved")
    assert_refused(act(close(w), ann), "WTA-PLAN-CHANGED")
    ann = announce(close(w))
    target.parent.mkdir(parents=True)
    g(w.tmp, "init", "--bare", str(target))
    assert_refused(act(close(w), ann), "WTA-PLAN-CHANGED")
    assert copied.exists()


def test_recovering_an_orphan_keeps_its_nested_store_in_the_listing(w: W) -> None:
    copied = w.checkout("A") / "copied"
    copied.mkdir()
    (copied / ".git").write_text("gitdir: ../missing/modules/lib\n")
    bare = copied / "nested.git"
    g(w.tmp, "clone", "--bare", str(w.remote), str(bare))
    ann = announce(close(w))
    assert item_at(ann, bare, "store")["refs"]
    assert act(close(w), ann)["outcome"] == "ok"
    assert not copied.exists()


def test_malformed_gitlink_is_not_assumed_to_be_an_orphan(w: W) -> None:
    copied = w.checkout("A") / "copied"
    copied.mkdir()
    (copied / ".git").write_text("invalid gitfile\n")
    assert_refused(run(close(w)), "WTA-DIR-UNREADABLE")
    assert copied.exists()


@pytest.mark.parametrize("lost", ["objects", "submodule"])
def test_killed_partial_removal_announces_remaining_state_and_retries(w: W, lost: str) -> None:
    repo = w.checkout("A")
    nested = clone(w, repo / "vendor" / "lib")
    if lost == "submodule":
        add_submodule(w, nested)
    ann = announce(close(w))
    p = wta_subprocess([*close(w), "--yes", "--plan", ann["result"]["plan"]],
                       env={"WTA_TEST_KILL_AFTER_RENAME": "0"})
    assert p.returncode == -9, p.stdout + p.stderr
    [left] = repo.parent.glob(".repo.wta-deleting-*")
    lib = left / "vendor" / "lib"
    # Choose the exact interruption point independent of filesystem traversal order.
    shutil.rmtree(lib / ".git" / "objects" if lost == "objects" else lib / ".git")
    retry = announce(close(w))
    if lost == "objects":
        item = item_at(retry, lib, "repository")
        assert "incomplete" in item["status"] and item["remnant_digest"]
        (lib / ".git" / "new").write_text("new state")
        assert_refused(act(close(w), retry), "WTA-PLAN-CHANGED")
        assert left.exists()
        retry = announce(close(w))
    else:
        assert item_at(retry, lib / "sub", "gitlink")["registration"] == "gone"
    assert act(close(w), retry)["outcome"] == "ok"
    assert not left.exists()


def test_incomplete_live_repository_is_never_a_recovery_leftover(w: W) -> None:
    nested = clone(w, w.checkout("A") / "lib")
    shutil.rmtree(nested / ".git" / "objects")
    assert_refused(run(close(w)), "WTA-DIR-UNREADABLE")
    assert nested.exists()


@pytest.mark.parametrize("tracked", [False, True])
def test_user_wta_lock_changes_the_plan(w: W, tracked: bool) -> None:
    repo = w.checkout("A")
    lock = repo / "notes" / "wta.lock"
    lock.parent.mkdir()
    if tracked:
        lock.write_text("first")
        g(repo, "add", ".")
        g(repo, "commit", "-qm", "user file")
    ann = announce(close(w))
    lock.write_text("my notes")
    assert_refused(act(close(w), ann), "WTA-PLAN-CHANGED")
    assert lock.read_text() == "my notes"


def test_nested_store_lock_is_literal_and_only_excludes_the_new_lock(w: W) -> None:
    repo = w.checkout("A")
    bare = repo / "store[1].git"
    g(w.tmp, "clone", "--bare", str(w.remote), str(bare))
    ann = announce(close(w))
    assert act(close(w), ann)["outcome"] == "ok"
    assert not repo.exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read mode-000 files")
@pytest.mark.parametrize("branch_only", [False, True])
def test_unreadable_reflog_refuses_even_if_git_silently_skips_it(w: W, branch_only: bool) -> None:
    if branch_only:
        w.add("B")
        sha = w.commit("A")
        g(w.checkout("A"), "reset", "--hard", "HEAD~1")
        remove = ["remove", "--checkout", str(w.checkout("A"))]
        assert act(remove, announce(remove))["outcome"] == "ok"
        argv = ["release", "--store", str(w.store), "--home-id", "A"]
        log = w.store / "logs" / "refs" / "heads" / "home" / "A" / "main"
    else:
        argv = close(w)
        nested = clone(w, w.checkout("A") / "nested")
        g(nested, "commit", "--allow-empty", "-qm", "X")
        sha = g(nested, "rev-parse", "HEAD")
        g(nested, "reset", "--hard", "HEAD~1")
        log = nested / ".git" / "logs" / "HEAD"
    assert sha in log.read_text()
    log.chmod(0)
    try:
        doc = run(argv)
        assert_refused(doc, "WTA-DIR-UNREADABLE")
        assert str(log.resolve()) in [case["subject"] for case in doc["cases"]]
    finally:
        log.chmod(0o600)
    assert sha in str(announce(argv)["result"])


@pytest.mark.parametrize("verb", ["remove", "release"])
def test_interrupted_root_rechecks_remaining_bytes(w, verb):
    repo = clone(w, w.tmp / "main") if verb == "remove" else w.checkout("A")
    args = [verb, "--checkout", str(repo)]
    plan = announce(args)
    killed = wta_subprocess([*args, "--yes", "--plan", plan["result"]["plan"]],
                            env={"WTA_TEST_KILL_AFTER_RENAME": "0"})
    assert killed.returncode == -9
    remaining = repo if repo.exists() else next(repo.parent.glob(f".{repo.name}.wta-deleting-*"))
    retry = announce(args)
    (remaining / "new").write_text("created after retry")
    assert_refused(act(args, retry), "WTA-PLAN-CHANGED")
    assert (remaining / "new").read_text() == "created after retry"
    assert act(args, announce(args))["outcome"] == "ok"
    assert not remaining.exists()
