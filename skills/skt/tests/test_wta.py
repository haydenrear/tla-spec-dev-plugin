"""`skt wta` (MRC-33): locating the home's wta, the pass-through, `explain`, and
the risky-worktree lines of `skt status`.

Two kinds of wta are used:

* a FAKE wta project written into tmp_path, whose ``wta`` answers a canned
  JSON document and exit code (so skt's handling of every outcome is pinned
  without git), and whose catalog is a two-case ``cases.py``;
* the REAL wta from the skill-manager checkout this plugin sits in (found by
  walking up from this file, or ``$SKT_REAL_WTA``), driven against real git
  repositories in tmp_path. Skipped where no skill-manager checkout is near.

Nothing here reads or writes a real home: SKILL_MANAGER_HOME is cleared and
the operator root is pointed into tmp_path.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from skt import cli, status  # noqa: E402
from skt import wta as wta_mod  # noqa: E402


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.delenv("SKILL_MANAGER_HOME", raising=False)
    monkeypatch.delenv("SKILL_MANAGER_CLI", raising=False)
    monkeypatch.delenv("SKT_WTA", raising=False)
    monkeypatch.delenv("SKT_STATUS_WTA", raising=False)
    monkeypatch.setenv("SKT_ROOT_HOME", str(tmp_path / "fake-operator-root" / ".skill-manager"))


# --------------------------------------------------------------------------- fakes

FAKE_CASES = '''
from __future__ import annotations
import enum


class CaseClass(enum.Enum):
    REFUSAL = ("refusal", 20, "changed nothing")
    ERROR = ("error", 21, "could not complete")
    WARNING = ("warning", 0, "completed")

    def __init__(self, label, exit_code, meaning):
        self.label = label
        self.exit_code = exit_code
        self.meaning = meaning


class Severity(enum.Enum):
    DATA_LOSS = ("data-loss", "loss")
    CONFUSING = ("confusing", "confusing")
    UNTRUE_RECORD = ("untrue-record", "untrue")

    def __init__(self, label, meaning):
        self.label = label
        self.meaning = meaning


class WtaCase(enum.Enum):
    WT_LOCKED = ("WTA-WT-LOCKED", CaseClass.REFUSAL, Severity.DATA_LOSS, "the worktree is locked",
                 "a locked file exists", "NoSilentLoss", "Refuse to remove it.",
                 "Unlock it: `git -C <store> worktree unlock <checkout>`.", ("remove",), ("git:locked",))
    WT_RELATIVE_GITDIR = ("WTA-WT-RELATIVE-GITDIR", CaseClass.WARNING, Severity.CONFUSING, "relative links",
                          "relative gitdir", "RemediesRun", "Resolve them.", "Nothing.", ("show",), ("git:rel",))
    STEP_FAILED = ("WTA-STEP-FAILED", CaseClass.ERROR, Severity.UNTRUE_RECORD, "a step failed",
                   "a later step fails", "AnnouncedIsDeleted", "Stop; the rest is announced again.",
                   "Fix what the failed step names, then re-run the same command.", ("close-out",), ("op:step",))
    WT_BRANCH_CHECKED_OUT = ("WTA-WT-BRANCH-CHECKED-OUT", CaseClass.REFUSAL, Severity.DATA_LOSS,
                             "the branch is checked out elsewhere", "another worktree has it", "NoSilentLoss",
                             "Refuse.", "Switch the other worktree off it.", ("close-out",), ("git:twice",))
    # MRC-50: status asks only a wta of announce-then-confirm (its catalog has this case).
    PLAN_REQUIRED = ("WTA-PLAN-REQUIRED", CaseClass.REFUSAL, Severity.DATA_LOSS, "a bare --yes",
                     "--yes without --plan", "AnnouncedIsDeleted", "Delete nothing.",
                     "Run it without --yes, read the set, then pass --yes --plan <digest>.", ("close-out",),
                     ("design:announce",))

    def __init__(self, case_id, case_class, severity, title, trigger, invariant, effect, remedy,
                 operations, seeded_by):
        self.id = case_id
        self.case_class = case_class
        self.severity = severity
        self.title = title
        self.trigger = trigger
        self.invariant = invariant
        self.effect = effect
        self.remedy = remedy
        self.operations = operations
        self.seeded_by = seeded_by
'''

# The fake engine: answers the JSON in $FAKE_WTA_ANSWERS[<verb>] (a file of
# {verb: {"doc": ..., "exit": n}}), records its argv, exits with that code.
FAKE_CLI = '''
import json, os, subprocess, sys, time

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    log = os.environ.get("FAKE_WTA_LOG")
    if log:
        with open(log, "a") as fh:
            fh.write(json.dumps(argv) + "\\n")
    answers = json.load(open(os.environ["FAKE_WTA_ANSWERS"]))
    verb = argv[0] if argv else ""
    a = answers.get(verb) or answers["*"]
    if a.get("spawn"):  # a grandchild that outlives a plain kill of this process
        child = subprocess.Popen(["sleep", "60"])
        with open(a["spawn"], "a") as fh:
            fh.write(f"{child.pid}\\n")
    if a.get("sleep"):
        time.sleep(a["sleep"])
    sys.stdout.write(a["doc"] if isinstance(a["doc"], str) else json.dumps(a["doc"]))
    sys.stdout.write("\\n")
    return a["exit"]
'''


def make_fake_wta(root: Path, answers: dict) -> Path:
    pkg = root / "src" / "wta"
    pkg.mkdir(parents=True)
    (root / "pyproject.toml").write_text('[project]\nname = "wta"\nversion = "9.9.9"\ndependencies = []\n')
    (pkg / "__init__.py").write_text("")
    (pkg / "cli.py").write_text(FAKE_CLI)
    (pkg / "__main__.py").write_text("from wta.cli import main\nraise SystemExit(main())\n")
    (pkg / "cases.py").write_text(FAKE_CASES)
    (root / "answers.json").write_text(json.dumps(answers))
    return root


def doc(verb, outcome="ok", exit_code=0, cases=(), result=None):
    return {"wta": 1, "verb": verb, "outcome": outcome, "exit_code": exit_code,
            "cases": list(cases), "result": result or {}}


def case(cid, subject="", detail="", remedy="do the thing", klass="refusal", severity="data-loss"):
    return {"id": cid, "class": klass, "severity": severity, "title": cid.lower(),
            "subject": subject, "detail": detail, "remedy": remedy}


def make_home(root: Path) -> Path:
    home = root / ".skill-manager"
    (home / "installed").mkdir(parents=True)
    (home / "home.runtime.json").write_text("{}")
    return home


def pin(home: Path, cli_path: Path) -> None:
    """Write the line of the generated CLI shim that names the pinned build."""
    shim = home / "bin" / "cli" / "skill-manager"
    shim.parent.mkdir(parents=True, exist_ok=True)
    shim.write_text(textwrap.dedent(f"""\
        #!/usr/bin/env bash
        # skill-manager:cli-pin — generated by `skill-manager home shims`, do not edit.
        export SKILL_MANAGER_HOME="$home"
        cli="${{SKILL_MANAGER_CLI:-{cli_path}}}"
        exec "$cli" "$@"
        """))


def fake_checkout(tmp_path: Path, answers: dict) -> tuple[Path, Path]:
    """A skill-manager 'checkout' (launcher + fake wta/) and a home pinned to it."""
    checkout = tmp_path / "sm-checkout"
    checkout.mkdir()
    (checkout / "skill-manager").write_text("#!/bin/sh\n")
    make_fake_wta(checkout / "wta", answers)
    project = tmp_path / "project"
    project.mkdir()
    home = make_home(project)
    pin(home, checkout / "skill-manager")
    return checkout, home


# --------------------------------------------------------------------------- locate


def test_locate_follows_the_home_cli_pin_to_its_wta(tmp_path):
    checkout, home = fake_checkout(tmp_path, {"*": {"doc": doc("list"), "exit": 0}})
    found = wta_mod.locate(home)
    assert found.root == (checkout / "wta").resolve()
    assert "bin/cli/skill-manager pin" in found.found_by
    assert found.version() == "9.9.9"


def test_locate_follows_a_symlinked_launcher_to_the_real_checkout(tmp_path):
    checkout, home = fake_checkout(tmp_path, {"*": {"doc": doc("list"), "exit": 0}})
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "skill-manager").symlink_to(checkout / "skill-manager")
    pin(home, bindir / "skill-manager")
    assert wta_mod.locate(home).root == (checkout / "wta").resolve()


def test_skt_wta_env_overrides_the_pin(tmp_path, monkeypatch):
    _, home = fake_checkout(tmp_path, {"*": {"doc": doc("list"), "exit": 0}})
    other = make_fake_wta(tmp_path / "other-wta", {"*": {"doc": doc("list"), "exit": 0}})
    monkeypatch.setenv("SKT_WTA", str(other))
    found = wta_mod.locate(home)
    assert found.root == other.resolve() and found.found_by == "$SKT_WTA"


def test_an_skt_wta_that_is_not_a_wta_is_refused_not_passed_over(tmp_path, monkeypatch):
    _, home = fake_checkout(tmp_path, {"*": {"doc": doc("list"), "exit": 0}})
    monkeypatch.setenv("SKT_WTA", str(tmp_path / "nowhere"))
    with pytest.raises(wta_mod.WtaNotFound) as err:
        wta_mod.locate(home)
    assert "SKT_WTA=" in str(err.value)


def test_no_wta_is_a_clear_failure_skm_wta_unavailable_exit_21(tmp_path, monkeypatch, capsys):
    project = tmp_path / "project"
    project.mkdir()
    make_home(project)
    monkeypatch.chdir(project)
    rc = cli.main(["wta", "list", "--store", "x"])
    err = capsys.readouterr().err
    # MRC-46 (R2B-C11): skt's own 22 is gone; no wta is the client case SKM-WTA-UNAVAILABLE, exit 21.
    assert rc == wta_mod.CLIENT_EXIT == 21
    assert "SKM-WTA-UNAVAILABLE: skt wta: no wta found for the home" in err
    assert "checked: $SKT_WTA (unset)" in err
    assert "bin/cli/skill-manager (no CLI pin in it)" in err
    assert "remedy:" in err and "SKT_WTA" in err


def test_a_pin_with_no_wta_beside_it_names_the_pinned_build(tmp_path, monkeypatch, capsys):
    project = tmp_path / "project"
    project.mkdir()
    home = make_home(project)
    pin(home, tmp_path / "old-build" / "skill-manager")
    monkeypatch.chdir(project)
    assert cli.main(["wta", "--where"]) == 21
    assert "old-build/skill-manager (no wta/ beside it)" in capsys.readouterr().err


def test_the_client_exit_is_wtas_error_code_and_distinct_from_wterror():
    from skt import wt

    wterror = {wt._parse_failure("", c).exit_code for c in (3, 4, 7)}
    assert wterror == {3, 4, 7}
    assert wta_mod.CLIENT_EXIT == 21 and wta_mod.CLIENT_EXIT not in wterror


# --------------------------------------------------------------------------- pass-through


@pytest.mark.parametrize("exit_code,outcome", [(0, "ok"), (20, "refused"), (21, "error")])
def test_passthrough_returns_wta_exit_code_unchanged(tmp_path, monkeypatch, capfd, exit_code, outcome):
    # The case agrees with the outcome (MRC-50: skt checks the meaning, as Java does).
    cases = {0: [], 20: [case("WTA-WT-LOCKED", "/x")],
             21: [case("WTA-STEP-FAILED", "/x", klass="error", severity="untrue-record")]}[exit_code]
    answer = doc("remove", outcome, exit_code, cases)
    checkout, home = fake_checkout(tmp_path, {"*": {"doc": answer, "exit": exit_code}})
    log = tmp_path / "argv.log"
    monkeypatch.setenv("FAKE_WTA_ANSWERS", str(checkout / "wta" / "answers.json"))
    monkeypatch.setenv("FAKE_WTA_LOG", str(log))
    monkeypatch.chdir(home.parent)
    # --yes --plan: an ok remove is a confirmed one (run without --yes it must announce, MRC-52).
    argv = ["remove", "--checkout", "/x", "--gone", "--yes", "--plan", "p1"]
    rc = cli.main(["wta", *argv])
    out = capfd.readouterr().out
    assert rc == exit_code
    assert json.loads(out)["outcome"] == outcome
    # wta's own flags reach wta untouched (argparse never sees them).
    assert json.loads(log.read_text().splitlines()[0]) == argv


def test_wta_help_is_skts_and_names_the_catalog_page(capsys):
    assert cli.main(["wta"]) == 0
    out = capsys.readouterr().out
    assert "skt wta explain <case>" in out and "docs/wta-cases.md" in out and "SKM-WTA-UNAVAILABLE" in out


# --------------------------------------------------------------------------- explain


def test_explain_prints_the_catalog_entry_from_the_homes_wta(tmp_path, monkeypatch, capsys):
    _, home = fake_checkout(tmp_path, {"*": {"doc": doc("list"), "exit": 0}})
    monkeypatch.chdir(home.parent)
    assert cli.main(["wta", "explain", "wt-locked"]) == 0
    out = capsys.readouterr().out
    for want in ("id         WTA-WT-LOCKED", "class      refusal (exit 20)", "severity   data-loss",
                 "trigger    a locked file exists", "effect     Refuse to remove it.",
                 "remedy     Unlock it:", "docs/wta-cases.md"):
        assert want in out, want


def test_explain_json(tmp_path, monkeypatch, capsys):
    _, home = fake_checkout(tmp_path, {"*": {"doc": doc("list"), "exit": 0}})
    monkeypatch.chdir(home.parent)
    assert cli.main(["wta", "explain", "WTA-WT-LOCKED", "--json"]) == 0
    entry = json.loads(capsys.readouterr().out)
    assert entry["id"] == "WTA-WT-LOCKED" and entry["exit_code"] == 20 and entry["operations"] == ["remove"]


def test_explain_an_unknown_case_exits_2_with_suggestions(tmp_path, monkeypatch, capsys):
    _, home = fake_checkout(tmp_path, {"*": {"doc": doc("list"), "exit": 0}})
    monkeypatch.chdir(home.parent)
    assert cli.main(["wta", "explain", "locked"]) == wta_mod.UNKNOWN_CASE_EXIT == 2
    err = capsys.readouterr().err
    assert "did you mean: WTA-WT-LOCKED" in err


# --------------------------------------------------------------------------- status (fake)


def _status_with(tmp_path, monkeypatch, answers: dict):
    checkout, home = fake_checkout(tmp_path, answers)
    monkeypatch.setenv("FAKE_WTA_ANSWERS", str(checkout / "wta" / "answers.json"))
    monkeypatch.setenv("FAKE_WTA_LOG", str(tmp_path / "argv.log"))
    return home, status.collect(home.parent)


def test_status_lists_every_case_of_a_refused_close_out(tmp_path, monkeypatch):
    """MRC-46 (R2B-C1/C2): every case of a non-ok outcome is shown -- uncommitted work too."""
    co = doc("close-out", "refused", 20, [
        case("WTA-WT-LOCKED", "/h/skills/a", "locked: usb", "git -C /s worktree unlock /h/skills/a"),
        case("WTA-WT-BRANCH-CHECKED-OUT", "/h/skills/b"),
        case("WTA-FROM-A-NEWER-WTA", "/h"),                    # not in this fake catalog: unknown, still shown
    ])
    home, report = _status_with(tmp_path, monkeypatch, {"close-out": {"doc": co, "exit": 20}})
    block = report["worktrees"]
    assert [i["case"] for i in block["items"]] == ["WTA-WT-LOCKED", "WTA-WT-BRANCH-CHECKED-OUT"]
    assert [e["case"] for e in block["error_cases"]] == ["WTA-FROM-A-NEWER-WTA"]
    text = status.render_text(report)
    assert "worktrees  2 case(s) named (wta)" in text
    assert "  WTA-WT-LOCKED /h/skills/a — locked: usb" in text
    assert "    remedy: git -C /s worktree unlock /h/skills/a" in text
    assert report["schema"] == status.SCHEMA_VERSION == 7


def test_status_says_when_wta_cannot_answer(tmp_path, monkeypatch):
    home, report = _status_with(tmp_path, monkeypatch, {"*": {"doc": "Traceback: boom", "exit": 1}})
    assert report["worktrees"]["error"].startswith("wta close-out exited 1 without its JSON")
    assert "wta could not answer" in status.render_text(report)


def test_status_without_wta_says_not_checked(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    make_home(project)
    report = status.collect(project)
    assert report["worktrees"]["wta"] is None
    assert "worktrees  not checked: SKM-WTA-UNAVAILABLE: skt wta: no wta found" in status.render_text(report)


def test_status_wta_can_be_switched_off(tmp_path, monkeypatch):
    monkeypatch.setenv("SKT_STATUS_WTA", "off")
    _, report = _status_with(tmp_path, monkeypatch, {"*": {"doc": doc("x"), "exit": 0}})
    assert report["worktrees"]["not_checked"] == "SKT_STATUS_WTA=off"  # said, not dropped (MRC-50)
    assert not (tmp_path / "argv.log").exists()


# --------------------------------------------------------------------------- MRC-43 (step-2 review C1-C5)


def _git_project(home: Path) -> None:
    """Make the fake project look like a git checkout, so status asks `wta list` too."""
    (home.parent / ".git").mkdir()


def _status_text(tmp_path, monkeypatch, answers: dict):
    checkout, home = fake_checkout(tmp_path, answers)
    _git_project(home)
    monkeypatch.setenv("FAKE_WTA_ANSWERS", str(checkout / "wta" / "answers.json"))
    monkeypatch.setenv("FAKE_WTA_LOG", str(tmp_path / "argv.log"))
    report = status.collect(home.parent)
    return report, status.render_text(report)


def _argv_log(tmp_path) -> list[list[str]]:
    log = tmp_path / "argv.log"
    return [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []


def test_c1_reviewer_repro_a_list_document_without_result_does_not_crash_status(tmp_path, monkeypatch):
    """Step-2 review C1, the reviewer's fake: `list` answers ok with no "result" key."""
    report, text = _status_text(tmp_path, monkeypatch, {
        "close-out": {"doc": doc("close-out"), "exit": 0},
        "list": {"doc": {"wta": 1, "verb": "list", "outcome": "ok", "exit_code": 0, "cases": []}, "exit": 0},
    })
    block = report["worktrees"]
    assert block["error"] and "list" in block["error"], block
    assert "none at risk" not in text
    assert "wta could not answer" in text


