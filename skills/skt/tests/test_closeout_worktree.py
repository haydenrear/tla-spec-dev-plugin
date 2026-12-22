"""MRC-55 (skill-manager#564; owner Q6, step-2f review): a ticket's close-out plan ends with the
home close-out and the worktree close-out.

The ticket or close-out agent REHEARSES them: the home close-out's verdict (it only reads) and
wta's announcement, never ``--yes``. The plan carries the announced set, its digest and any
refusal verbatim; a refusal is a blocker. Only the epic agent APPLIES: apply re-announces as a
fingerprint, runs the home close-out, then confirms with exactly ``--yes --plan <announced
digest>``. WTA-PLAN-CHANGED stops it and deletes nothing.

Scratch repositories and homes under tmp_path; the real bundled wta (``SKT_WTA``); a fake
``skill-manager`` on PATH that records its calls (the home close-out is the Java CLI's).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from test_closeout import _git, _plan, _start, fixture  # noqa: F401 -- fixture is used by name
from test_wta_trust import REAL, needs_real

from skt import cli, closeout  # noqa: E402

pytestmark = needs_real

FAKE_SM = r'''#!{python}
"""A skill-manager whose `home close-out` records its argv, exits as told, and can land a commit."""
import json, subprocess, sys
from pathlib import Path
d = Path({state!r})
with (d / "sm-calls").open("a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
n = len((d / "sm-calls").read_text().splitlines())
hook = d / f"hook-{{n}}"   # another process acting meanwhile, on call n
if hook.is_file():
    subprocess.run(["/bin/sh", str(hook)], check=True)
arm = d / "sm-commit-after"
if arm.is_file():
    left = int(arm.read_text()) - 1
    arm.write_text(str(left))
    if left == 0:
        wt = Path({wt!r})
        (wt / "specs" / "results").mkdir(parents=True, exist_ok=True)
        (wt / "specs" / "results" / "late.md").write_text("late\n")
        for args in (["add", "specs/results/late.md"], ["commit", "-qm", "late"]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=wt, check=True)
if (d / "preview-at").is_file() and int((d / "preview-at").read_text()) == n:
    print(json.dumps({{"wta": 1, "outcome": "announced", "exit_code": 0}}))
    sys.exit(0)
code = int((d / "sm-exit").read_text()) if (d / "sm-exit").is_file() else 0
if (d / "sm-fail-at").is_file() and int((d / "sm-fail-at").read_text()) == n:
    code = 1
print(json.dumps({{"safe": code == 0, "blockers": [] if code == 0 else ["unit u1: edited, not synced"]}}))
if code:
    print("home close-out: unit u1 holds edits not synced to the project home", file=sys.stderr)
sys.exit(code)
'''


@pytest.fixture
def ticket(fixture, tmp_path, monkeypatch):  # noqa: F811
    """A linked ticket worktree on ticket/x with its own home, inside a project whose home exists."""
    monkeypatch.setenv("SKT_WTA", str(REAL))
    repo = fixture["repo"]
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "ticket/x", str(wt))
    wt = wt.resolve()
    exclude = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text(exclude.read_text() + "\n.skill-manager/\n" if exclude.is_file() else ".skill-manager/\n")
    for home in (wt / ".skill-manager", repo / ".skill-manager"):
        (home / "installed").mkdir(parents=True)
        (home / "skills").mkdir()
    sm = tmp_path / "bin" / "skill-manager"
    sm.write_text(FAKE_SM.format(python=sys.executable, state=str(tmp_path), wt=str(wt)))
    sm.chmod(0o755)
    monkeypatch.chdir(wt)
    return {"repo": repo, "wt": wt, "tmp": tmp_path, "state": fixture["state"]}


def _sm_calls(t) -> list[list[str]]:
    path = t["tmp"] / "sm-calls"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


def _branch(t, name="ticket/x") -> str | None:
    done = subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/heads/{name}"], cwd=t["repo"],
                          capture_output=True, text=True)
    return done.stdout.strip() or None


def _apply(closeout_id, digest) -> int:
    return cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", digest])


def _assigned_ticket(ticket, capsys):
    state = json.loads(ticket["state"].read_text())
    state["issue_body"] = ("<!-- git-epic-workflow:assignment:start -->\n"
                           "ticket: x\n<!-- git-epic-workflow:assignment:end -->")
    ticket["state"].write_text(json.dumps(state))
    assert cli.main(["ticket", "closeout", "new", "--ticket", "x", "--issue", "9"]) == 0
    closeout_id = capsys.readouterr().out.split()[0]
    from test_closeout import _draft
    _draft(closeout_id, push=False)
    return closeout_id


def test_a_clean_worktree_plans_then_the_epic_agent_applies(ticket, capsys, monkeypatch):
    wt = ticket["wt"]
    closeout_id = _assigned_ticket(ticket, capsys)

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 0, plan["problems"]
    assert [s["id"] for s in plan["steps"]] == ["home-close-out", "worktree-close-out"]
    rehearsed = plan["rehearsal"]["steps"]["worktree-close-out"]
    digest = rehearsed["plan"]
    # The step is the announcement; the confirm is built only inside apply (R2G-C7).
    assert plan["steps"][-1]["commands"] == [["wta", "close-out", "--worktree", str(wt)]]
    assert plan["steps"][-1]["wta_plan"] == digest
    assert [Path(w["path"]).resolve() for w in rehearsed["announced"]["worktrees"]] == [wt]
    assert [b["ref"] for b in rehearsed["announced"]["branches"]] == ["refs/heads/ticket/x"]
    assert rehearsed["warning"].startswith("This will permanently delete")
    assert digest in out and "--yes" not in out and "never applies it" in out
    assert wt.is_dir() and _branch(ticket)

    monkeypatch.chdir(ticket["repo"])   # the epic agent applies from the main working tree
    assert _apply(closeout_id, plan["digest"]) == 0, capsys.readouterr()

    assert not wt.exists() and _branch(ticket) is None
    applied = json.loads((closeout.state_root() / closeout_id / "apply.json").read_text())
    assert applied["status"] == "applied"
    confirm = [e for e in applied["log"] if e["step"] == "worktree-close-out"]
    assert [e["argv"] for e in confirm] == [["wta", "close-out", "--worktree", str(wt), "--yes", "--plan", digest]]
    assert confirm[0]["outcome"] == "ok"
    # Rehearsal, the drift re-check, the step: the home close-out ran three times, and only read.
    home_calls = [c for c in _sm_calls(ticket) if c[:2] == ["home", "close-out"]]
    assert len(home_calls) == 3 and all("--yes" not in c for c in home_calls)


def test_rehearsal_deletes_nothing_and_never_passes_yes(ticket, capsys, monkeypatch):
    seen: list[list[str]] = []
    real = closeout._wta_answer

    def spy(argv, root):
        seen.append(list(argv))
        return real(argv, root)

    monkeypatch.setattr(closeout, "_wta_answer", spy)
    worktrees = _git(ticket["repo"], "worktree", "list", "--porcelain")
    tip = _branch(ticket)
    closeout_id = _start(capsys, push=False)

    code, _, plan = _plan(closeout_id, capsys)
    code2, _, _ = _plan(closeout_id, capsys)   # a rerun is the agent's loop: still nothing

    assert code == code2 == 0, plan["problems"]
    assert seen == [["close-out", "--worktree", str(ticket["wt"])]] * 2
    assert not any("--yes" in argv or "--plan" in argv for argv in seen)
    assert not any("--yes" in c for c in _sm_calls(ticket))
    assert ticket["wt"].is_dir() and _branch(ticket) == tip
    assert _git(ticket["repo"], "worktree", "list", "--porcelain") == worktrees
    assert not (closeout.state_root() / closeout_id / "apply.json").exists()


def test_a_nested_home_is_listed_and_goes_only_through_the_digest(ticket, capsys, monkeypatch):
    """MRC-56 retired WTA-HOME-NESTED (it was a blocker here under MRC-55): the nested home is
    listed in the rehearsal, verbatim, and apply's confirm of that digest deletes it."""
    nested = ticket["wt"] / "sub" / "child-home"
    (nested / "installed").mkdir(parents=True)
    (nested / "skills").mkdir()
    closeout_id = _start(capsys, push=False)

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 0, plan["problems"]
    rehearsed = plan["rehearsal"]["steps"]["worktree-close-out"]
    listed = [i for e in rehearsed["inside"] for i in e["items"]]
    assert any(i["kind"] == "home" and i["path"] == str(nested) for i in listed), listed
    assert f"home       {nested}" in out and "WTA-HOME-NESTED" not in out
    monkeypatch.chdir(ticket["repo"])
    assert _apply(closeout_id, plan["digest"]) == 0, capsys.readouterr()
    assert not ticket["wt"].exists() and _branch(ticket) is None


