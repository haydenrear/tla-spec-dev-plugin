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
    print(json.dumps({{"state": state["issue"], "number": 9}}))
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
    assert cli.main(["closeout", "new", "--ticket", "x"]) == 0
    closeout_id = capsys.readouterr().out.split()[0]
    _draft(closeout_id, **fields)
    return closeout_id


def _plan(closeout_id, capsys):
    code = cli.main(["closeout", "plan", closeout_id])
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
    assert "apply with: skt closeout apply" in out

    code = cli.main(["closeout", "apply", closeout_id, "--accept", plan["digest"]])

    assert code == 0, capsys.readouterr()
    head = _git(repo, "rev-parse", "HEAD")
    assert _git(fixture["remote"], "rev-parse", "refs/heads/feature/x") == head
    assert sorted(_git(repo, "diff", "--name-only", "HEAD~1", "HEAD").splitlines()) == committed
    gh = json.loads(state.read_text())
    assert gh["pr"]["state"] == "MERGED" and gh["issue"] == "CLOSED"
    assert "## Goal contribution" in gh["pr_body"]
    assert ["pr", "merge", "7", "--rebase", "--match-head-commit", head] in gh["calls"]
    assert cli.main(["closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4   # never twice


def test_a_new_commit_after_the_plan_refuses_before_any_step(fixture, capsys):
    repo = fixture["repo"]
    closeout_id = _start(capsys, **FULL)
    _, _, plan = _plan(closeout_id, capsys)
    (repo / "note.txt").write_text("late\n")
    _git(repo, "add", "note.txt")
    _git(repo, "commit", "-qm", "late")
    head = _git(repo, "rev-parse", "HEAD")

    assert cli.main(["closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4

    assert "the checkout changed" in capsys.readouterr().err
    assert _git(repo, "rev-parse", "HEAD") == head and not (repo / "specs" / ".history").exists()
    assert json.loads(fixture["state"].read_text())["pr"]["state"] == "OPEN"


def test_a_moved_pr_refuses_before_any_step(fixture, capsys):
    closeout_id = _start(capsys, **FULL)
    _, _, plan = _plan(closeout_id, capsys)
    gh = json.loads(fixture["state"].read_text())
    gh["pr"]["headRefOid"] = "0" * 40      # someone pushed to the PR
    fixture["state"].write_text(json.dumps(gh))

    assert cli.main(["closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4
    assert "pr-body" in capsys.readouterr().err and not (fixture["repo"] / "specs" / ".history").exists()


def test_a_close_that_would_refuse_blocks_the_plan(fixture, capsys):
    plan_file = fixture["repo"] / "specs" / "desired_program_model" / "ticket_plan.yaml"
    plan_file.write_text(plan_file.read_text().replace("status: done", "status: next", 1))
    closeout_id = _start(capsys, **FULL)

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 4 and plan["status"] == "blocked"
    assert any(p.startswith(f"spec-close-{TICKET}: exit") for p in plan["problems"]), plan["problems"]
    assert cli.main(["closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4


def test_owner_decisions_are_refused_until_decided(fixture, capsys):
    decision = {"id": "D1", "kind": "dispose", "row": "REVIEW-k3x9-1", "proposal": "confirmed", "note": "real"}
    closeout_id = _start(capsys, owner_decisions=[decision], push=False)
    _, _, plan = _plan(closeout_id, capsys)
    assert plan["status"] == "ready", plan["problems"]

    assert cli.main(["closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4
    assert "undecided" in capsys.readouterr().err

    assert cli.main(["closeout", "apply", closeout_id, "--accept", plan["digest"], "--decide", "D1=refuted"]) == 0
    ledger = closeout.state_root().parent / "skt-agent" / "ledger.jsonl"
    events = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert {"row": "REVIEW-k3x9-1", "value": "refuted"}.items() <= next(
        e for e in events if e["event"] == "disposition").items()


def test_wrong_digest_and_edited_plan_are_refused(fixture, capsys):
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    assert cli.main(["closeout", "apply", closeout_id, "--accept", "0" * 16]) == 4
    path = closeout.state_root() / closeout_id / "plan.json"
    edited = dict(plan, steps=[{"id": "evil", "phase": "local", "cwd": ".", "commands": [["touch", "x"]]}])
    path.write_text(json.dumps(edited))
    assert cli.main(["closeout", "apply", closeout_id, "--accept", plan["digest"]]) == 4
    assert not (fixture["repo"] / "x").exists()


def test_draft_cannot_ask_for_a_guard_weakening_close(fixture, capsys):
    closeout_id = _start(capsys, spec_tickets=[{"id": TICKET, "summary": "s", "flags": ["--force"]}])
    assert cli.main(["closeout", "plan", closeout_id]) == 2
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
    assert "outside bookkeeping: app.py" in out and "specs/results/attribution.yaml" not in out.split("PROBLEM")[-1]


def test_agent_dry_run_writes_the_request(fixture, capsys):
    assert cli.main(["agent", "run", "closeout", "--epic", "e1", "--pr", "7", "--dry-run"]) == 0
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith("request "))
    request = json.loads(Path(line.split()[1]).read_text())
    assert request["model"] == "CLAUDE_sonnet" and request["timeoutSeconds"] == 3600
    assert request["denyTools"] == list(closeout.WAIT_TOOLS)
    brief = request["messages"][0]["content"]
    assert "finalize.md" in brief and "Do not run `skt agent dispose`" in brief


def test_epic_workflow_close_waits_for_review(fixture, capsys):
    closeout_id = _start(capsys, workflow_close={"summary": "s"}, push=False, pr=7)
    meta = closeout.state_root() / closeout_id / "closeout.json"
    meta.write_text(json.dumps(dict(json.loads(meta.read_text()), scope="epic")))
    code, _, plan = _plan(closeout_id, capsys)
    assert code == 4
    assert "blocked until the epic PR is approved" in " ".join(plan["problems"])