@pytest.mark.parametrize("result", [
    None,
    "not a mapping",
    {"worktrees": "not a list"},
    {"worktrees": ["not a mapping"]},
    {"worktrees": [{"locked": "usb"}]},                       # no path
    {"worktrees": [{"path": "/w", "head": "not a mapping", "state": "present"}]},
    {"cannot_say": [{"ref": "refs/heads/x"}]},                 # no case id
    {"records": [{"readable": False}]},                        # no home_id
    {"worktrees": [{"path": None, "state": "missing"}]},
])
def test_c1_status_never_crashes_on_a_partial_list_document(tmp_path, monkeypatch, result):
    listing = {"wta": 1, "verb": "list", "outcome": "ok", "exit_code": 0, "cases": [], "result": result}
    report, text = _status_text(tmp_path, monkeypatch, {
        "close-out": {"doc": doc("close-out"), "exit": 0},
        "list": {"doc": listing, "exit": 0},
        "*": {"doc": doc("x"), "exit": 0},
    })
    assert report["worktrees"] is not None
    assert "none at risk" not in text, text


def test_c1_status_survives_a_wta_block_that_raises(tmp_path, monkeypatch):
    """status.py's own guard: whatever the wta block raises, the report still renders."""
    def boom(home, **_kw):
        raise KeyError("result")
    monkeypatch.setattr(wta_mod, "risky_worktrees", boom)
    _, home = fake_checkout(tmp_path, {"*": {"doc": doc("x"), "exit": 0}})
    report = status.collect(home.parent)
    assert "KeyError" in report["worktrees"]["error"]
    assert "wta could not answer" in status.render_text(report)


