"""MRC-50 (skill-manager#555): skt checks what wta's answer MEANS, never hangs, and carries
the announce-then-confirm flow.

The step-2d review's client findings (``results/epic-monorepo-cache/review/step-2d/
repros/clients/`` in skill-manager), each a regression test that fails on plugin 968a1406:

* R2D-C1 -- ``skt wta <verb>`` checked a document's shape, never its cases against the
  catalog: an ok answer carrying an error case, an unknown id or a refusal exited 0.
* R2D-C2 -- WTA-CACHE-NOT-JUDGED became an advisory by its id before the outcome was read,
  so a refused/error close-out whose only case it was said "none at risk"; an ok answer
  whose case class contradicts the catalog was dropped as harmless. (MRC-49 retired that
  case and MRC-50 deleted it with the advisory path; the tests now use a live warning case.)
* R2D-C3 -- the passthrough had no process group and no deadline: a child of wta holding
  stdout hung skt after wta answered.
* R2D-C6 -- ``result`` was checked only to be an object: a ``list`` answer with ``result: {}``
  examined no worktree and said "none at risk".
* Lower severity -- skt printed wta's remedy for SKM-WTA-UNKNOWN-CASE instead of its re-pin
  remedy; ``SKT_STATUS_WTA=off`` dropped the worktrees line silently. (A third, the
  journal on a non-ok ``list``, went with the journal: MRC-49 retired it.)

ANNOUNCE (design ``results/epic-monorepo-cache/design/announce-then-delete.md`` §2.1, §7):
an ``announced`` answer (exit 0) is rendered -- the deletion set, the warning, git's status
lines as information, and the exact next command with ``--yes --plan <plan>`` -- and skt
returns at once, never prompting. The announcement is in MRC-49's keys (PR #557): ``plan``,
``delete.records`` and ``delete.directories``, and ``information`` as an object.
"""

from __future__ import annotations

import json
import os
import signal
import time
from pathlib import Path

import pytest

from test_wta_trust import (  # noqa: E402 -- the shared programmable fake wta
    REAL, _doc, _passthrough, _print, _project, _real_catalog, _status_text, _worktrees_lines, needs_real,
)

from skt import status  # noqa: E402
from skt import wta as wta_mod  # noqa: E402


def _first_of_class(label: str) -> dict:
    for c in _real_catalog().WtaCase:
        if c.case_class.label == label:
            return {"id": c.id, "class": label, "severity": c.severity.label, "title": c.title,
                    "subject": "/s", "detail": "d", "remedy": c.remedy}
    raise AssertionError(f"no {label} case in the catalog")


@pytest.fixture(autouse=True)
def _iso(monkeypatch):
    monkeypatch.delenv("SKT_WTA_TIMEOUT", raising=False)


# --------------------------------------------------------------------------- R2D-C1


@needs_real
@pytest.mark.parametrize("verb", ["close-out", "remove", "release", "add", "prune"])
@pytest.mark.parametrize("kind", ["error", "unknown", "refusal"])
def test_c1_an_ok_answer_whose_cases_say_otherwise_is_never_exit_0(tmp_path, monkeypatch, capfd, verb, kind):
    """R2D-C1.sh: on 968a1406 every one of these exited 0."""
    case = ({"id": "WTA-WORK-NEWTHING-NOBODY-KNOWS", "class": "warning"} if kind == "unknown"
            else _first_of_class(kind))
    project = _project(tmp_path, monkeypatch, _print(_doc(verb=verb, cases=[case])))
    # A confirmed run: without --yes an ok from a destructive verb is DISAGREES anyway (MRC-52).
    confirm = ["--yes", "--plan", "p1"] if verb in wta_mod.ANNOUNCING_VERBS else []
    rc, out, err = _passthrough(project, monkeypatch, capfd, [verb, "--home", str(project), *confirm])
    assert rc == 21, (verb, kind, rc, out, err)
    want = "SKM-WTA-UNKNOWN-CASE" if kind == "unknown" else "SKM-WTA-DISAGREES"
    assert want in err, err