def test_a_commit_between_plan_and_apply_stops_with_plan_changed(ticket, capsys, monkeypatch):
    wt = ticket["wt"]
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    (wt / "note.txt").write_text("late\n")
    _git(wt, "add", "note.txt")
    _git(wt, "commit", "-qm", "late")
    tip = _branch(ticket)
    monkeypatch.chdir(ticket["repo"])

    assert _apply(closeout_id, plan["digest"]) == 4

    err = capsys.readouterr().err
    assert "WTA-PLAN-CHANGED" in err and "make a new plan" in err
    assert wt.is_dir() and _branch(ticket) == tip and (wt / "note.txt").is_file()
    assert json.loads((closeout.state_root() / closeout_id / "apply.json").read_text())["status"] == "refused"


def test_a_commit_landing_just_before_the_confirm_is_wtas_plan_changed(ticket, capsys, monkeypatch):
    """The race the drift check cannot see: the branch moves after it, before the confirm. The
    real wta recomputes the set under its lock and answers WTA-PLAN-CHANGED; nothing is deleted,
    and skt does not confirm the new announcement. A new plan then applies."""
    wt = ticket["wt"]
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    old = plan["rehearsal"]["steps"]["worktree-close-out"]["plan"]
    (ticket["tmp"] / "sm-commit-after").write_text("2")   # 1: the drift re-check; 2: the step itself
    monkeypatch.chdir(ticket["repo"])

    assert _apply(closeout_id, plan["digest"]) == 1

    err = capsys.readouterr().err
    assert "WTA-PLAN-CHANGED" in err and "Never re-announce" in err
    assert "--yes" not in err      # not even the catalog's remedy for a new plan (R2G-C5)
    applied = json.loads((closeout.state_root() / closeout_id / "apply.json").read_text())
    assert applied["status"] == "plan-changed" and applied["failed"]["charge"] == "plan-changed"
    assert "WTA-PLAN-CHANGED" in applied["failed"]["cases"] and applied["remaining"] == []
    confirms = [e["argv"] for e in applied["log"] if e["step"] == "worktree-close-out"]
    assert confirms == [["wta", "close-out", "--worktree", str(wt), "--yes", "--plan", old]]   # once, the old key
    assert wt.is_dir() and (wt / "specs" / "results" / "late.md").is_file()
    assert _branch(ticket) == _git(wt, "rev-parse", "HEAD")

    # Asked for a new plan: the same close-out re-plans, announces the new tip, and applies.
    code, _, again = _plan(closeout_id, capsys)
    assert code == 0, again["problems"]
    assert again["rehearsal"]["steps"]["worktree-close-out"]["plan"] != old
    assert _apply(closeout_id, again["digest"]) == 0, capsys.readouterr()
    assert not wt.exists() and _branch(ticket) is None