def test_c2_reviewer_repro_an_internal_error_is_not_none_at_risk(tmp_path, monkeypatch):
    """Step-2 review C2, the reviewer's FAKE=internal: close-out answers WTA-STEP-FAILED."""
    internal = doc("close-out", "error", 21, [case("WTA-STEP-FAILED", "close-out", "internal: KeyError",
                                                   "x", klass="error", severity="untrue-record")])
    report, text = _status_text(tmp_path, monkeypatch, {
        "close-out": {"doc": internal, "exit": 21},
        "list": {"doc": doc("list", result={"worktrees": []}), "exit": 0},
    })
    assert "none at risk" not in text
    assert "WTA-STEP-FAILED" in text and "internal: KeyError" in text
    assert "remedy: x" in text
    cases = [c["case"] for c in report["worktrees"]["error_cases"]]
    assert cases == ["WTA-STEP-FAILED"]


@pytest.mark.parametrize("cid,klass", [
    ("WTA-GIT-TOO-OLD", "error"),          # an error case skt's status list does not name
    ("WTA-FROM-A-NEWER-WTA", "refusal"),   # an id this home's catalog does not have
])
def test_c2_a_non_risky_error_or_unknown_case_is_shown_as_an_error(tmp_path, monkeypatch, cid, klass):
    answer = doc("close-out", "error" if klass == "error" else "refused", 21 if klass == "error" else 20,
                 [case(cid, "/h", "why", "do this", klass=klass)])
    report, text = _status_text(tmp_path, monkeypatch, {
        "close-out": {"doc": answer, "exit": answer["exit_code"]},
        "list": {"doc": doc("list", result={"worktrees": []}), "exit": 0},
    })
    assert "none at risk" not in text
    assert cid in text and "remedy: do this" in text