@needs_real
def test_c1_a_case_whose_class_contradicts_the_catalog_is_disagrees(tmp_path, monkeypatch, capfd):
    case = dict(_first_of_class("refusal"), **{"class": "warning"})
    project = _project(tmp_path, monkeypatch, _print(_doc(cases=[case])))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", str(project)])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err and case["id"] in err, err


@needs_real
def test_c1_a_refusal_with_an_unknown_case_keeps_20_and_names_it(tmp_path, monkeypatch, capfd):
    cases = [_first_of_class("refusal"), {"id": "WTA-FROM-THE-FUTURE", "class": "refusal"}]
    project = _project(tmp_path, monkeypatch, _print(_doc(outcome="refused", cases=cases)))
    rc, out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", str(project)])
    assert rc == 20, (rc, err)
    assert json.loads(out)["outcome"] == "refused"
    assert "SKM-WTA-UNKNOWN-CASE" in err and "WTA-FROM-THE-FUTURE" in err, err


def test_c1_decode_answer_applies_the_meaning_checks():
    catalog = {"WTA-A-REFUSE": ("refusal", "data-loss"), "WTA-A-ERR": ("error", "confusing"),
               "WTA-A-WARN": ("warning", "confusing")}

    def dec(doc):
        return wta_mod.decode_answer(json.dumps(doc), "", doc["exit_code"], [doc["verb"], "--yes", "--plan", "p"],
                                     catalog=catalog)

    ok = dec(_doc(cases=[{"id": "WTA-A-WARN", "class": "warning"}]))
    assert "skt_error" not in ok, ok
    bad = dec(_doc(cases=[{"id": "WTA-A-ERR", "class": "error"}]))
    assert bad.get("client_case") == "SKM-WTA-DISAGREES" and "error" in bad["skt_error"], bad
    sev = dec(_doc(cases=[{"id": "WTA-A-WARN", "class": "warning", "severity": "data-loss"}]))
    assert sev.get("client_case") == "SKM-WTA-DISAGREES" and "severity" in sev["skt_error"], sev
    err_ok = dec(_doc(outcome="error", cases=[{"id": "WTA-A-ERR", "class": "error"}]))
    assert "skt_error" not in err_ok, err_ok
    under = dec(_doc(outcome="error", cases=[{"id": "WTA-A-REFUSE", "class": "refusal"}]))
    assert under.get("client_case") == "SKM-WTA-DISAGREES", under


# --------------------------------------------------------------------------- R2D-C2


@needs_real
@pytest.mark.parametrize("outcome", ["error", "refused"])
def test_c2_a_non_ok_close_out_whose_only_case_is_a_warning_is_not_a_clean_bill(tmp_path, monkeypatch, outcome):
    """R2D-C2.sh, first two shapes, with a live warning case in place of the deleted advisory."""
    klass = {"error": "warning", "refused": "refusal"}[outcome]
    d = _doc(outcome=outcome, cases=[{"id": _first_of_class("warning")["id"], "class": klass}])
    project = _project(tmp_path, monkeypatch, _print(d))
    _report, text = _status_text(project)
    lines = _worktrees_lines(text)
    assert "none at risk" not in lines, lines
    assert "advisory" not in lines, lines


@needs_real
def test_c2_an_ok_answer_whose_class_contradicts_the_catalog_is_not_dropped(tmp_path, monkeypatch):
    """R2D-C2.sh, third shape: an ok doc saying a warning case is an error."""
    warn = _first_of_class("warning")
    d = _doc(cases=[dict(warn, **{"class": "error"})])
    project = _project(tmp_path, monkeypatch, _print(d))
    _report, text = _status_text(project)
    lines = _worktrees_lines(text)
    assert "none at risk" not in lines and "SKM-WTA-DISAGREES" in lines, lines


# --------------------------------------------------------------------------- R2D-C3


def _sleeper_pid(tmp_path: Path) -> int | None:
    p = tmp_path / "sleeper.pid"
    return int(p.read_text()) if p.exists() else None


def _reap(pid: int | None) -> None:
    if pid:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


