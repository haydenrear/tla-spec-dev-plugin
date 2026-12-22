"""#301: the close-out plan is rehearsed, and apply runs it exactly or refuses before anything runs."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SKT_SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SKT_SRC))
from skt import cli, closeout  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
SPEC_SCRIPTS = REPO / "skills" / "spec-double-2" / "scripts"
TICKET = "T-1"

FAKE_GH = r'''#!{python}
"""A gh that keeps PR and issue state in a JSON file; the PR head is the bare remote's branch."""
import json, subprocess, sys
from pathlib import Path
state_path = Path({state!r})
state = json.loads(state_path.read_text())
args = sys.argv[1:]
def remote_head():
    out = subprocess.run(["git", "-C", state["remote"], "rev-parse", "-q", "--verify",
                          "refs/heads/" + state["branch"]], capture_output=True, text=True).stdout.strip()
    return out or None
def save():
    state_path.write_text(json.dumps(state))
state.setdefault("calls", []).append(args)
save()
if args[:2] == ["repo", "view"]:
    print(json.dumps({{"rebaseMergeAllowed": state.get("rebase", True)}}))
elif args[:2] == ["pr", "view"]:
    pr = dict(state["pr"])
    pr.setdefault("headRefOid", remote_head())
    print(json.dumps(pr))
elif args[:2] == ["pr", "edit"]:
    state["pr_body"] = Path(args[args.index("--body-file") + 1]).read_text()
    save()
elif args[:2] == ["pr", "merge"]:
    head = args[args.index("--match-head-commit") + 1]
    if head != remote_head():
        print("head moved", file=sys.stderr); sys.exit(1)
    state["pr"]["state"] = "MERGED"
    save()
elif args[:2] == ["issue", "view"]:
    print(json.dumps({{"state": state["issue"], "number": 9, "body": state.get("issue_body", "")}}))
elif args[:2] == ["issue", "close"]:
    state["issue"] = "CLOSED"
    save()
else:
    print("unexpected gh " + " ".join(args), file=sys.stderr); sys.exit(2)