def test_c2_a_non_ok_outcome_with_no_case_is_an_error(tmp_path, monkeypatch):
    report, text = _status_text(tmp_path, monkeypatch, {
        "close-out": {"doc": doc("close-out", "error", 21, []), "exit": 21},
        "list": {"doc": doc("list", result={"worktrees": []}), "exit": 0},
    })
    assert "none at risk" not in text
    assert "close-out" in report["worktrees"]["error"]


def test_c2_a_refused_list_is_an_error_with_its_case(tmp_path, monkeypatch):
    refused = doc("list", "refused", 20, [case("WTA-WT-BRANCH-CHECKED-OUT", "/p", "a.txt", "commit it")])
    report, text = _status_text(tmp_path, monkeypatch, {
        "close-out": {"doc": doc("close-out"), "exit": 0},
        "list": {"doc": refused, "exit": 20},
    })
    assert "none at risk" not in text
    assert "WTA-WT-BRANCH-CHECKED-OUT" in text


def test_c4_status_never_runs_move_detect(tmp_path, monkeypatch):
    """C4: a missing worktree is reported as WTA-WT-MISSING with its remedy; move-detect (which
    takes the store lock and writes wta.lock) is the agent's to run, never status's."""
    listing = doc("list", result={"store": "/p/.git", "worktrees": [
        {"path": "/wts/gone", "state": "missing", "head": {"sha": "abc"}}]})
    report, text = _status_text(tmp_path, monkeypatch, {
        "close-out": {"doc": doc("close-out"), "exit": 0},
        "list": {"doc": listing, "exit": 0},
        "*": {"doc": doc("move-detect", result={"registrations": []}), "exit": 0},
    })
    verbs = [a[0] for a in _argv_log(tmp_path)]
    assert "move-detect" not in verbs, verbs
    assert set(verbs) <= {"close-out", "list"}, verbs
    # MRC-50: close-out without --yes announces (deletes nothing); --check/--offline/--fast are gone.
    assert _argv_log(tmp_path)[verbs.index("close-out")][:2] == ["close-out", "--home"]
    assert not {"--check", "--offline", "--fast", "--yes"} & set(_argv_log(tmp_path)[verbs.index("close-out")])
    missing = [i for i in report["worktrees"]["items"] if i["case"] == "WTA-WT-MISSING"]
    assert missing and missing[0]["subject"] == "/wts/gone"
    assert "WTA-WT-MISSING /wts/gone" in text