@needs_real
def test_c3_a_child_holding_stdout_does_not_hang_the_passthrough(tmp_path, monkeypatch, capfd):
    """R2D-C3.sh: wta answers and exits; a child it started in ANOTHER session holds stdout."""
    pidfile = tmp_path / "sleeper.pid"
    code = ("import subprocess, json\n"
            "p = subprocess.Popen(['/bin/sleep', '600'], start_new_session=True)\n"
            f"open({str(pidfile)!r}, 'w').write(str(p.pid))\n"
            + _print(_doc(verb="list", result={"store": "/s", "worktrees": []})))
    project = _project(tmp_path, monkeypatch, code)
    t0 = time.monotonic()
    try:
        rc, _out, err = _passthrough(project, monkeypatch, capfd, ["list", "--store", str(project)])
    finally:
        _reap(_sleeper_pid(tmp_path))
    took = time.monotonic() - t0
    assert took < 8, f"skt waited {took:.1f}s for a child holding wta's stdout"
    assert rc == 21 and "SKM-WTA-TIMEOUT" in err and "holds" in err, (rc, err)


@needs_real
def test_c3_a_wta_that_never_answers_is_killed_with_its_group_at_the_deadline(tmp_path, monkeypatch, capfd):
    pidfile = tmp_path / "sleeper.pid"
    code = ("import subprocess\n"
            "p = subprocess.Popen(['/bin/sleep', '600'])\n"
            f"open({str(pidfile)!r}, 'w').write(str(p.pid))\n"
            "p.wait()\n")
    project = _project(tmp_path, monkeypatch, code)
    monkeypatch.setenv("SKT_WTA_TIMEOUT", "2")
    t0 = time.monotonic()
    try:
        rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", str(project)])
        took = time.monotonic() - t0
        pid = _sleeper_pid(tmp_path)
        time.sleep(0.3)
        alive = pid is not None and _alive(pid)
    finally:
        _reap(_sleeper_pid(tmp_path))
    assert took < 7, took
    assert rc == 21 and "SKM-WTA-TIMEOUT" in err and "SKT_WTA_TIMEOUT" in err, (rc, err)
    assert not alive, "wta's child outlived the deadline"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # a zombie reaped by nobody still answers kill(0); ask ps
    import subprocess
    st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(st) and not st.startswith("Z")


@pytest.mark.parametrize("raw", ["inf", "nan", "0", "-1", "soon"])
def test_c3_a_passthrough_deadline_that_is_not_finite_and_positive_is_a_usage_error(monkeypatch, raw):
    monkeypatch.setenv("SKT_WTA_TIMEOUT", raw)
    with pytest.raises(wta_mod.WtaUsageError) as e:
        wta_mod.passthrough_deadline()
    assert "SKT_WTA_TIMEOUT" in str(e.value)


# --------------------------------------------------------------------------- R2D-C6


@needs_real
@pytest.mark.parametrize("result", [{}, {"worktrees": None}, {"worktrees": {}}])
def test_c6_a_list_answer_without_its_worktrees_is_not_a_clean_bill(tmp_path, monkeypatch, capfd, result):
    """R2D-C6.sh: a list result with no worktrees read as 'none at risk'."""
    d = _doc(verb="list", result=result)
    project = _project(tmp_path, monkeypatch, _print(d))
    (project / ".git").mkdir()
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["list", "--store", str(project)])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err and "worktrees" in err, (rc, err)


@needs_real
def test_c6_status_with_a_list_result_of_the_wrong_shape_is_not_none_at_risk(tmp_path, monkeypatch):
    code = ("import json\n"
            "verb = [a for a in argv if not a.startswith('-')][0]\n"
            "res = {} if verb == 'list' else {'home': '/h'}\n"
            "print(json.dumps({'wta':1,'verb':verb,'outcome':'ok','exit_code':0,'cases':[],'result':res}))\n")
    project = _project(tmp_path, monkeypatch, code)
    (project / ".git").mkdir()
    _report, text = _status_text(project)
    lines = _worktrees_lines(text)
    assert "none at risk" not in lines and "SKM-WTA-DISAGREES" in lines, lines


