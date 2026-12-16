"""MRC-59 (skill-manager#573): the step-2h review's client findings, skt's half.

Each test is one of ``results/epic-monorepo-cache/review/step-2h/repros/clients/R2H-C*.sh`` in
skill-manager, and fails on plugin 17c16f74:

* R2H-C1 -- a unit repository inside the ticket worktree's home holds a local-only branch and a
  stash. wta lists both in ``refs``; skt judged HEAD only and printed "clean, nothing unpushed".
  Any local ref no remote-tracking ref contains is now an alarm, each named.
* R2H-C3 -- ``skt status`` cut deletion rows at 6, hiding an alarmed row, then said "nothing
  uncommitted and nothing unpushed". An alarmed row is never cut, and that line is never said
  beside one.
* R2H-C4 -- the docs promised "anything that changes inside is WTA-PLAN-CHANGED". They now say
  what it covers: git's view (tracked changes and the untracked files git reports), not ignored
  files.
* R2H-C5 -- the 6000-character output cap could cut a second home close-out blocker out of the
  plan. Every blocker is named, read from the JSON before the cap.
* R2H-C6 -- a state kind without ``status`` passed and lost its alarms; ``refs: []``/``0`` read
  as "none". Both are SKM-WTA-DISAGREES now (the Java reader agrees: WtaR2hTest).
* R2H-C7 -- the rehearsal printed a runnable apply line, and apply run from the ticket worktree
  deleted it. An epic ticket's rehearsal names the digest only, and apply refuses from inside the
  worktree it closes.
* R2H-C8 -- an ordinary ticket's plan said "only the epic agent applies". The role line is the
  epic ticket's only; SKILL.md documents the ordinary two-plan flow.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from test_closeout import _git, _plan, _start, fixture  # noqa: F401
from test_closeout_worktree import _apply, _assigned_ticket, _branch, ticket  # noqa: F401
from test_wta_meaning import _announcement
from test_wta_trust import _print, _project, _status_text, _worktrees_lines, needs_real

from skt import closeout, wta  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[3]
REFS = PLUGIN / "skills" / "skt" / "references"


def _listed(plan) -> list[dict]:
    return [i for e in plan["rehearsal"]["steps"]["worktree-close-out"]["inside"] for i in e["items"]]


def _unit_with_work_only_here(t, *, only_here: bool) -> tuple[Path, Path, dict]:
    """R2H-C1.sh: a unit clone inside the worktree's home, pushed; with ``only_here`` a branch
    ``side`` whose commit is on no remote, and a stash."""
    origin = t["tmp"] / "uorigin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    unit = t["wt"] / ".skill-manager" / "skills" / "unit"
    subprocess.run(["git", "clone", "-q", str(origin), str(unit)], check=True, capture_output=True)
    (unit / "x").write_text("x\n")
    _git(unit, "add", "x")
    _git(unit, "commit", "-qm", "x")
    _git(unit, "push", "-q", "-u", "origin", "HEAD")
    shas = {}
    if only_here:
        _git(unit, "checkout", "-qb", "side")
        (unit / "y").write_text("y\n")
        _git(unit, "add", "y")
        _git(unit, "commit", "-qm", "only here")
        _git(unit, "checkout", "-q", "-")
        (unit / "x").write_text("x\nz\n")
        _git(unit, "stash", "-q")
        shas = {"refs/heads/side": _git(unit, "rev-parse", "side"), "refs/stash": _git(unit, "rev-parse", "stash")}
    return unit, origin, shas


# ---- R2H-C1 ----------------------------------------------------------------------------------

@needs_real
@pytest.mark.parametrize("only_here", [True, False], ids=["side-branch-and-stash", "control"])
def test_r2h_c1_a_local_only_branch_and_a_stash_are_alarmed_never_clean(ticket, capsys, only_here):
    unit, _, shas = _unit_with_work_only_here(ticket, only_here=only_here)
    closeout_id = _start(capsys, push=False)

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 0, plan["problems"]
    assert "clean, nothing unpushed" not in out
    row = next(l for l in out.splitlines() if f"repository {unit}" in l)
    entry = plan["rehearsal"]["steps"]["worktree-close-out"]
    if only_here:
        # MRC-58: the engine's count (the side commit and the stash's commits), preferred over skt's check.
        assert "!! repository" in row, out
        assert "commit(s) exist only here (wta's listing)" in out, out
        assert shas["refs/heads/side"][:12] in out and shas["refs/stash"][:12] in out, out
        assert entry["inside_alarms"] >= 1
        listed = next(x for x in entry["inside_only_here"] if x["path"] == str(unit))
        assert listed["source"] == "wta" and set(shas.values()) <= set(listed["commits"]), listed
    else:
        assert "!!" not in row, row
        assert "no commit only here (wta's listing)" in row, row


def test_r2h_c1_a_bare_store_with_commits_found_only_here_alarms(tmp_path):
    store = tmp_path / "s.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(store)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(store), str(seed)], check=True, capture_output=True)
    (seed / "a").write_text("a\n")
    _git(seed, "add", "a")
    _git(seed, "commit", "-qm", "a")
    _git(seed, "push", "-q", "origin", "HEAD:main")
    sha = _git(seed, "rev-parse", "HEAD")
    item = {"kind": "store", "path": str(store), "store": str(store), "refs": {"refs/heads/main": sha}}
    ann = wta.announcement_of(_result([{"directory": str(tmp_path), "items": [item]}]), required=True)

    lines = "\n".join(wta.inside_lines(ann))

    # The store has no remote at all: its one branch exists only here.
    assert f"!! store      {store}" in lines and "1 local ref(s) on no remote-tracking ref" in lines, lines
    assert wta.inside_alarms(ann) == 1


def test_r2h_c1_when_git_cannot_answer_it_is_an_alarm(tmp_path):
    item = {"kind": "store", "path": str(tmp_path / "gone.git"), "store": str(tmp_path / "gone.git"),
            "refs": {"refs/heads/main": "0" * 40}}
    ann = wta.announcement_of(_result([{"directory": str(tmp_path), "items": [item]}]), required=True)
    assert "cannot tell which commits exist only here" in "\n".join(wta.inside_lines(ann))
    assert wta.inside_alarms(ann) == 1


def _result(inside) -> dict:
    return {"plan": "d", "delete": {k: [] for k in wta.DELETE_KINDS}, "warning": "w",
            "information": {"worktrees": []}, "inside": inside}


# ---- R2H-C3 ----------------------------------------------------------------------------------

def _status_doc(alarmed_at: int) -> dict:
    d = _announcement()
    d["result"]["information"]["worktrees"] = [{"path": "/h/skills/a", "status": "", "unpushed": ""}]
    items = [{"kind": "home", "path": f"/h/n{n}", "found_by": ["layout"], "home_ids": []} for n in range(5)]
    items.insert(alarmed_at, {"kind": "gitlink", "path": "/h/unit-e", "gitdir": "/h/.git/modules/e",
                              "branch": "refs/heads/main", "tip": "a" * 40, "upstream": "origin/main",
                              "unpushed": 0, "changes": 1, "untracked": 0, "status": "0123"})
    d["result"]["inside"] = [{"directory": "/h", "items": items}]
    return d


@needs_real
@pytest.mark.parametrize("alarmed_at", [5, 0], ids=["alarm-past-the-cut", "control"])
def test_r2h_c3_status_never_cuts_an_alarmed_row(tmp_path, monkeypatch, alarmed_at):
    project = _project(tmp_path, monkeypatch, _print(_status_doc(alarmed_at)))

    report, text = _status_text(project)
    shown = _worktrees_lines(text)

    assert "!! inside:gitlink /h/unit-e" in shown and "1 UNCOMMITTED change(s)" in shown, shown
    assert "nothing uncommitted and nothing unpushed" not in shown, shown
    assert "1 item(s) in the set above carry !!" in shown, shown
    assert len(report["worktrees"]["deletes"]) == 11


# ---- R2H-C4 ----------------------------------------------------------------------------------

def test_r2h_c4_the_docs_say_what_plan_changed_covers():
    for doc in ("closeout-agent.md", "worktree-engine.md"):
        text = " ".join((REFS / doc).read_text().split())
        assert "anything that changes inside after the plan is `WTA-PLAN-CHANGED`" not in text, doc
        assert "`WTA-PLAN-CHANGED` covers git's view only: tracked changes" in text, doc
        assert "Ignored files, and anything else git does not report, are not covered" in text, doc


# ---- R2H-C5 ----------------------------------------------------------------------------------

SM_TWO_BLOCKERS = r'''#!{python}
import json, sys
n = {n}
units = [{{"unit": f"skill:u{{i}}", "status": "unchanged", "files": [f"f{{j}}" for j in range(30)]}} for i in range(20)]
print(json.dumps({{"safe": False, "exitCode": 1, "blockers": [
    {{"unit": "plugin:first", "status": "diverged", "conflicts": [f"skills/first/path/number-{{i}}.md" for i in range(n)],
     "remedy": "resolve first"}},
    {{"unit": "skill:second-unit", "status": "modified", "detail": "uncommitted work only in the worktree home",
     "conflicts": [], "remedy": "commit it"}}], "units": units}}))
sys.exit(1)
'''


@needs_real
@pytest.mark.parametrize("n", [400, 3], ids=["long-first-blocker", "control"])
def test_r2h_c5_every_home_close_out_blocker_is_named(ticket, capsys, n):
    sm = ticket["tmp"] / "bin" / "skill-manager"
    sm.write_text(SM_TWO_BLOCKERS.format(python=sys.executable, n=n))
    closeout_id = _start(capsys, push=False)

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 4
    entry = plan["rehearsal"]["steps"]["home-close-out"]
    assert [b["unit"] for b in entry["blockers"]] == ["plugin:first", "skill:second-unit"]
    assert "!! blocker skill:second-unit (modified): uncommitted work only in the worktree home" in out, out
    problem = next(p for p in plan["problems"] if p.startswith("home-close-out"))
    assert "plugin:first (diverged), skill:second-unit (modified)" in problem, problem


def test_r2h_c5_unreadable_output_is_kept_whole():
    assert closeout.home_blockers("not json at all") is None
    assert closeout.home_blockers('noise\n{"blockers": [{"unit": "a"}]}') == [{"unit": "a"}]


# ---- R2H-C6 ----------------------------------------------------------------------------------

#: The same documents WtaR2hTest feeds the Java reader: both readers refuse each.
C6_REFUSED = [
    ({"kind": "repository", "path": "/x/r", "store": "/x/r/.git", "refs": {}, "changes": 1}, "no status"),
    ({"kind": "gitlink", "path": "/x/g", "changes": 1}, "no status"),
    ({"kind": "worktree", "path": "/x/w", "registration": "here", "changes": 1}, "no status"),
    ({"kind": "repository", "path": "/x/r", "store": "/x/r/.git", "status": "s", "refs": []}, "refs is not an object"),
    ({"kind": "store", "path": "/x/s", "store": "/x/s", "refs": 0}, "refs is not an object"),
    ({"kind": "store", "path": "/x/s", "store": "/x/s"}, "no refs"),
    ({"kind": "home", "path": "/x/h", "found_by": ""}, "found_by is not a list"),
    ({"kind": "store", "path": "/x/s", "store": "/x/s", "refs": {}, "users": {}}, "users is not a list"),
]


@pytest.mark.parametrize("item, why", C6_REFUSED, ids=[w + ":" + i["kind"] for i, w in C6_REFUSED])
def test_r2h_c6_a_state_kind_without_status_or_a_wrong_type_is_disagrees(item, why):
    with pytest.raises(wta._Unreadable, match=why):
        wta.announcement_of(_result([{"directory": "/x", "items": [item]}]), required=True)


def test_r2h_c6_absent_or_null_lists_are_none_and_a_gone_worktree_needs_no_status():
    items = [{"kind": "home", "path": "/x/h", "found_by": None},
             {"kind": "worktree", "path": "/x/w", "registration": "gone", "store": "/s", "id": "w"}]
    ann = wta.announcement_of(_result([{"directory": "/x", "items": items}]), required=True)
    assert [i["found_by"] for i in ann["inside"][0]["items"]] == [[], []]


# ---- R2H-C7 / R2H-C8 -------------------------------------------------------------------------

def _make_epic(t):
    _git(t["repo"], "branch", "epic/e1")


@needs_real
def test_r2h_c7_an_epic_tickets_rehearsal_prints_no_apply_line_and_apply_refuses_inside(ticket, capsys,
                                                                                       monkeypatch):
    closeout_id = _assigned_ticket(ticket, capsys)
    code, out, plan = _plan(closeout_id, capsys)
    assert code == 0, plan["problems"]
    assert plan["epic_ticket"] is True
    assert "apply with:" not in out and "closeout apply " + closeout_id not in out, out
    assert f"READY as plan digest {plan['digest']}" in out and "only the epic agent applies it" in out
    assert closeout.CLOSEOUT_ROLE in out

    # Run as the ticket agent would, from its own worktree: refused, nothing deleted.
    assert _apply(closeout_id, plan["digest"]) == 4
    assert "the worktree this plan closes out: refused, nothing ran" in capsys.readouterr().err
    assert ticket["wt"].is_dir() and _branch(ticket)

    # CONTROL: from the main working tree (the epic agent's place) it applies.
    monkeypatch.chdir(ticket["repo"])
    assert _apply(closeout_id, plan["digest"]) == 0, capsys.readouterr()
    assert not ticket["wt"].exists()


@needs_real
def test_r2h_c7_apply_refuses_from_a_subdirectory_of_the_worktree_too(ticket, capsys, monkeypatch):
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    sub = ticket["wt"] / ".skill-manager" / "skills"
    monkeypatch.chdir(sub)
    assert _apply(closeout_id, plan["digest"]) == 4
    assert ticket["wt"].is_dir()


@needs_real
def test_r2h_c8_an_ordinary_ticket_is_told_it_applies_from_the_main_working_tree(ticket, capsys):
    _make_epic(ticket)  # R2I-C4: an unrelated epic ref does not assign this ticket.
    (ticket["wt"] / "note.txt").write_text("change\n")
    closeout_id = _start(capsys, push=False, commit_message="feat: x")
    code, out, plan = _plan(closeout_id, capsys)
    assert plan["epic_ticket"] is False
    assert "Only the epic agent applies" not in out and closeout.CLOSEOUT_ROLE_ORDINARY in out, out
    # The local-steps block stays (the commit would move the announced tip) -- for every ticket;
    # SKILL.md now documents the two plans.
    assert code == 4 and any("Local steps run in an earlier plan" in p for p in plan["problems"])

    # The second plan of the documented flow: the close-out alone, ready, applied by its owner.
    (ticket["wt"] / "note.txt").unlink()
    closeout_id = _start(capsys, push=False)
    code, out, plan = _plan(closeout_id, capsys)
    assert code == 0, plan["problems"]
    assert f"apply from the main working tree ({ticket['repo']})" in out and "--accept " + plan["digest"] in out


def test_r2h_c8_skill_md_documents_the_ordinary_two_plan_flow():
    text = " ".join((PLUGIN / "skills" / "git-issue-workflow" / "SKILL.md").read_text().split())
    assert "`skt ticket closeout apply <id> --accept <digest>` runs them in this order" not in text
    assert "**two plans**" in text and "**from the main working tree**" in text
    assert "apply refuses to run inside the worktree it closes out" in text


# ---- MRC-58 reconciled: every place git keeps a commit only here, rendered ---------------------

def _commit(repo: Path, name: str) -> str:
    (repo / name).write_text(name + "\n")
    _git(repo, "add", name)
    _git(repo, "commit", "-qm", name)
    return _git(repo, "rev-parse", "HEAD")


def _precious_local_branch(t):
    unit, _, shas = _unit_with_work_only_here(t, only_here=True)
    return shas["refs/heads/side"]


def _precious_stash_1(t):
    unit, _, _ = _unit_with_work_only_here(t, only_here=False)
    (unit / "x").write_text("first stash\n")
    _git(unit, "stash", "-q")
    older = _git(unit, "rev-parse", "stash@{0}")
    (unit / "x").write_text("second stash\n")
    _git(unit, "stash", "-q")
    assert _git(unit, "rev-parse", "stash@{1}") == older
    return older


def _precious_worktree_ref(t):
    wt = t["wt"]
    sha = _commit(wt, "saved.txt")
    _git(wt, "update-ref", "refs/worktree/saved", sha)
    _git(wt, "reset", "-q", "--hard", "HEAD~1")
    return sha


def _precious_submodule(t):
    sub_origin = t["tmp"] / "sub-origin"
    sub_origin.mkdir()
    _git(sub_origin, "init", "-q", "-b", "main")
    _commit(sub_origin, "s")
    unit, _, _ = _unit_with_work_only_here(t, only_here=False)
    _git(unit, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub_origin), "sub")
    _git(unit, "commit", "-qm", "add sub")
    sub = unit / "sub"
    _git(sub, "checkout", "-qb", "local")
    sha = _commit(sub, "only-in-the-submodule")
    _git(sub, "checkout", "-q", "main")
    return sha


@needs_real
@pytest.mark.parametrize("make", [_precious_local_branch, _precious_stash_1, _precious_worktree_ref,
                                  _precious_submodule],
                         ids=["local-only-branch", "stash@{1}", "refs/worktree", "submodule"])
def test_mrc58_every_commit_only_here_is_named_in_the_rehearsal(ticket, capsys, make):
    sha = make(ticket)
    closeout_id = _start(capsys, push=False)

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 0, plan["problems"]
    alarm = next((l for l in out.splitlines() if "commit(s) exist only here (wta's listing)" in l and sha[:12] in l),
                 None)
    assert alarm is not None and "!!" in alarm, out
    ann = wta.announcement_of({**json.loads(json.dumps(_announced_result(plan)))}, required=True)
    assert wta.announcement_alarms(ann) >= 1


def _announced_result(plan) -> dict:
    entry = plan["rehearsal"]["steps"]["worktree-close-out"]
    return {"plan": entry["plan"], "delete": entry["announced"], "warning": entry["warning"],
            "information": {"worktrees": []}, "inside": entry["inside"]}


@needs_real
def test_mrc58_store_states_name_the_users_that_lose_their_store(tmp_path, monkeypatch):
    from test_wta_trust import REAL
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    c = tmp_path / "C"
    c.mkdir()
    _git(c, "init", "-q", "-b", "main")
    _commit(c, "a")
    x = tmp_path / "X"
    _git(c, "worktree", "add", "-q", "-b", "side", str(x))
    import os
    env = dict(os.environ, PYTHONPATH=str(REAL / "src"))
    doc = json.loads(subprocess.run([sys.executable, "-m", "wta", "remove", "--checkout", str(c)], env=env,
                                    capture_output=True, text=True).stdout)
    assert doc["outcome"] == "announced", doc
    ann = wta.announcement_of(doc["result"], required=True)

    assert ann["store_states"] and ann["store_states"][0]["users"], ann["store_states"]
    lines = "\n".join(wta.announcement_lines("remove", ann, "c"))
    assert f"USED BY {x.resolve()}" in lines and "it loses its store" in lines, lines
    assert wta.announcement_alarms(ann) >= 1


#: MRC-58's fields, wrong types; WtaR2hTest feeds Java the same documents.
MRC58_REFUSED = [
    ({"kind": "store", "path": "/x/s", "store": "/x/s", "refs": {}, "only_here_count": "1",
      "only_here": [], "only_here_from": []}, "only_here_count"),
    ({"kind": "store", "path": "/x/s", "store": "/x/s", "refs": {}, "only_here_count": 1,
      "only_here": "abc", "only_here_from": []}, "only_here is not a list"),
    ({"kind": "store", "path": "/x/s", "store": "/x/s", "refs": {}, "only_here": ["a"],
      "only_here_from": []}, "only_here_count"),
    ({"kind": "store", "path": "/x/s", "store": "/x/s", "refs": {}, "only_here_count": 0,
      "only_here": ["a"], "only_here_from": []}, "under a count of 0"),
    ({"kind": "gitlink", "path": "/x/g", "status": "s", "only_here_count": 1, "only_here": ["a"]},
     "only_here_from is not a list"),
]


@pytest.mark.parametrize("item, why", MRC58_REFUSED, ids=[w for _, w in MRC58_REFUSED])
def test_mrc58_only_here_fields_are_read_strictly(item, why):
    with pytest.raises(wta._Unreadable, match=why):
        wta.announcement_of(_result([{"directory": "/x", "items": [item]}]), required=True)


@pytest.mark.parametrize("bad, why", [
    ({"path": "/w", "changes": "1"}, "not a number"),
    ({"path": "/w", "only_here_count": 2, "only_here": ["a"], "only_here_from": "x"}, "only_here_from"),
])
def test_mrc58_a_deleted_worktrees_state_is_read_strictly(bad, why):
    r = _result([])
    r["delete"]["worktrees"] = [bad]
    with pytest.raises(wta._Unreadable, match=why):
        wta.announcement_of(r, required=True)


@pytest.mark.parametrize("bad, why", [
    ({}, "list"), ([{"homes": []}], "store"), ([{"store": "/s", "users": {}}], "users is not a list"),
    ([{"store": "/s", "users": []}], "no only_here_count"),
])
def test_mrc58_store_states_are_read_strictly(bad, why):
    r = _result([])
    r["store_states"] = bad
    with pytest.raises(wta._Unreadable, match=why):
        wta.announcement_of(r, required=True)


def test_mrc58_absent_fields_are_an_older_engine_and_skt_falls_back_saying_so(tmp_path):
    item = {"kind": "store", "path": str(tmp_path / "gone.git"), "store": str(tmp_path / "gone.git"),
            "refs": {"refs/heads/main": "0" * 40}}
    ann = wta.announcement_of(_result([{"directory": "/x", "items": [item]}]), required=True)
    assert ann["store_states"] is None and ann["inside"][0]["items"][0]["engine_only_here"] is None
    item = dict(item, only_here_count=0, only_here=[], only_here_from=[item["store"]])
    ann = wta.announcement_of(_result([{"directory": "/x", "items": [item]}]), required=True)
    assert "no commit only here (wta's listing)" in "\n".join(wta.inside_lines(ann))  # no rev-list was run


def test_r2i_assignment_matches_only_the_current_ticket(tmp_path, monkeypatch):
    plan = tmp_path / closeout.TICKET_PLAN
    plan.parent.mkdir(parents=True)
    plan.write_text("tickets:\n  - id: T-1\n    github_issue: https://github.com/example/repo/issues/19\n"
                    "    feature_branch: feature/assigned\n  - id: T-2\n    feature_branch: feature/other\n")
    monkeypatch.setattr(closeout, "_git", lambda *a, **kw: "feature/assigned")

    def view(argv, root):
        assert argv == ["issue", "view", "19", "--json", "body"]
        return {"body": "<!-- git-epic-workflow:assignment:start -->\na\n<!-- git-epic-workflow:assignment:end -->"}

    monkeypatch.setattr(closeout, "_gh_json", view)
    assert closeout.epic_ticket(tmp_path)
    monkeypatch.setattr(closeout, "_gh_json", lambda *a: None)
    with pytest.raises(closeout.CloseoutError, match="cannot read issue #19"):
        closeout.epic_ticket(tmp_path)
    monkeypatch.setattr(closeout, "_git", lambda *a, **kw: "feature/other")
    assert closeout.epic_ticket(tmp_path)  # locally assigned, issue not filed yet
    plan.write_text(plan.read_text().replace("id: T-2", "id: T-2\n    github_issue: pending"))
    assert closeout.epic_ticket(tmp_path)
    monkeypatch.setattr(closeout, "_git", lambda *a, **kw: "feature/ordinary")
    assert not closeout.epic_ticket(tmp_path)


def test_r2i_branch_reflog_and_store_user_index():
    fields = {"only_here_count": 2**32, "only_here": ["deadbeef"], "only_here_from": ["/store"]}
    result = _result([])
    result["delete"]["branches"] = [{"ref": "refs/heads/home/a/main", "sha": "abc", **fields}]
    result["store_states"] = [{"store": "/store", "users": [{"path": "/side", "index": "indexhash",
                                                             "staged": 1, "changes": 2}],
                               **fields, "only_here_count": 0, "only_here": []}]
    result["information"]["worktrees"] = [{"path": "/wt", "status": [], "unpushed": []}]
    ann = wta.announcement_of(result, required=True)
    assert wta.announcement_alarms(ann) == 2
    shown = "\n".join(wta.announcement_lines("close-out", ann, None))
    assert "4294967296 commit(s) exist only here" in shown
    assert "1 SHA(s) in JSON" in shown and "more (--json)" not in shown
    assert "index indexhash; 1 STAGED" in shown
    assert "(clean)" not in shown and "(none)" not in shown
    rows = wta.deletion_rows(ann)
    assert "deadbeef" in rows[0]["what"] and rows[0]["alarms"]
    assert "1 STAGED" in rows[1]["what"]
    result["delete"]["branches"][0]["only_here_count"] = 2**63
    with pytest.raises(wta._Unreadable, match="only_here_count"):
        wta.announcement_of(result, required=True)


def test_r2i_missing_upstream_is_never_claimed_current():
    item = {"kind": "repository", "path": "/r", "branch": "main", "tip": "abc", "status": "hash", "refs": {},
            "changes": 0, "untracked": 0, "only_here_count": 1, "only_here": ["abc"], "only_here_from": []}
    ann = wta.announcement_of(_result([{"directory": "/r", "items": [item]}]), required=True)
    text = "\n".join(wta.inside_lines(ann))
    assert "its branch is on its upstream" not in text and "1 commit(s) exist only here" in text

def test_r2i_unknown_state_and_staged_changes_are_alarms():
    result = _result([{"directory": "/x", "items": [{"path": "/x/g", "kind": "gitlink",
                                                      "status": "git directory missing (orphan)"}]}])
    result["delete"]["worktrees"] = [{"path": "/x", "changes": 1, "status": "hash", "staged": 1}]
    ann = wta.announcement_of(result, required=True)
    assert wta.announcement_alarms(ann) == 2
    text = "\n".join(wta.announcement_lines("remove", ann, None))
    assert "git directory missing (orphan)" in text and "1 STAGED" in text
    result["delete"]["worktrees"] = [{"path": "/gone", "state": "missing", "staged": 2}]
    ann = wta.announcement_of(result, required=True)
    assert "2 STAGED" in wta.deletion_rows(ann)[0]["what"]


def test_home_rehearsal_records_mono_repo_and_tree_remedies():
    doc = {"blockers": [], "repos": [{"repo": "clean", "blocked": False},
                                    {"repo": "edited", "blocked": True, "remedy": "publish or commit"}],
           "trees": [{"path": "cache/data", "reason": "edited", "remedy": "copy it out"}]}
    rows = closeout.home_blockers(json.dumps(doc))
    assert [(r["unit"], r["remedy"]) for r in rows] == [
        ("edited", "publish or commit"), ("cache/data", "copy it out")]
    doc["repos"][1].pop("blocked")
    assert closeout.home_blockers(json.dumps(doc)) is None