def test_c3_one_total_budget_across_every_wta_call(tmp_path, monkeypatch):
    """C3: every call shares one deadline; two slow answers do not cost two timeouts."""
    monkeypatch.setenv("SKT_STATUS_WTA_BUDGET", "1.5")
    import time as _t
    start = _t.monotonic()
    report, text = _status_text(tmp_path, monkeypatch, {
        "close-out": {"doc": doc("close-out"), "exit": 0, "sleep": 6},
        "list": {"doc": doc("list", result={"worktrees": []}), "exit": 0, "sleep": 6},
    })
    elapsed = _t.monotonic() - start
    assert elapsed < 4, elapsed
    assert report["worktrees"]["error"] and "1.5" in report["worktrees"]["error"]
    assert "none at risk" not in text


def test_c3_a_timed_out_wta_leaves_no_process_behind(tmp_path, monkeypatch):
    monkeypatch.setenv("SKT_STATUS_WTA_BUDGET", "1")
    pids = tmp_path / "pids"
    report, _ = _status_text(tmp_path, monkeypatch, {
        "*": {"doc": doc("close-out"), "exit": 0, "sleep": 30, "spawn": str(pids)},
    })
    import time as _t
    _t.sleep(0.3)
    for pid in [int(p) for p in pids.read_text().split()]:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        # a zombie we are not the parent of still answers kill(0); ask ps
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        assert not state or state.startswith("Z"), f"wta's child {pid} outlived the timeout ({state})"


