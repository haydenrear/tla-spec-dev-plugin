"""MRC-57 (skill-manager#569): the step-2g review's close-out findings R2G-C1, C3..C8, each as a
test that fails on plugin d0d42e91 and passes after, plus DEF-MRC55-003.

The reviewers' repros (skill-manager results/epic-monorepo-cache/review/step-2g/repros/clients)
stand in for `skill-manager home close-out` with a fake; so do these (the ``ticket`` fixture's
fake on PATH). wta is the real bundled engine (``SKT_WTA``). Scratch repositories and homes only.
"""
from __future__ import annotations

import json
import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_closeout import REPO, SKT_SRC, _draft, _git, _plan, _start, fixture  # noqa: F401
from test_closeout_worktree import _apply, _branch, _sm_calls, ticket  # noqa: F401
from test_wta_trust import needs_real

from skt import cli, closeout  # noqa: E402

pytestmark = needs_real


def _applied(closeout_id) -> dict:
    return json.loads((closeout.state_root() / closeout_id / "apply.json").read_text())


# ---- R2G-C1: a plan with local steps may not also close out the worktree ----------------------

def test_c1_a_local_step_without_a_commit_blocks_the_worktree_close_out(ticket, capsys, monkeypatch):
    """A spec close (a local step) and no commit used to be READY; apply then ran the close in the
    worktree and confirmed wta's close-out of that same worktree, deleting the close record."""
    closeout_id = _start(capsys, push=False, spec_tickets=[{"id": "T-1", "summary": "s"}])

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 4 and plan["status"] == "blocked"
    assert any(p.startswith("worktree-close-out: the plan runs local step(s) spec-close-T-1")
               for p in plan["problems"]), plan["problems"]
    assert "close_worktree false" in out
    monkeypatch.chdir(ticket["repo"])
    assert _apply(closeout_id, plan["digest"]) == 4
    assert ticket["wt"].is_dir() and _branch(ticket)
    assert not (ticket["wt"] / "specs" / ".history").exists()      # nothing ran


def test_c1_control_the_same_local_step_with_close_worktree_false_is_ready(ticket, capsys):
    closeout_id = _start(capsys, push=False, close_worktree=False, spec_tickets=[{"id": "T-1", "summary": "s"}])
    _, _, plan = _plan(closeout_id, capsys)
    # (Whether T-1's close itself rehearses green in this fixture's worktree is not the question.)
    assert [s["id"] for s in plan["steps"]] == ["spec-close-T-1"]
    assert not any("runs local step" in p for p in plan["problems"]), plan["problems"]


def test_c1_apply_refuses_a_ready_plan_from_an_older_skt(ticket, capsys, monkeypatch):
    """A plan.json rehearsed before the fix could hold local steps, a close-out and `ready`."""
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    plan["steps"].insert(0, {"id": "spec-close-T-1", "phase": "local", "cwd": ".", "commands": [["true"]]})
    plan["digest"] = closeout.plan_digest(plan)
    closeout.atomic_json(closeout.state_root() / closeout_id / "plan.json", plan)
    monkeypatch.chdir(ticket["repo"])

    assert _apply(closeout_id, plan["digest"]) == 4

    assert "runs local step(s) spec-close-T-1" in capsys.readouterr().err
    assert ticket["wt"].is_dir() and _branch(ticket)


# ---- R2G-C3: nothing waits on a prompt, not even git's /dev/tty one ---------------------------

def test_c3_run_kills_a_command_past_its_deadline_with_its_group(tmp_path):
    started = time.monotonic()
    done = closeout._run(["sh", "-c", "sleep 30 & sleep 30"], tmp_path, timeout=1)
    assert time.monotonic() - started < 10
    assert done.returncode == closeout.TIMEOUT_EXIT and "did not finish within 1s" in done.stderr


def test_c3_run_has_a_default_deadline(tmp_path, monkeypatch):
    monkeypatch.setenv("SKT_CLOSEOUT_TIMEOUT", "1")
    started = time.monotonic()
    done = closeout._run(["sleep", "30"], tmp_path)
    assert time.monotonic() - started < 10 and done.returncode == closeout.TIMEOUT_EXIT


