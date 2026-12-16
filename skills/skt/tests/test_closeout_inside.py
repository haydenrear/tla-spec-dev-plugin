"""MRC-57 item (9), reconciled with MRC-56 (skill-manager#568/#571): wta lists everything inside a
directory it deletes (``result.inside``), and skt renders it: in the close-out plan's rehearsal
(verbatim, for the epic agent to read before applying), the passthrough and ``skt status``.

Real engine (``SKT_WTA``), scratch repositories and homes; the fake ``skill-manager`` of the
``ticket`` fixture stands in for the home close-out.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from test_closeout import _git, _plan, _start, fixture  # noqa: F401
from test_closeout_worktree import _apply, _branch, ticket  # noqa: F401
from test_wta_trust import needs_real

from skt import closeout, wta  # noqa: E402

pytestmark = needs_real


def _applied(closeout_id) -> dict:
    return json.loads((closeout.state_root() / closeout_id / "apply.json").read_text())


def _listed(plan) -> list[dict]:
    return [i for e in plan["rehearsal"]["steps"]["worktree-close-out"]["inside"] for i in e["items"]]


def _unit_checkout(t) -> Path:
    """A unit checkout inside the ticket worktree's own home, with an unpushed commit and an
    uncommitted change: the plugin-checkout-in-every-ticket-home layout (R2G-E1/C2)."""
    origin = t["tmp"] / "unit-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    unit = t["wt"] / ".skill-manager" / "plugins" / "unit"
    subprocess.run(["git", "clone", "-q", str(origin), str(unit)], check=True, capture_output=True)
    (unit / "SKILL.md").write_text("v1\n")
    _git(unit, "add", "SKILL.md")
    _git(unit, "commit", "-qm", "v1")
    _git(unit, "push", "-q", "-u", "origin", "HEAD")
    (unit / "SKILL.md").write_text("v2\n")
    _git(unit, "commit", "-qam", "v2, not pushed")
    (unit / "SKILL.md").write_text("v3, not committed\n")
    return unit


def test_the_rehearsal_lists_a_unit_checkout_in_the_worktrees_own_home_with_its_state(ticket, capsys, monkeypatch):
    unit = _unit_checkout(ticket)
    closeout_id = _start(capsys, push=False)

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 0, plan["problems"]
    item = next(i for i in _listed(plan) if i["path"] == str(unit))
    assert item["kind"] == "repository" and item["unpushed"] == 1 and item["changes"] == 1, item
    assert f"repository {unit}" in out
    assert "1 UNCOMMITTED change(s)" in out and "1 UNPUSHED commit(s)" in out
    assert "!! 1 item(s) inside hold uncommitted or unpushed work" in out
    assert "--yes" not in out
    assert any(i["kind"] == "home" and i["path"] == str(ticket["wt"] / ".skill-manager") for i in _listed(plan))

    monkeypatch.chdir(ticket["repo"])
    assert _apply(closeout_id, plan["digest"]) == 0, capsys.readouterr()
    digest = plan["steps"][-1]["wta_plan"]
    confirms = [e["argv"] for e in _applied(closeout_id)["log"] if e["step"] == "worktree-close-out"]
    assert confirms == [["wta", "close-out", "--worktree", str(ticket["wt"]), "--yes", "--plan", digest]]
    assert not unit.exists() and not ticket["wt"].exists()


def test_a_change_inside_the_unit_after_the_plan_stops_apply_and_deletes_nothing(ticket, capsys, monkeypatch):
    unit = _unit_checkout(ticket)
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    _git(unit, "commit", "-qam", "v3, committed after the plan")
    monkeypatch.chdir(ticket["repo"])

    assert _apply(closeout_id, plan["digest"]) == 4

    assert "WTA-PLAN-CHANGED" in capsys.readouterr().err
    assert unit.is_dir() and _git(unit, "log", "-1", "--format=%s") == "v3, committed after the plan"


def test_a_nested_home_appearing_after_the_plan_is_plan_changed(ticket, capsys, monkeypatch):
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    late = ticket["wt"] / "late-home"
    (late / "installed").mkdir(parents=True)
    (late / "skills").mkdir()
    monkeypatch.chdir(ticket["repo"])

    assert _apply(closeout_id, plan["digest"]) == 4

    err = capsys.readouterr().err
    assert "WTA-PLAN-CHANGED" in err and "--yes" not in err
    assert late.is_dir() and ticket["wt"].is_dir() and _branch(ticket)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any directory")
def test_an_unreadable_directory_blocks_the_plan_with_dir_unreadable(ticket, capsys):
    locked = ticket["wt"] / "build" / "locked"
    locked.mkdir(parents=True)
    (locked / "f").write_text("x\n")
    locked.chmod(0)
    try:
        closeout_id = _start(capsys, push=False)
        code, out, plan = _plan(closeout_id, capsys)
    finally:
        locked.chmod(0o755)
    assert code == 4 and plan["status"] == "blocked"
    rehearsed = plan["rehearsal"]["steps"]["worktree-close-out"]
    assert "WTA-DIR-UNREADABLE" in rehearsed["cases"]
    assert any(p.startswith("worktree-close-out: wta refused (WTA-DIR-UNREADABLE)") for p in plan["problems"])
    assert str(locked) in out and "--yes" not in out


def test_a_store_inside_with_an_outside_user_lists_that_user(ticket, capsys):
    store = ticket["wt"] / "build" / "s.git"
    store.parent.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(store)], check=True)
    seed = ticket["tmp"] / "seed"
    subprocess.run(["git", "clone", "-q", str(store), str(seed)], check=True, capture_output=True)
    (seed / "a").write_text("a\n")
    _git(seed, "add", "a")
    _git(seed, "commit", "-qm", "a")
    _git(seed, "push", "-q", "origin", "HEAD:main")
    outside = ticket["tmp"] / "outside"
    _git(store, "worktree", "add", "-q", "-b", "side", str(outside), "main")
    closeout_id = _start(capsys, push=False)

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 0, plan["problems"]
    item = next(i for i in _listed(plan) if i["path"] == str(store))
    assert item["kind"] == "store" and [u["path"] for u in item["users"]] == [str(outside.resolve())], item
    assert "USED BY 1 worktree(s) OUTSIDE" in out and f"outside user: {outside.resolve()}" in out


# ---- the strict reader ---------------------------------------------------------------------------

def _ann(inside) -> dict:
    result = {"plan": "d", "delete": {k: [] for k in wta.DELETE_KINDS}, "warning": "w",
              "information": {"worktrees": []}, "notes": ["deleted with /x: home /x/h, found by layout"]}
    if inside is not ...:
        result["inside"] = inside
    return result


@pytest.mark.parametrize("bad, why", [
    (None, "null"), ({}, "dict"), ([{"items": []}], "directory"), ([{"directory": "/x"}], "items list"),
    ([{"directory": "/x", "items": [{"kind": "symlink", "path": "/x/l"}]}], "kind skt does not know"),
    ([{"directory": "/x", "items": [{"kind": "home"}]}], "path"),
    ([{"directory": "/x", "items": [{"path": "/x/h"}]}], "kind skt does not know"),
    ([{"directory": "/x", "items": [{"kind": "repository", "path": "/x/r", "changes": "2"}]}], "not a number"),
    ([{"directory": "/x", "items": [{"kind": "store", "path": "/x/s", "refs": {}, "users": [{"id": "u"}]}]}], "its path"),
])
def test_inside_is_read_strictly(bad, why):
    with pytest.raises(wta._Unreadable, match=why):
        wta.announcement_of(_ann(bad), required=True)


def test_absent_inside_is_not_listed_and_empty_inside_says_so():
    assert wta.announcement_of(_ann(...), required=True)["inside"] is None
    lines = wta.announcement_lines("close-out", wta.announcement_of(_ann(...), required=True), "c")
    assert any(l.startswith("  note      deleted with /x") for l in lines)      # an old engine's notes stay
    ann = wta.announcement_of(_ann([{"directory": "/x", "items": []}]), required=True)
    lines = wta.announcement_lines("close-out", ann, "c")
    assert "  inside    /x: no git entry or home inside" in lines
    assert not any(l.startswith("  note      deleted with") for l in lines)