def test_c5_locate_finds_the_release_layout_share_wta(tmp_path):
    """C5: a release tarball is <stage>/bin/skill-manager + <stage>/share/wta (MRC-44)."""
    stage = tmp_path / "skill-manager-9.9.9"
    (stage / "bin").mkdir(parents=True)
    (stage / "bin" / "skill-manager").write_text("#!/bin/sh\n")
    make_fake_wta(stage / "share" / "wta", {"*": {"doc": doc("list"), "exit": 0}})
    project = tmp_path / "project"
    project.mkdir()
    home = make_home(project)
    pin(home, stage / "bin" / "skill-manager")
    assert wta_mod.locate(home).root == (stage / "share" / "wta").resolve()


def test_c5_locate_finds_share_wta_through_a_brew_symlink(tmp_path):
    stage = tmp_path / "Cellar" / "skill-manager" / "9.9.9" / "libexec"
    (stage / "bin").mkdir(parents=True)
    (stage / "bin" / "skill-manager").write_text("#!/bin/sh\n")
    make_fake_wta(stage / "share" / "wta", {"*": {"doc": doc("list"), "exit": 0}})
    prefix_bin = tmp_path / "prefix" / "bin"
    prefix_bin.mkdir(parents=True)
    (prefix_bin / "skill-manager").symlink_to(stage / "bin" / "skill-manager")
    project = tmp_path / "project"
    project.mkdir()
    home = make_home(project)
    pin(home, prefix_bin / "skill-manager")
    assert wta_mod.locate(home).root == (stage / "share" / "wta").resolve()