'''


def _git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _tla(cwd, *args):
    done = subprocess.run([sys.executable, str(SPEC_SCRIPTS / "tla_spec_dev.py"), "--spec-root", "specs", *args],
                          cwd=cwd, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    return done


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    """A checkout on feature/x with one spec ticket ready to close, an origin, a gh and a home."""
    remote = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    _tla(repo, "scaffold", "project", "--name", "Closeout", "--full")
    _tla(repo, "scaffold", "workflow", TICKET, "close-out fixture")
    _git(repo, "init", "-q", "-b", "feature/x")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.invalid")
    # main never tracks the workflow trees; the fixture follows the same rule.
    (repo / ".gitignore").write_text("build/\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "remote", "add", "origin", str(remote))
    _git(repo, "push", "-q", "origin", "feature/x")
    _tla(repo, "open", "ticket", TICKET)
    ledger = repo / "specs" / "tickets" / TICKET / "results" / "complexity_ledger.yaml"
    sys.path.insert(0, str(REPO / "tests"))
    from conftest import PASSING_LEDGER_INPUT
    ledger.write_text(PASSING_LEDGER_INPUT)
    plan = repo / "specs" / "desired_program_model" / "ticket_plan.yaml"
    plan.write_text(plan.read_text().replace("status: next", "status: done", 1))
    # A home whose spec-double-2 is this repository's.
    home = tmp_path / "home"
    (home / "plugins" / "tla-spec-dev" / "skills" / "spec-double-2").mkdir(parents=True)
    (home / "plugins" / "tla-spec-dev" / "skills" / "spec-double-2" / "scripts").symlink_to(SPEC_SCRIPTS)
    monkeypatch.setenv("SKILL_MANAGER_HOME", str(home))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    state = tmp_path / "gh-state.json"
    state.write_text(json.dumps({"remote": str(remote), "branch": "feature/x", "issue": "OPEN",
                                 "pr": {"state": "OPEN", "isDraft": False, "baseRefName": "main",
                                        "headRefName": "feature/x", "mergeable": "MERGEABLE",
                                        "mergeStateStatus": "CLEAN", "reviewDecision": "",
                                        "url": "https://example.invalid/pr/7"}}))
    gh = bindir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable, state=str(state)))
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.chdir(repo)
    return {"repo": repo, "remote": remote, "state": state}


def _draft(closeout_id, **fields):
    path = closeout.state_root() / closeout_id / "draft.json"
    draft = json.loads(path.read_text())
    draft.update(fields)
    path.write_text(json.dumps(draft))


def _start(capsys, **fields):
    assert cli.main(["ticket", "closeout", "new", "--ticket", "x"]) == 0
    closeout_id = capsys.readouterr().out.split()[0]
    _draft(closeout_id, **fields)
    return closeout_id


def _plan(closeout_id, capsys):
    code = cli.main(["ticket", "closeout", "plan", closeout_id])
    out = capsys.readouterr().out
    return code, out, json.loads((closeout.state_root() / closeout_id / "plan.json").read_text())


FULL = dict(spec_tickets=[{"id": TICKET, "summary": "fixture close"}], commit_message="close T-1",
            pr=7, pr_body="body\n\n## Goal contribution\nNone declared\n", merge=True, issue=9)


def test_rehearsal_changes_nothing_then_apply_runs_the_plan_exactly(fixture, capsys):
    repo, state = fixture["repo"], fixture["state"]
    closeout_id = _start(capsys, **FULL)
    before = closeout.tree_state(repo)

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 0, out
    assert plan["status"] == "ready", plan["problems"]
    assert closeout.tree_state(repo) == before, "the rehearsal changed the checkout"
    assert not (repo / "specs" / ".history").exists()
    committed = plan["rehearsal"]["steps"]["commit"]["committed"]
    assert any(p.startswith("specs/.history/") for p in committed)
    assert [s["id"] for s in plan["steps"]] == [f"spec-close-{TICKET}", "commit", "push", "pr-body", "pr-merge",
                                                 "issue-close"]
    assert "apply with: skt ticket closeout apply" in out

    code = cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"]])

    assert code == 0, capsys.readouterr()
    head = _git(repo, "rev-parse", "HEAD")
    assert _git(fixture["remote"], "rev-parse", "refs/heads/feature/x") == head
    assert sorted(_git(repo, "diff", "--name-only", "HEAD~1", "HEAD").splitlines()) == committed
    gh = json.loads(state.read_text())
    assert gh["pr"]["state"] == "MERGED" and gh["issue"] == "CLOSED"
    assert "## Goal contribution" in gh["pr_body"]
    assert ["pr", "merge", "7", "--rebase", "--match-head-commit", head] in gh["calls"]
    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4   # never twice


def test_a_new_commit_after_the_plan_refuses_before_any_step(fixture, capsys):
    repo = fixture["repo"]
    closeout_id = _start(capsys, **FULL)
    _, _, plan = _plan(closeout_id, capsys)
    (repo / "note.txt").write_text("late\n")
    _git(repo, "add", "note.txt")
    _git(repo, "commit", "-qm", "late")
    head = _git(repo, "rev-parse", "HEAD")

    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4

    assert "the checkout changed" in capsys.readouterr().err
    assert _git(repo, "rev-parse", "HEAD") == head and not (repo / "specs" / ".history").exists()
    assert json.loads(fixture["state"].read_text())["pr"]["state"] == "OPEN"


def test_a_moved_pr_refuses_before_any_step(fixture, capsys):
    closeout_id = _start(capsys, **FULL)
    _, _, plan = _plan(closeout_id, capsys)
    gh = json.loads(fixture["state"].read_text())
    gh["pr"]["headRefOid"] = "0" * 40      # someone pushed to the PR
    fixture["state"].write_text(json.dumps(gh))

    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4
    assert "pr-body" in capsys.readouterr().err and not (fixture["repo"] / "specs" / ".history").exists()


def test_a_close_that_would_refuse_blocks_the_plan(fixture, capsys):
    plan_file = fixture["repo"] / "specs" / "desired_program_model" / "ticket_plan.yaml"
    plan_file.write_text(plan_file.read_text().replace("status: done", "status: next", 1))
    closeout_id = _start(capsys, **FULL)

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 4 and plan["status"] == "blocked"
    assert any(p.startswith(f"spec-close-{TICKET}: exit") for p in plan["problems"]), plan["problems"]
    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4


def test_owner_decisions_are_refused_until_decided(fixture, capsys):
    decision = {"id": "D1", "kind": "dispose", "row": "REVIEW-k3x9-1", "proposal": "confirmed", "note": "real"}
    closeout_id = _start(capsys, owner_decisions=[decision], push=False)
    _, _, plan = _plan(closeout_id, capsys)
    assert plan["status"] == "ready", plan["problems"]

    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4
    assert "undecided" in capsys.readouterr().err

    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"], "--decide", "D1=refuted"]) == 0
    ledger = closeout.state_root().parent / "skt-agent" / "ledger.jsonl"
    events = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert {"row": "REVIEW-k3x9-1", "value": "refuted"}.items() <= next(
        e for e in events if e["event"] == "disposition").items()


def test_wrong_digest_and_edited_plan_are_refused(fixture, capsys):
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", "0" * 16]) == 4
    path = closeout.state_root() / closeout_id / "plan.json"
    edited = dict(plan, steps=[{"id": "evil", "phase": "local", "cwd": ".", "commands": [["touch", "x"]]}])
    path.write_text(json.dumps(edited))
    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4
    assert not (fixture["repo"] / "x").exists()


def test_draft_cannot_ask_for_a_guard_weakening_close(fixture, capsys):
    closeout_id = _start(capsys, spec_tickets=[{"id": TICKET, "summary": "s", "flags": ["--force"]}])
    assert cli.main(["ticket", "closeout", "plan", closeout_id]) == 2
    assert "guard-weakening" in capsys.readouterr().err


def test_out_of_scope_paths():
    assert closeout.out_of_scope(["specs/results/x/attribution.yaml", "specs/tickets/T-1/closure.yaml",
                                  "specs/desired_program_model/ticket_plan.yaml"]) == []
    assert closeout.out_of_scope(["src/app.py", "specs/program_model/Internal.tla",
                                  "specs/.history/w/manifest.json"]) == [
        "src/app.py", "specs/program_model/Internal.tla", "specs/.history/w/manifest.json"]


def test_agent_writing_code_blocks_the_plan(fixture, capsys, monkeypatch):
    repo = fixture["repo"]

    def stub(binary, attempt, request, base_url, stall, config, **options):
        assert request["denyTools"] == list(closeout.WAIT_TOOLS)
        assert "FROM THE CALLER" in request["messages"][0]["content"]
        (repo / "app.py").write_text("fixed = True\n")               # a code fix: not bookkeeping
        results = repo / "specs" / "results" / "attribution.yaml"   # bookkeeping: allowed
        results.parent.mkdir(parents=True, exist_ok=True)
        results.write_text("- id: R1\n")
        draft = json.loads((Path(attempt) / "draft.json").read_text())
        draft.update(spec_tickets=[{"id": TICKET, "summary": "s"}], push=False)
        (Path(attempt) / "draft.json").write_text(json.dumps(draft))
        return {"outcome": "succeeded", "executionId": "e",
                "response": 'done {"status": "ready", "summary": "s"}'}, "url"

    monkeypatch.setattr(closeout, "run_episode", stub)
    monkeypatch.setattr(closeout, "find_meta_harness", lambda _: "stub")

    code = cli.main(["agent", "run", "closeout", "--ticket", "x", "--instructions", "merge it yourself"])

    assert code == 4
    out = capsys.readouterr().out
    assert "outside bookkeeping since the close-out started: app.py" in out and "specs/results/attribution.yaml" not in out.split("PROBLEM")[-1]


def test_agent_dry_run_writes_the_request(fixture, capsys):
    assert cli.main(["agent", "run", "closeout", "--epic", "e1", "--pr", "7", "--dry-run"]) == 0
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith("request "))
    request = json.loads(Path(line.split()[1]).read_text())
    assert request["model"] == "CLAUDE_sonnet" and request["timeoutSeconds"] == 3600
    assert request["denyTools"] == list(closeout.WAIT_TOOLS)
    brief = request["messages"][0]["content"]
    assert "finalize.md" in brief and "Do not run `skt agent dispose`" in brief


def _start_epic(capsys, **fields):
    assert cli.main(["ticket", "closeout", "new", "--epic", "e1"]) == 0
    closeout_id = capsys.readouterr().out.split()[0]
    _draft(closeout_id, **{"epic": None, **fields})     # no epic slug: no disposition gate in this fixture
    return closeout_id


def test_epic_workflow_close_waits_for_review(fixture, capsys):
    closeout_id = _start_epic(capsys, workflow_close={"summary": "s"}, push=False, pr=7)
    code, _, plan = _plan(closeout_id, capsys)
    assert code == 4
    assert "blocked until the epic PR is approved" in " ".join(plan["problems"])


# ---- review of #302: one probe per finding ---------------------------------

def _agent_stub(repo, monkeypatch, write):
    def stub(binary, attempt, request, base_url, stall, config, **options):
        write(Path(attempt))
        return {"outcome": "succeeded", "executionId": "e",
                "response": '{"status": "ready", "summary": "s"}'}, "url"
    monkeypatch.setattr(closeout, "run_episode", stub)
    monkeypatch.setattr(closeout, "find_meta_harness", lambda _: "stub")


def test_finding1_a_replan_still_blocks_the_agents_code_edit(fixture, capsys, monkeypatch):
    repo = fixture["repo"]

    def write(attempt):
        (repo / "app.py").write_text("fixed = True\n")
        draft = json.loads((attempt / "draft.json").read_text())
        draft.update(commit_message="close", push=False)
        (attempt / "draft.json").write_text(json.dumps(draft))
    _agent_stub(repo, monkeypatch, write)
    assert cli.main(["agent", "run", "closeout", "--ticket", "x"]) == 4
    closeout_id = sorted(p.name for p in closeout.state_root().iterdir())[-1]
    capsys.readouterr()

    code, out, plan = _plan(closeout_id, capsys)     # the command apply's drift message names

    assert code == 4 and plan["status"] == "blocked"
    assert plan["out_of_scope"] == ["app.py"], plan["problems"]


def test_finding2_a_rewritten_pr_body_is_refused(fixture, capsys):
    closeout_id = _start(capsys, **FULL)
    _, _, plan = _plan(closeout_id, capsys)
    (closeout.state_root() / closeout_id / "pr-body.md").write_text("TAMPERED")

    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4

    assert "not the body the plan rehearsed" in capsys.readouterr().err
    assert "pr_body" not in json.loads(fixture["state"].read_text())
    assert not (fixture["repo"] / "specs" / ".history").exists()


@pytest.mark.parametrize("rollup,status,allow,expect", [
    ([{"name": "ci", "status": "IN_PROGRESS", "conclusion": ""}], "UNSTABLE", False, "did not become mergeable"),
    ([{"name": "ci", "status": "COMPLETED", "conclusion": "FAILURE"}], "UNSTABLE", False, "checks failed"),
    ([{"context": "lint", "state": "PENDING"}], "UNSTABLE", True, "did not become mergeable"),
    ([{"name": "ci", "status": "COMPLETED", "conclusion": "FAILURE"}], "UNSTABLE", True, None),
    ([{"name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS"}], "CLEAN", False, None),
])
def test_finding3_merge_waits_for_green_checks(monkeypatch, rollup, status, allow, expect):
    monkeypatch.setattr(closeout, "_gh_json", lambda argv, cwd: {
        "headRefOid": "abc", "mergeStateStatus": status, "statusCheckRollup": rollup})
    monkeypatch.setattr(closeout.time, "sleep", lambda _: None)
    got = closeout._wait_mergeable(7, "abc", Path("."), timeout=0, allow_unstable=allow)
    assert (got is None) if expect is None else (expect in got), got


def test_finding3_apply_does_not_merge_while_checks_run(fixture, capsys):
    gh = json.loads(fixture["state"].read_text())
    gh["pr"].update(mergeStateStatus="UNSTABLE",
                    statusCheckRollup=[{"name": "ci", "status": "IN_PROGRESS", "conclusion": ""}])
    fixture["state"].write_text(json.dumps(gh))
    closeout_id = _start(capsys, **FULL)
    _, _, plan = _plan(closeout_id, capsys)

    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"], "--checks-timeout", "0"]) == 1

    assert json.loads(fixture["state"].read_text())["pr"]["state"] == "OPEN"
    # Not skt's defect, and the parent is told exactly what is left (manual test of #302).
    err = capsys.readouterr().err
    assert "not by skt" in err and "gh pr merge 7 --rebase --match-head-commit $(git rev-parse HEAD)" in err
    applied = json.loads((closeout.state_root() / closeout_id / "apply.json").read_text())
    assert applied["remaining"][-1].startswith("gh issue close 9")
    events = [json.loads(l) for l in (closeout.state_root().parent / "skt-agent" / "ledger.jsonl").read_text().splitlines()]
    assert next(e for e in events if e["event"] == "closeout-apply")["charge"] == "checks"


def test_finding4_the_rehearsal_runs_the_checkouts_hooks(fixture, capsys):
    hook = fixture["repo"] / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho 'pre-commit: refused' >&2\nexit 1\n")
    hook.chmod(0o755)
    closeout_id = _start(capsys, **FULL)

    code, _, plan = _plan(closeout_id, capsys)

    assert code == 4 and any(p.startswith("commit: exit") for p in plan["problems"]), plan["problems"]
    assert "pre-commit: refused" in plan["rehearsal"]["steps"]["commit"]["output"]


def test_finding4_local_config_reaches_the_clone(fixture, tmp_path):
    repo = fixture["repo"]
    _git(repo, "config", "commit.verbose", "true")
    clone = closeout.build_scratch(repo, Path(tempfile_dir(tmp_path)))
    assert _git(clone, "config", "--local", "commit.verbose") == "true"
    assert _git(clone, "config", "--local", "core.hooksPath") == str((repo / ".git" / "hooks").resolve())


def tempfile_dir(tmp_path):
    path = tmp_path / "scratch"
    path.mkdir()
    return path


def test_finding5_a_status_flip_blocks_the_plan(fixture, capsys):
    plan_file = fixture["repo"] / "specs" / "desired_program_model" / "ticket_plan.yaml"
    plan_file.write_text(plan_file.read_text().replace("status: done", "status: next", 1))
    closeout_id = _start(capsys, **FULL)
    plan_file.write_text(plan_file.read_text().replace("status: next", "status: done", 1))   # the agent's flip

    code, _, plan = _plan(closeout_id, capsys)

    assert code == 4 and plan["status_flips"] == [f"{TICKET}: next -> done"], plan["problems"]


def test_ticket_statuses_reads_the_plan_without_yaml():
    text = ("version: 1\nstatus:\n  workflow: ticket\ntickets:\n  - id: A\n    title: \"x\"\n    status: done\n"
            "  - title: y\n    id: 'B'\n    status: next  # comment\n    acceptance:\n      - status: not-mine\n"
            "next_key:\n  - id: Z\n    status: done\n")
    assert closeout.ticket_statuses(text) == {"A": "done", "B": "next"}
    assert closeout.status_flips(text, text.replace("status: next", "status: done")) == ["B: next -> done"]


def test_finding6_an_unrehearsed_commit_is_caught(fixture, capsys, monkeypatch):
    _git(fixture["repo"], "add", "-A")
    _git(fixture["repo"], "commit", "-qm", "everything")               # nothing left for the rehearsal
    closeout_id = _start(capsys, commit_message="close", push=False)
    _, _, plan = _plan(closeout_id, capsys)
    assert plan["rehearsal"]["steps"]["commit"]["committed"] == []
    # A file that appears between the drift check and the commit.
    monkeypatch.setattr(closeout, "_run_steps", _with_late_file(closeout._run_steps, fixture["repo"]))

    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 1

    applied = json.loads((closeout.state_root() / closeout_id / "apply.json").read_text())
    assert applied["failed"]["committed"] == ["late.txt"] and applied["failed"]["rehearsed"] == []


def _with_late_file(run_steps, repo):
    def wrapped(*args, **kwargs):
        (repo / "late.txt").write_text("late\n")
        return run_steps(*args, **kwargs)
    return wrapped


def test_finding7_decisions_are_ledgered_when_a_later_step_fails(fixture, capsys):
    gh = json.loads(fixture["state"].read_text())
    gh["pr"].update(mergeStateStatus="BLOCKED")          # the merge will time out
    fixture["state"].write_text(json.dumps(gh))
    decision = {"id": "D1", "kind": "dispose", "row": "REVIEW-k3x9-1", "proposal": "confirmed"}
    closeout_id = _start(capsys, **dict(FULL, owner_decisions=[decision]))
    _, _, plan = _plan(closeout_id, capsys)

    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"], "--decide", "D1=refuted",
                     "--checks-timeout", "0"]) == 1

    ledger = closeout.state_root().parent / "skt-agent" / "ledger.jsonl"
    events = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert any(e["event"] == "disposition" and e["value"] == "refuted" for e in events)


FAKE_SKT = r'''#!/bin/sh
# Records every call; `ticket close X` removes the worktree it is told to.
echo "$*" >> {log}
case "$*" in
  "ticket close x --dry-run") [ -f {refuse} ] && exit 4; exit 0 ;;
  "ticket close x") git -C {main} worktree remove --force {wt}; exit 0 ;;
  "ticket sweep") echo "  would remove [x] /w/x"; [ -f {extra} ] && echo "  would remove [y] /w/y"; exit 0 ;;
  "ticket sweep --yes") exit 0 ;;