# --------------------------------------------------------------------------- lower severity


@needs_real
def test_unknown_case_in_status_prints_the_re_pin_remedy_and_wtas_as_wtas(tmp_path, monkeypatch):
    unknown = {"id": "WTA-FROM-THE-FUTURE", "class": "refusal", "subject": "/x", "detail": "d",
               "remedy": "do the future thing"}
    d = _doc(outcome="refused", cases=[unknown])
    project = _project(tmp_path, monkeypatch, _print(d))
    _report, text = _status_text(project)
    lines = _worktrees_lines(text)
    assert "SKM-WTA-UNKNOWN-CASE" in lines and "skill-manager home shims" in lines, lines
    assert "wta's remedy: do the future thing" in lines, lines


def test_status_wta_off_says_not_checked(tmp_path, monkeypatch):
    monkeypatch.setenv("SKT_STATUS_WTA", "off")
    project = tmp_path / "project"
    (project / ".skill-manager" / "installed").mkdir(parents=True)
    (project / ".skill-manager" / "home.runtime.json").write_text("{}")
    _report, text = _status_text(project)
    lines = _worktrees_lines(text)
    assert "not checked" in lines and "SKT_STATUS_WTA" in lines, text


# --------------------------------------------------------------------------- announce (design §2.1, §7)

DIGEST = "7d3c0ffee0123456"
WARNING = ("This will permanently delete everything listed below. Nothing is kept and nothing can be restored. "
           "Any work you have not committed and pushed, or saved elsewhere, will be lost. wta does not check this "
           "for you.")


NOTE = ("For information only, not a guarantee: git's own `status --short` and `log --oneline @{u}..` for each "
        "worktree, printed for you to read. wta does not judge them.")


def _announcement(verb="close-out", **over):
    """An announcement in MRC-49's keys (wta/src/wta/plan.py ``announcement``)."""
    result = {
        "verb": verb,
        "plan": DIGEST,
        "delete": {"worktrees": [{"path": "/h/skills/a", "store": "/h/repos/a.git", "id": "a", "main": False,
                                  "state": "present", "locked": None, "branch": "refs/heads/home/h1/main"}],
                   "branches": [{"store": "/h/repos/a.git", "ref": "refs/heads/home/h1/main",
                                 "sha": "0123456789abcdef", "with_store": True}],
                   "stores": ["/h/repos/a.git"],
                   "records": [{"store": "/shared/repos/b.git", "home_id": "h1"}],
                   "directories": ["/h"]},
        "kept": [{"store": "/shared/repos/b.git", "ref": "refs/heads/home/h2/main", "sha": "fedcba9876543210",
                  "why": "in use by /other/skills/a"}],
        "notes": ["a note from the planner"],
        "warning": WARNING,
        "information": {"note": NOTE, "worktrees": [{"path": "/h/skills/a", "status": " M SKILL.md\n?? notes.txt",
                                                     "unpushed": "abc1234 wip"}]},
        "confirm": f"pass `--yes --plan {DIGEST}` to confirm you read what will be deleted",
        "text": "(the engine's own text)",
    }
    result.update(over)
    return {"wta": 1, "verb": verb, "outcome": "announced", "exit_code": 0, "cases": [], "result": result}


@needs_real
def test_announce_passthrough_renders_and_returns_exit_0(tmp_path, monkeypatch, capfd):
    d = _announcement()
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", str(project)])
    assert rc == 0, (rc, err)
    assert json.loads(out) == d, "stdout is wta's document, unchanged"
    for s in ("/h/skills/a", "refs/heads/home/h1/main at 0123456789abcdef", "/h/repos/a.git", "record",
              "home h1", "/shared/repos/b.git", "directory", "refs/heads/home/h2/main at fedcba9876543210",
              "in use by /other/skills/a", "a note from the planner", WARNING, NOTE, " M SKILL.md", "?? notes.txt",
              "abc1234 wip"):
        assert s in err, (s, err)
    last = err.strip().splitlines()[-1].strip()
    assert last == f"skt wta close-out --home {project} --yes --plan {DIGEST}", last