# --------------------------------------------------------------------------- the real wta


def _real_wta() -> Path | None:
    env = os.environ.get("SKT_REAL_WTA") or os.environ.get("SKT_WTA")
    if env:
        return Path(env)
    for parent in Path(__file__).resolve().parents:
        for cand in (parent / "engine/skill-manager/wta", parent / "wta"):
            if (cand / "src/wta/cli.py").is_file() and (cand / "catalog/cases.yaml").is_file():
                return cand
    return None


REAL = _real_wta()
needs_real = pytest.mark.skipif(REAL is None, reason="no skill-manager checkout with wta/ near this plugin")


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def commit(repo: Path, name: str, content: str | None = None):
    (repo / name).write_text(name if content is None else content)
    git("add", "-A", cwd=repo)
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", name, cwd=repo)


@needs_real
def test_real_explain_reads_the_shipped_catalog(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("SKT_WTA", str(REAL))
    monkeypatch.chdir(tmp_path)
    found = wta_mod.locate(None)
    ids = [c.id for c in found.catalog().WtaCase]
    assert len(ids) >= 36 and "WTA-WT-MOVED" in ids and "WTA-PLAN-REQUIRED" in ids and "WTA-NOT-INSTALLED" in ids
    assert cli.main(["wta", "explain", "WTA-WT-MISSING"]) == 0
    out = capsys.readouterr().out
    assert "move-detect" in out and "severity" in out


@needs_real
def test_real_passthrough_refusal_is_exit_20(monkeypatch, capfd, tmp_path):
    monkeypatch.setenv("SKT_WTA", str(REAL))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["wta", "list"]) == 20
    out = json.loads(capfd.readouterr().out)
    assert out["cases"][0]["id"] == "WTA-USAGE-INVALID"