def test_c3_run_never_lets_git_prompt_and_starts_a_new_session(tmp_path):
    probe = "import os, sys; print(os.environ.get('GIT_TERMINAL_PROMPT'), os.getsid(0) == os.getpid())"
    done = closeout._run([sys.executable, "-c", probe], tmp_path)
    assert done.stdout.split() == ["0", "True"]


AUTH401 = r'''
import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(401); self.send_header("WWW-Authenticate", 'Basic realm="r"')
        self.send_header("Content-Length", "0"); self.end_headers()
    do_POST = do_GET
    def log_message(self, *a): pass
s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
print(s.server_address[1], flush=True)
s.serve_forever()
'''


def _under_a_terminal(argv, cwd, limit) -> tuple[int | None, str]:
    """Run argv with a pty as its controlling terminal (as an agent's shell has); (exit, output).
    Exit None: it was still running at ``limit`` seconds and was killed."""
    import pty
    pid, fd = pty.fork()
    if pid == 0:   # the child: a session whose terminal is the pty
        try:
            os.chdir(cwd)
            os.execv(argv[0], argv)
        finally:
            os._exit(127)
    out, deadline = b"", time.monotonic() + limit
    while time.monotonic() < deadline:
        ready, _, _ = select.select([fd], [], [], 0.5)
        if ready:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                chunk = b""
            if not chunk:
                break
            out += chunk
        done, status = os.waitpid(pid, os.WNOHANG)
        if done:
            return os.waitstatus_to_exitcode(status), out.decode(errors="replace")
    else:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        return None, out.decode(errors="replace")
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), out.decode(errors="replace")


def test_c3_plan_against_an_origin_that_wants_credentials_does_not_hang(ticket, capsys, tmp_path):
    server = subprocess.Popen([sys.executable, "-c", AUTH401], stdout=subprocess.PIPE, text=True)
    try:
        port = server.stdout.readline().strip()
        _git(ticket["repo"], "remote", "set-url", "origin", f"http://127.0.0.1:{port}/r.git")
        closeout_id = _start(capsys)     # push true: the plan asks the origin (ls-remote, push --dry-run)
        code, out = _under_a_terminal(
            [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SKT_SRC)!r}); from skt.cli import main; "
                                   "sys.exit(main())", "ticket", "closeout", "plan", closeout_id],
            ticket["wt"], 60)
    finally:
        server.kill()
        server.wait()
    assert code is not None, f"skt ticket closeout plan waited on a prompt until killed:\n{out[-2000:]}"
    assert "Username for" not in out
    assert code == 4      # blocked: the origin refused, said, not waited on


# ---- R2G-C4: an error is charged as an error, and what wta deleted is quoted -------------------

def _error_after_deleting(monkeypatch, deleted):
    real = closeout._wta_answer

    def answer(argv, root):
        if "--yes" not in argv:
            return real(argv, root)
        return {"wta": 1, "verb": "close-out", "outcome": "error", "exit_code": 70,
                "cases": [{"id": "WTA-STEP-FAILED", "subject": argv[2]}],
                "result": {"plan": argv[-1], "deleted": deleted, "kept": []},
                "_lines": ["wta close-out error (exit 70):", "  WTA-STEP-FAILED: a git or filesystem step failed"]}
    monkeypatch.setattr(closeout, "_wta_answer", answer)


def test_c4_an_error_is_not_charged_as_a_refusal_and_quotes_result_deleted(ticket, capsys, monkeypatch):
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    deleted = {"worktrees": [], "branches": [{"ref": "refs/heads/ticket/x", "sha": "abc123"}], "stores": [],
               "records": [], "directories": []}
    _error_after_deleting(monkeypatch, deleted)
    monkeypatch.chdir(ticket["repo"])

    assert _apply(closeout_id, plan["digest"]) == 1

    err = capsys.readouterr().err
    assert "nothing was deleted" not in err
    assert "already deleted 1 item(s), as its result.deleted says" in err and "branch: refs/heads/ticket/x at abc123" in err
    failed = _applied(closeout_id)["failed"]
    assert failed["charge"] == "error" and failed["deleted"] == deleted