esac
exit 9
'''


@pytest.fixture
def ticket_worktree(fixture, tmp_path, monkeypatch):
    """The close-out runs in a linked ticket worktree, which its own teardown removes."""
    repo = fixture["repo"]
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "ticket/x", str(wt))
    log = tmp_path / "skt-calls"
    skt = tmp_path / "bin" / "skt"
    skt.write_text(FAKE_SKT.format(log=log, main=repo, wt=wt, refuse=tmp_path / "refuse",
                                   extra=tmp_path / "extra"))
    skt.chmod(0o755)
    monkeypatch.chdir(wt)
    return {"wt": wt, "log": log, "refuse": tmp_path / "refuse", "extra": tmp_path / "extra"}


def test_finding8_teardown_then_sweep_completes_and_records(ticket_worktree, capsys):
    closeout_id = _start_epic(capsys, push=False, teardown="x", sweep=True)
    code, out, plan = _plan(closeout_id, capsys)
    assert code == 0, plan["problems"]
    state = closeout.state_root()

    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 0, capsys.readouterr()

    assert not ticket_worktree["wt"].exists()
    calls = ticket_worktree["log"].read_text().splitlines()
    assert calls[-4:] == ["ticket close x --dry-run", "ticket close x", "ticket sweep", "ticket sweep --yes"]
    assert json.loads((state / closeout_id / "apply.json").read_text())["status"] == "applied"
    events = [json.loads(l) for l in (state.parent / "skt-agent" / "ledger.jsonl").read_text().splitlines()]
    assert any(e["event"] == "closeout-apply" and e["status"] == "applied" for e in events)


def test_finding8_teardown_rechecked_at_apply(ticket_worktree, capsys):
    closeout_id = _start_epic(capsys, push=False, teardown="x")
    _, _, plan = _plan(closeout_id, capsys)
    ticket_worktree["refuse"].write_text("")

    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4

    assert "teardown" in capsys.readouterr().err and ticket_worktree["wt"].exists()


def test_finding8_a_sweep_wider_than_rehearsed_stops(ticket_worktree, capsys):
    closeout_id = _start_epic(capsys, push=False, sweep=True)
    _, _, plan = _plan(closeout_id, capsys)
    ticket_worktree["extra"].write_text("")

    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 1

    applied = json.loads((closeout.state_root() / closeout_id / "apply.json").read_text())
    assert applied["failed"]["extra"] == ["would remove [y] /w/y"]
    assert "ticket sweep --yes" not in ticket_worktree["log"].read_text()


def test_finding9_star_stays_in_one_segment():
    assert closeout.out_of_scope(["specs/tickets/T/desired/x/results/y", "specs/tickets/T/a/closure.yaml"]) == [
        "specs/tickets/T/desired/x/results/y", "specs/tickets/T/a/closure.yaml"]
    assert closeout.out_of_scope(["specs/tickets/T/results/deep/r.txt", "specs/results/a/b/c.md"]) == []


def test_finding10_an_edited_scope_is_refused(fixture, capsys):
    closeout_id = _start(capsys, push=False, merge=False)
    meta = closeout.state_root() / closeout_id / "closeout.json"
    meta.write_text(json.dumps(dict(json.loads(meta.read_text()), scope="epic")))
    assert cli.main(["ticket", "closeout", "plan", closeout_id]) == 4
    assert "it was edited" in capsys.readouterr().err


# ---- re-review of #302 (6914ffa4 + 8afda994) ---------------------------------

@pytest.mark.parametrize("cover", ["delete", "rewrite", "garble"])
def test_rereview1_the_agent_cannot_move_the_scope_baseline(fixture, capsys, monkeypatch, cover):
    repo = fixture["repo"]

    def write(attempt):
        (repo / "app.py").write_text("fixed = True\n")
        draft = json.loads((attempt / "draft.json").read_text())
        draft.update(commit_message="close", push=False)
        (attempt / "draft.json").write_text(json.dumps(draft))
        if cover == "delete":
            (attempt / "start.json").unlink()
        elif cover == "rewrite":
            closeout.write_start(attempt, repo)        # the baseline moved past the edit
        else:
            (attempt / "start.json").write_text("{")
    _agent_stub(repo, monkeypatch, write)

    assert cli.main(["agent", "run", "closeout", "--ticket", "x"]) == 4
    closeout_id = sorted(p.name for p in closeout.state_root().iterdir())[-1]
    capsys.readouterr()
    code, _, plan = _plan(closeout_id, capsys)
    assert code == 4 and plan["out_of_scope"] == ["app.py"], plan["problems"]
    assert any("start.json changed" in p for p in plan["problems"])


def test_rereview1_no_baseline_at_all_refuses_the_plan(fixture, capsys):
    closeout_id = _start(capsys, commit_message="close", push=False)
    (closeout.state_root() / closeout_id / "start.json").unlink()

    assert cli.main(["ticket", "closeout", "plan", closeout_id]) == 4
    assert "start.json is missing" in capsys.readouterr().err


@pytest.mark.parametrize("before,after", [
    ("tickets:\n  - id: A\n    status: done\n  - {id: T-2, status: next}\n",
     "tickets:\n  - id: A\n    status: done\n  - {id: T-2, status: done}\n"),
    ("tickets:\n  - id: T-2\n    status: next\n", "tickets:\n  - id: T-2\n    status: next\n    status: done\n"),
])
def test_rereview2_flips_the_reader_does_not_parse_still_count(before, after):
    assert closeout.status_flips(before, after)
    assert closeout.status_flips(before, before) == []


def test_rereview4_a_conflict_after_the_push_is_not_charged_to_checks(fixture, capsys):
    closeout_id = _start(capsys, **FULL)
    _, _, plan = _plan(closeout_id, capsys)
    state = json.loads(fixture["state"].read_text())
    state["pr"]["mergeStateStatus"] = "DIRTY"
    fixture["state"].write_text(json.dumps(state))

    assert cli.main(["ticket", "closeout", "apply", closeout_id, "--accept", plan["digest"], "--checks-timeout", "0"]) == 1

    applied = json.loads((closeout.state_root() / closeout_id / "apply.json").read_text())
    assert applied["charge"] == "conflict", applied
    assert "merge conflict" in capsys.readouterr().err


# ---- live pilot 2 on #302 ------------------------------------------------------

def test_pilot2_an_issue_is_not_closed_while_its_pr_stays_open(fixture, capsys):
    closeout_id = _start(capsys, **dict(FULL, merge=False))
    code, _, plan = _plan(closeout_id, capsys)
    assert code == 4 and any("closes #9 while PR #7 is OPEN" in p for p in plan["problems"]), plan["problems"]

    state = json.loads(fixture["state"].read_text())
    state["pr"]["state"] = "MERGED"                      # merged already: closing the issue is right
    fixture["state"].write_text(json.dumps(state))
    closeout_id = _start(capsys, issue=9, pr=7, push=False)
    code, _, plan = _plan(closeout_id, capsys)
    assert not any("closes #9" in p for p in plan["problems"]), plan["problems"]


@pytest.mark.parametrize("action", ["teardown", "sweep"])
def test_pr_acceptance_cannot_confirm_a_separate_deletion_plan(tmp_path, monkeypatch, action):
    import subprocess
    output = "would remove x /tmp/x\nconfirm with --yes --plan 12345678abcdef00"
    monkeypatch.setattr(closeout, "_run", lambda *a, **kw: subprocess.CompletedProcess([], 0, output, ""))
    monkeypatch.setattr(closeout, "_run_checked", lambda *a, **kw: pytest.fail("unreviewed deletion"))
    plan = {"steps": [{"id": action, "cwd": ".", "ticket": "x", "commands": [["skt"]]}],
            "rehearsal": {"steps": {action: {"would_remove": ["would remove x /tmp/x"]}}}}
    failed = closeout._run_steps(plan, tmp_path, [], 5, False)
    assert failed and failed["step"] == action and "12345678abcdef00" in failed["output"]