@needs_real
def test_announce_the_confirm_command_replaces_a_stale_yes_and_plan(tmp_path, monkeypatch, capfd):
    project = _project(tmp_path, monkeypatch, _print(_announcement()))
    rc, _out, err = _passthrough(project, monkeypatch, capfd,
                                 ["close-out", "--home", str(project), "--yes", "--plan", "sha256:old"])
    assert rc == 0, err
    last = err.strip().splitlines()[-1].strip()
    assert last == f"skt wta close-out --home {project} --yes --plan {DIGEST}", last


@needs_real
@pytest.mark.parametrize("drop", ["plan", "delete", "warning"])
def test_announce_without_its_plan_set_or_warning_is_disagrees(tmp_path, monkeypatch, capfd, drop):
    d = _announcement()
    del d["result"][drop]
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", str(project)])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err, (rc, err)


@needs_real
def test_announce_with_information_as_a_list_is_disagrees(tmp_path, monkeypatch, capfd):
    """MRC-49's information is an object (its note travels with it); a list is not its shape."""
    d = _announcement()
    d["result"]["information"] = d["result"]["information"]["worktrees"]
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", str(project)])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err and "information" in err, (rc, err)


@needs_real
def test_announce_carrying_a_refusal_is_disagrees(tmp_path, monkeypatch, capfd):
    d = _announcement()
    d["cases"] = [_first_of_class("refusal")]
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", str(project)])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err, (rc, err)


@needs_real
def test_announce_skt_never_offers_wta_a_stdin_to_wait_on(tmp_path, monkeypatch, capfd):
    code = "sys.stdin.read()\n" + _print(_announcement())
    project = _project(tmp_path, monkeypatch, code)
    t0 = time.monotonic()
    rc, _out, _err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", str(project)])
    assert rc == 0 and time.monotonic() - t0 < 8


def test_announce_confirm_command_is_quoted():
    cmd = wta_mod.confirm_command(["skt", "wta"], ["close-out", "--home", "/a b", "--plan=old", "--yes"], DIGEST)
    assert cmd == f"skt wta close-out --home '/a b' --yes --plan {DIGEST}", cmd


# --------------------------------------------------------------------------- MRC-49's cases


def _doc_for(cid: str, **over):
    c = {c.id: c for c in _real_catalog().WtaCase}[cid]
    outcome = {"refusal": "refused", "error": "error"}.get(c.case_class.label, "ok")
    d = {"wta": 1, "verb": "close-out", "outcome": outcome, "exit_code": c.case_class.exit_code,
         "cases": [{"id": cid, "class": c.case_class.label, "severity": c.severity.label, "title": c.title,
                    "subject": "/h", "detail": "d", "remedy": c.remedy}], "result": {}}
    d.update(over)
    return d


@needs_real
def test_mrc49_plan_changed_renders_the_new_announcement_and_keeps_its_code(tmp_path, monkeypatch, capfd):
    d = _doc_for("WTA-PLAN-CHANGED", result=_announcement()["result"])
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd,
                                 ["close-out", "--home", str(project), "--yes", "--plan", "0ld0ld0ld0ld0ld0"])
    assert rc == d["exit_code"] and rc != 0, (rc, err)
    assert err.strip().splitlines()[-1].strip().endswith(f"--yes --plan {DIGEST}"), err


@needs_real
def test_mrc49_plan_required_maps_like_any_case(tmp_path, monkeypatch, capfd):
    d = _doc_for("WTA-PLAN-REQUIRED")
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, out, _err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", str(project), "--yes"])
    assert rc == d["exit_code"] and rc != 0 and json.loads(out) == d


_DONE = {"verb": "close-out", "plan": DIGEST, "deleted": {"worktrees": ["/h/skills/a"], "branches": [], "stores": [],
                                                       "records": [], "directories": []},
         "kept": [], "notes": []}