def test_c4_an_error_with_an_empty_result_deleted_says_nothing_was_deleted(ticket, capsys, monkeypatch):
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    _error_after_deleting(monkeypatch, {"worktrees": [], "branches": [], "stores": [], "records": [],
                                        "directories": []})
    monkeypatch.chdir(ticket["repo"])
    assert _apply(closeout_id, plan["digest"]) == 1
    assert "nothing was deleted (wta's result.deleted is empty)" in capsys.readouterr().err


def test_c4_an_error_without_result_deleted_never_claims_nothing(ticket, capsys, monkeypatch):
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    _error_after_deleting(monkeypatch, None)
    monkeypatch.chdir(ticket["repo"])
    assert _apply(closeout_id, plan["digest"]) == 1
    err = capsys.readouterr().err
    assert "nothing was deleted" not in err and "does not say what it deleted" in err


@pytest.mark.skipif(sys.platform != "darwin", reason="an immutable file (chflags uchg) is how rmtree fails here")
def test_c4_the_real_engine_failing_part_way(ticket, capsys, monkeypatch):
    """The repro, through the real wta: an immutable file makes the directory removal fail after
    wta deleted the branch. skt used to say "nothing was deleted"."""
    wt = ticket["wt"]
    (wt / "build").mkdir()
    (wt / "build" / "f").write_text("x\n")
    closeout_id = _start(capsys, push=False)
    code, _, plan = _plan(closeout_id, capsys)
    assert code == 0, plan["problems"]
    subprocess.run(["chflags", "uchg", str(wt / "build" / "f")], check=True)
    try:
        monkeypatch.chdir(ticket["repo"])
        assert _apply(closeout_id, plan["digest"]) == 1
        err = capsys.readouterr().err
    finally:
        subprocess.run(["chflags", "-R", "nouchg", str(ticket["tmp"])], check=False)
    failed = _applied(closeout_id)["failed"]
    assert failed["charge"] == "error" and "WTA-STEP-FAILED" in failed["cases"]
    assert _branch(ticket) is None                       # wta did delete the branch...
    assert "nothing was deleted" not in err              # ...and skt now says so
    assert "branch: refs/heads/ticket/x" in err


# ---- R2G-C5 / C7: no runnable --yes --plan outside apply's own run -----------------------------

def test_c7_the_rehearsal_prints_the_listing_and_digest_but_no_confirm(ticket, capsys):
    closeout_id = _start(capsys, push=False)

    code, out, plan = _plan(closeout_id, capsys)

    assert code == 0, plan["problems"]
    digest = plan["steps"][-1]["wta_plan"]
    assert digest and digest in out and str(ticket["wt"]) in out
    assert "--yes" not in out and "To delete exactly this set, run" not in out
    assert "--yes" not in json.dumps(plan)                # nor in plan.json, which --json prints
    assert cli.main(["ticket", "closeout", "show", closeout_id]) == 0
    assert "--yes" not in capsys.readouterr().out


def test_c5_a_failed_home_close_out_at_apply_asks_for_a_new_plan(ticket, capsys, monkeypatch):
    (ticket["tmp"] / "sm-fail-at").write_text("3")      # 1: rehearsal, 2: the drift re-check, 3: the step
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    monkeypatch.chdir(ticket["repo"])

    assert _apply(closeout_id, plan["digest"]) == 1

    err = capsys.readouterr().err
    applied = _applied(closeout_id)
    assert "--yes" not in err and not any("--yes" in line for line in applied["remaining"])
    assert any("a NEW plan" in line for line in applied["remaining"])
    assert ticket["wt"].is_dir() and _branch(ticket)