def _tree_state(root: Path) -> dict[str, tuple[int, int]]:
    """Every file under ``root`` with its size and mtime: equal before and after = nothing written."""
    out = {}
    for p in sorted(root.rglob("*")):
        try:
            st = p.lstat()
        except OSError:
            continue
        out[str(p.relative_to(root))] = (st.st_size, st.st_mtime_ns)
    return out


@needs_real
def test_real_status_shows_locked_and_missing_and_git_information_and_deletes_nothing(tmp_path, monkeypatch):
    """A project repository with a home and five ticket worktrees: status names the locked and the
    missing ones with their remedies, and shows git's own lines for the rest as information --
    never "at risk" -- and deletes nothing (MRC-50: close-out without --yes only announces)."""
    checkout = tmp_path / "sm"
    checkout.mkdir()
    (checkout / "skill-manager").write_text("#!/bin/sh\n")
    (checkout / "wta").symlink_to(REAL)
    project = tmp_path / "project"
    project.mkdir()
    git("init", "-q", "-b", "main", cwd=project)
    commit(project, "README")
    commit(project, ".gitignore", ".skill-manager/\n")
    home = make_home(project)
    pin(home, checkout / "skill-manager")
    wts = tmp_path / "wts"
    for name in ("locked", "missing", "moved", "detached", "dirty"):
        git("worktree", "add", "-q", "-b", f"t/{name}", str(wts / name), cwd=project)
    git("worktree", "lock", "--reason", "on usb", str(wts / "locked"), cwd=project)
    shutil.rmtree(wts / "missing")
    (wts / "moved").rename(wts / "moved-here")
    git("checkout", "-q", "--detach", cwd=wts / "detached")
    commit(wts / "detached", "only-here")
    (wts / "dirty" / "README").write_text("edited")

    report = status.collect(project)
    assert (wts / "dirty" / "README").read_text() == "edited", "nothing was deleted"
    assert (wts / "detached").is_dir() and (wts / "locked").is_dir() and home.is_dir()
    assert not (project / ".git" / "wta.lock").exists()
    block = report["worktrees"]
    assert block["wta"] == str(REAL.resolve()) and block["error"] is None, block
    assert block["announces"] is True
    by_case = {}
    for i in block["items"]:
        by_case.setdefault(i["case"], []).append(i)
    assert any(i["subject"].endswith("wts/locked") and "on usb" in i["detail"]
               for i in by_case["WTA-WT-LOCKED"]), by_case
    assert any(i["subject"].endswith("wts/missing") for i in by_case["WTA-WT-MISSING"]), by_case
    # A moved worktree is, to a read-only status, missing; its remedy is move-detect (C4).
    assert any(i["subject"].endswith("wts/moved") for i in by_case["WTA-WT-MISSING"]), by_case
    assert any("move-detect" in i["remedy"] for i in by_case["WTA-WT-MISSING"]), by_case
    for i in block["items"]:
        assert i["remedy"], i
        assert "<store>" not in i["remedy"]
    info = {Path(i["path"]).name: i for i in block["information"]}
    assert "M README" in " ".join(info["dirty"]["status"]), info
    text = status.render_text(report)
    assert "at risk" not in text
    assert "information only, not a guarantee" in text
    assert "  WTA-WT-LOCKED " in text


@needs_real
def test_real_catalog_has_every_area_and_severity_the_status_filter_names():
    """The filter's areas and harmless labels are the shipped catalog's (catches a rename)."""
    cases = list(wta_mod.Wta(REAL.resolve(), "test").catalog().WtaCase)
    areas = {c.id.split("-")[1] for c in cases}
    assert set(wta_mod.SHOWN_AREAS) <= areas, set(wta_mod.SHOWN_AREAS) - areas
    assert set(wta_mod.HARMLESS_SEVERITIES) <= {c.severity.label for c in cases}
    assert set(wta_mod.HARMLESS_CLASSES) <= {c.case_class.label for c in cases}
