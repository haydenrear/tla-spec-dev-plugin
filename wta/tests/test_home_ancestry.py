"""Shared store hierarchy. All fixtures are disposable, independent homes."""
from pathlib import Path

import pytest

from wta import plan
from .gitworld import W, act, announce, assert_refused, g, run, scratch_env  # noqa: F401


@pytest.fixture()
def w(tmp_path: Path) -> W:
    world = W(tmp_path / "world")
    world.add("root")
    world.add("project", parent_checkout=str(world.checkout("root")))
    return world


def reject(*args):
    assert_refused(run([str(arg) for arg in args]), "WTA-USAGE-INVALID")


def test_parent_cannot_be_retired_by_another_selector_or_outer_directory(w):
    root = w.checkout("root")
    for verb in ("remove", "release"):
        reject(verb, "--checkout", root, "--home-id", "project")
        reject(verb, "--store", w.store, "--worktree", root, "--home-id", "project")
        reject(verb, "--checkout", root)
    for folder in (root, w.home("root"), w.tmp / "homes", w.tmp, w.store, w.store / "objects"):
        reject("close-out", "--home", folder)
    reject("close-out", "--worktree", root)
    # Even if the record disappears, its home namespace still identifies the parent.
    (w.store / "wta/homes/root.json").unlink()
    reject("release", "--checkout", root)
    reject("close-out", "--worktree", root)
    root.rename(w.tmp / "moved")
    reject("prune", "--store", w.store, "--gone", root)
    assert g(w.tmp / "moved", "branch", "--show-current") == "home/root/main"


def test_no_shared_add_can_displace_or_nest_a_home(w):
    root = w.checkout("root")
    alias = w.tmp / "alias"
    alias.symlink_to(w.home("root"))
    args = ["add", "--store", w.store, "--home-id", "new", "--parent-checkout", root]
    reject(*args, "--path", w.checkout("new"))
    for loc in (root, root.parent, root / "nested", alias / "other", w.store / "nested", w.store.parent):
        reject(*args, "--path", loc, "--home", w.home("new"))
    for folder in (w.home("root"), alias / "nested", w.tmp, w.store / "nested"):
        reject(*args, "--path", w.checkout("new"), "--home", folder)
    assert g(root, "branch", "--show-current") == "home/root/main"
    assert not w.checkout("new").exists() and "refs/heads/home/new/main" not in w.refs()
    misplaced = w.home("new") / "store.git"
    reject("add", "--store", misplaced, "--url", w.remote, "--shared", "--home-id", "new",
           "--home", w.home("new"), "--path", w.checkout("new"))
    assert not misplaced.exists()


def test_swapped_same_store_gitfile_is_not_a_parent(w):
    root = w.checkout("root")
    (root / ".git").write_text((w.checkout("project") / ".git").read_text())
    reject("add", "--store", w.store, "--home-id", "new", "--path", w.checkout("new"),
           "--home", w.home("new"), "--parent-checkout", root)
    reject("reparent", "--checkout", w.checkout("project"), "--parent-checkout", root)


def test_reparent_and_resume_interrupted_shared_release(w, monkeypatch):
    root, project, ticket = (w.checkout(h) for h in ("root", "project", "ticket"))
    base = w.commit("project")
    w.add("ticket", parent_checkout=str(project))
    assert g(ticket, "rev-parse", "HEAD") == base
    tip = w.commit("ticket", "ticket.txt")
    reject("reparent", "--checkout", project, "--parent-checkout", ticket)
    result = run(["reparent", "--checkout", str(ticket), "--parent-checkout", str(root)])
    assert result["outcome"] == "ok" and result["result"]["base"] == base
    argv = ["release", "--store", str(w.store), "--home-id", "project"]

    def interrupt(index, step):
        if step["op"] == "worktree":
            raise InterruptedError("after record removal")

    with monkeypatch.context() as patch:
        patch.setattr(plan, "_before_step", interrupt)
        assert act(argv, announce(argv))["outcome"] == "error"
    assert project.exists()
    assert act(argv, announce(argv))["outcome"] == "ok"
    assert not project.exists() and g(ticket, "rev-parse", "HEAD") == tip
    reject("release", "--checkout", root)
    for path in (ticket, root):
        argv = ["release", "--checkout", str(path)]
        assert act(argv, announce(argv))["outcome"] == "ok"
    assert w.store.is_dir() and not run(["list", "--store", str(w.store)])["result"]["records"]


@pytest.mark.parametrize("case", ["occupied", "nested", "identity"])
def test_shared_add_respects_other_stores(w, case):
    root = w.checkout("root")
    marker = w.home("root") / ".wta-home.json"
    before = marker.read_bytes()
    path = {"occupied": root, "nested": root / "nested", "identity": root.parent / "other"}[case]
    reject("add", "--shared", "--store", w.tmp / "other.git", "--url", w.remote,
           "--home-id", "wrong" if case == "identity" else "root", "--home", w.home("root"), "--path", path)
    assert marker.read_bytes() == before
    assert Path(g(root, "rev-parse", "--git-common-dir")).samefile(w.store)


def test_shared_close_out_cannot_strip_a_sibling_record(w):
    w.add("sibling", parent_checkout=str(w.checkout("root")))
    w.branch("sibling", "saved")
    reject("close-out", "--home", w.home("project"), "--home-id", "sibling")
    assert (w.store / "wta/homes/sibling.json").exists()