def test_c5_a_nested_home_appearing_before_the_confirm_prints_no_confirm(ticket, capsys, monkeypatch):
    """The repro: another process makes a home inside the worktree between apply's drift check and
    its confirm. Whatever wta answers, skt prints no `--yes --plan` line and deletes nothing."""
    wt = ticket["wt"]
    (wt / "build").mkdir()
    (ticket["tmp"] / "hook-3").write_text(f"mkdir -p '{wt}/build/child/installed' '{wt}/build/child/skills'\n")
    closeout_id = _start(capsys, push=False)
    _, _, plan = _plan(closeout_id, capsys)
    monkeypatch.chdir(ticket["repo"])

    assert _apply(closeout_id, plan["digest"]) == 1

    captured = capsys.readouterr()
    assert "--yes" not in captured.err + captured.out
    # MRC-56: the new home changes the listing, so wta answers WTA-PLAN-CHANGED and deletes nothing.
    assert "WTA-PLAN-CHANGED" in captured.err and _applied(closeout_id)["failed"]["charge"] == "plan-changed"
    assert not any("--yes" in line for line in _applied(closeout_id)["remaining"])
    assert wt.is_dir() and (wt / "build" / "child").is_dir()


# ---- R2G-C8: close_worktree must be null or a boolean -------------------------------------------

@pytest.mark.parametrize("value", ["false", 0, "no", 1, "true"])
def test_c8_close_worktree_must_be_null_or_a_boolean(ticket, capsys, value):
    closeout_id = _start(capsys, push=False, close_worktree=value)

    code = cli.main(["ticket", "closeout", "plan", closeout_id])

    err = capsys.readouterr().err
    assert code == closeout.EXIT_INCOMPLETE
    assert "close_worktree must be null or a JSON boolean" in err
    assert not (closeout.state_root() / closeout_id / "plan.json").exists()


# ---- DEF-MRC55-003: the home close-out runs the project home's pinned CLI ----------------------

def test_the_home_close_out_runs_the_project_homes_pinned_cli(ticket, capsys):
    pin = ticket["repo"] / ".skill-manager" / "bin" / "cli" / "skill-manager"
    pin.parent.mkdir(parents=True)
    calls = ticket["tmp"] / "pinned-calls"
    pin.write_text(f"#!/bin/sh\necho \"$*\" >> '{calls}'\necho '{{\"safe\": true, \"blockers\": []}}'\n")
    pin.chmod(0o755)
    closeout_id = _start(capsys, push=False)

    code, _, plan = _plan(closeout_id, capsys)

    assert code == 0, plan["problems"]
    assert plan["steps"][0]["commands"][0][0] == str(pin)
    assert calls.read_text().startswith("home close-out --home=")
    assert not [c for c in _sm_calls(ticket) if c[:2] == ["home", "close-out"]]   # PATH's was not run


def test_with_no_pin_the_home_close_out_falls_back_to_path(ticket, capsys):
    closeout_id = _start(capsys, push=False, close_worktree=False)
    code, _, plan = _plan(closeout_id, capsys)
    assert code == 0, plan["problems"]
    assert plan["gates"][0]["command"][0] == "skill-manager"


# ---- R2G-C6 / DEF-MRC55-001: no reference tells a ticket agent to run home close-out or --yes ----

C6_FORBIDDEN = {
    "skills/git-issue/references/epic-assignment.md": ["home close-out --home <worktree>/.skill-manager --into"],
    "skills/git-issue-workflow/references/complete.md": ["epic ticket: gate run read-only"],
    "skills/git-issue/references/regression-close.md": ["Epic tickets instead: `home close-out` run"],
    "skills/skt/references/worktree-engine.md": ["and runs the\n  last line"],
}


@pytest.mark.parametrize("path", sorted(C6_FORBIDDEN))
def test_c6_references_say_rehearse_never_apply(path):
    text = (REPO / path).read_text()
    for phrase in C6_FORBIDDEN[path]:
        assert phrase not in text, f"{path} still says: {phrase}"
    assert "skt ticket closeout plan" in text, f"{path} does not name the rehearsal"