@needs_real
def test_mrc49_step_failed_is_an_error_exit_21_never_ok(tmp_path, monkeypatch, capfd):
    """WTA-STEP-FAILED: a confirmed deletion stopped at a step -- error, 21, the case kept."""
    d = _doc_for("WTA-STEP-FAILED", result=dict(_DONE))
    assert d["outcome"] == "error" and d["exit_code"] == 21
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, out, _err = _passthrough(project, monkeypatch, capfd,
                                 ["close-out", "--home", str(project), "--yes", "--plan", DIGEST])
    assert rc == 21 and json.loads(out)["cases"][0]["id"] == "WTA-STEP-FAILED"
    ok = dict(d, outcome="ok", exit_code=0)  # the same case on an ok answer contradicts the catalog
    (tmp_path / "2").mkdir()
    project2 = _project(tmp_path / "2", monkeypatch, _print(ok))
    rc2, _out2, err2 = _passthrough(project2, monkeypatch, capfd, ["close-out", "--home", str(project2)])
    assert rc2 == 21 and "SKM-WTA-DISAGREES" in err2, (rc2, err2)


@needs_real
def test_mrc49_branch_kept_on_a_completed_deletion_is_reported_not_a_failure(tmp_path, monkeypatch, capfd):
    """WTA-BRANCH-KEPT (warning): the branch moved after the announce and was kept. The deletion
    completed: exit 0, and skt says which branch was kept."""
    d = _doc_for("WTA-BRANCH-KEPT", result=dict(_DONE, kept=[
        {"store": "/h/repos/a.git", "ref": "refs/heads/home/h1/main", "sha": "1111", "why": "moved"}]))
    d["cases"][0]["subject"] = "refs/heads/home/h1/main"
    assert d["outcome"] == "ok" and d["exit_code"] == 0
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, out, err = _passthrough(project, monkeypatch, capfd,
                                ["close-out", "--home", str(project), "--yes", "--plan", DIGEST])
    assert rc == 0, (rc, err)
    assert json.loads(out) == d
    assert "reported WTA-BRANCH-KEPT refs/heads/home/h1/main" in err, err
    assert "SKM-WTA" not in err, err


@needs_real
def test_mrc49_skt_close_out_announces_one_worktree_and_names_its_own_confirm_command(tmp_path, monkeypatch, capfd):
    d = _announcement()
    project = _project(tmp_path, monkeypatch, _print(d))
    monkeypatch.chdir(project)
    from skt import cli
    rc = cli.main(["close-out", "--worktree", "/h/skills/a"])
    _out, err = capfd.readouterr()
    assert rc == 0, err
    assert err.strip().splitlines()[-1].strip() == f"skt close-out --worktree /h/skills/a --yes --plan {DIGEST}"


@needs_real
def test_mrc49_status_shows_git_status_lines_as_information_not_at_risk(tmp_path, monkeypatch):
    code = ("import json\n"
            "verb = [a for a in argv if not a.startswith('-')][0]\n"
            f"print(json.dumps({_announcement()!r}))\n")
    project = _project(tmp_path, monkeypatch, code)
    _report, text = _status_text(project)
    lines = _worktrees_lines(text)
    assert "at risk" not in lines, lines
    assert "information" in lines and "?? notes.txt" in lines and "abc1234 wip" in lines, lines


@needs_real
def test_mrc49_real_engine_announces_and_deletes_nothing(tmp_path, monkeypatch, capfd):
    monkeypatch.setenv("SKT_WTA", str(REAL))
    project = tmp_path / "project"
    home = project / ".skill-manager"
    (home / "installed").mkdir(parents=True)
    (home / "home.runtime.json").write_text("{}")
    rc, out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", str(home)])
    assert rc == 0 and json.loads(out)["outcome"] == "announced", (rc, out, err)
    assert home.is_dir(), "an announcement deletes nothing"
    assert "--yes --plan " in err.strip().splitlines()[-1]
    rc2, out2, _ = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", str(home), "--yes"])
    assert rc2 != 0 and any(c["id"] == "WTA-PLAN-REQUIRED" for c in json.loads(out2)["cases"])
    assert home.is_dir()