def test_a_home_close_out_refusal_is_a_blocker_recorded_verbatim(ticket, capsys):
    (ticket["tmp"] / "sm-exit").write_text("1")
    closeout_id = _start(capsys, push=False)

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 4
    rehearsed = plan["rehearsal"]["steps"]["home-close-out"]
    assert rehearsed["exit"] == 1 and "unit u1 holds edits" in rehearsed["refusal"]
    assert any(p.startswith("home-close-out: refused (exit 1)") for p in plan["problems"])
    assert "unit u1 holds edits" in out
    assert ticket["wt"].is_dir()


def test_a_plan_that_commits_cannot_also_close_the_worktree(ticket, capsys):
    (ticket["wt"] / "extra.txt").write_text("x\n")
    closeout_id = _start(capsys, push=False, commit_message="close outputs")

    code, _, plan = _plan(closeout_id, capsys)

    assert code == 4
    assert any("could only answer WTA-PLAN-CHANGED" in p for p in plan["problems"]), plan["problems"]


def test_teardown_and_the_worktree_close_out_are_not_both_planned(ticket, capsys):
    closeout_id = _start(capsys, push=False, teardown="x")
    code, _, plan = _plan(closeout_id, capsys)
    assert code == 4 and any(p.startswith("teardown: `skt ticket close` and the worktree close-out")
                             for p in plan["problems"])


def test_close_worktree_false_keeps_the_old_plan_and_the_gate(ticket, capsys):
    closeout_id = _start(capsys, push=False, close_worktree=False)
    code, _, plan = _plan(closeout_id, capsys)
    assert code == 0, plan["problems"]
    assert plan["steps"] == [] and [g["id"] for g in plan["gates"]] == ["home-close-out"]


def test_home_preview_blocks_rehearsal(ticket, capsys):
    (ticket["tmp"] / "preview-at").write_text("1")
    code, _, plan = _plan(_start(capsys, push=False), capsys)
    assert code == 4
    assert "home safety verdict" in plan["rehearsal"]["steps"]["home-close-out"]["refusal"]
    assert ticket["wt"].is_dir()


@pytest.mark.parametrize("call", [2, 3])
def test_home_preview_after_rehearsal_stops_apply(ticket, capsys, monkeypatch, call):
    closeout_id = _assigned_ticket(ticket, capsys)
    code, _, plan = _plan(closeout_id, capsys)
    assert code == 0
    (ticket["tmp"] / "preview-at").write_text(str(call))
    monkeypatch.chdir(ticket["repo"])
    assert _apply(closeout_id, plan["digest"]) != 0
    assert len(_sm_calls(ticket)) == call
    assert ticket["wt"].is_dir() and _branch(ticket)
