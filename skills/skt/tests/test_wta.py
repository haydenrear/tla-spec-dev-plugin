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
    WARNING = ("warning", 0, "completed")

    def __init__(self, label, exit_code, meaning):
        self.label = label
        self.exit_code = exit_code
        self.meaning = meaning


class Severity(enum.Enum):
    DATA_LOSS = ("data-loss", "loss")
    CONFUSING = ("confusing", "confusing")

    def __init__(self, label, meaning):
        self.label = label
        self.meaning = meaning


class WtaCase(enum.Enum):
    WT_LOCKED = ("WTA-WT-LOCKED", CaseClass.REFUSAL, Severity.DATA_LOSS, "the worktree is locked",
                 "a locked file exists", "NoSilentLoss", "Refuse to remove it.",
                 "Unlock it: `git -C <store> worktree unlock <checkout>`.", ("remove",), ("git:locked",))
    WT_RELATIVE_GITDIR = ("WTA-WT-RELATIVE-GITDIR", CaseClass.WARNING, Severity.CONFUSING, "relative links",
                          "relative gitdir", "RemediesRun", "Resolve them.", "Nothing.", ("show",), ("git:rel",))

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
import json, os, sys

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    log = os.environ.get("FAKE_WTA_LOG")
    if log:
        with open(log, "a") as fh:
            fh.write(json.dumps(argv) + "\\n")
    answers = json.load(open(os.environ["FAKE_WTA_ANSWERS"]))
    verb = argv[0] if argv else ""
    a = answers.get(verb) or answers["*"]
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


def case(cid, subject="", detail="", remedy="do the thing", klass="refusal"):
    return {"id": cid, "class": klass, "severity": "data-loss", "title": cid.lower(),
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


def test_no_wta_is_a_clear_failure_with_exit_22(tmp_path, monkeypatch, capsys):
    project = tmp_path / "project"
    project.mkdir()
    make_home(project)
    monkeypatch.chdir(project)
    rc = cli.main(["wta", "list", "--store", "x"])
    err = capsys.readouterr().err
    assert rc == wta_mod.WTA_NOT_FOUND_EXIT == 22
    assert "no wta found for the home" in err
    assert "checked: $SKT_WTA (unset)" in err
    assert "bin/cli/skill-manager (no CLI pin in it)" in err
    assert "fix:" in err and "SKT_WTA" in err


def test_a_pin_with_no_wta_beside_it_names_the_pinned_build(tmp_path, monkeypatch, capsys):
    project = tmp_path / "project"
    project.mkdir()
    home = make_home(project)
    pin(home, tmp_path / "old-build" / "skill-manager")
    monkeypatch.chdir(project)
    assert cli.main(["wta", "--where"]) == 22
    assert "old-build/skill-manager (no wta/ beside it)" in capsys.readouterr().err


def test_the_exit_codes_are_distinct_from_wterror_and_wta():
    from skt import wt

    wterror = {wt._parse_failure("", c).exit_code for c in (3, 4, 7)}
    assert wterror == {3, 4, 7}
    assert wta_mod.WTA_NOT_FOUND_EXIT not in wterror | {0, 20, 21}


# --------------------------------------------------------------------------- pass-through


@pytest.mark.parametrize("exit_code,outcome", [(0, "ok"), (20, "refused"), (21, "error")])
def test_passthrough_returns_wta_exit_code_unchanged(tmp_path, monkeypatch, capfd, exit_code, outcome):
    answer = doc("remove", outcome, exit_code, [case("WTA-WT-LOCKED", "/x")] if exit_code else [])
    checkout, home = fake_checkout(tmp_path, {"*": {"doc": answer, "exit": exit_code}})
    log = tmp_path / "argv.log"
    monkeypatch.setenv("FAKE_WTA_ANSWERS", str(checkout / "wta" / "answers.json"))
    monkeypatch.setenv("FAKE_WTA_LOG", str(log))
    monkeypatch.chdir(home.parent)
    rc = cli.main(["wta", "remove", "--checkout", "/x", "--gone"])
    out = capfd.readouterr().out
    assert rc == exit_code
    assert json.loads(out)["outcome"] == outcome
    # wta's own flags reach wta untouched (argparse never sees them).
    assert json.loads(log.read_text().splitlines()[0]) == ["remove", "--checkout", "/x", "--gone"]


def test_wta_help_is_skts_and_names_the_catalog_page(capsys):
    assert cli.main(["wta"]) == 0
    out = capsys.readouterr().out
    assert "skt wta explain <case>" in out and "docs/wta-cases.md" in out and "22" in out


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


def test_status_lists_only_risky_cases_from_close_out(tmp_path, monkeypatch):
    co = doc("close-out", "refused", 20, [
        case("WTA-WT-LOCKED", "/h/skills/a", "locked: usb", "git -C /s worktree unlock /h/skills/a"),
        case("WTA-WORK-UNCOMMITTED", "/h/skills/b"),          # work in progress: not "at risk"
        case("WTA-HOME-OPERATOR-FILE", "/h"),                  # operator files: not a worktree state
    ])
    home, report = _status_with(tmp_path, monkeypatch, {"close-out": {"doc": co, "exit": 20}})
    block = report["worktrees"]
    assert [i["case"] for i in block["items"]] == ["WTA-WT-LOCKED"]
    text = status.render_text(report)
    assert "worktrees  1 at risk (wta)" in text
    assert "  WTA-WT-LOCKED /h/skills/a — locked: usb" in text
    assert "    remedy: git -C /s worktree unlock /h/skills/a" in text
    assert report["schema"] == status.SCHEMA_VERSION == 6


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
    assert "worktrees  not checked: skt wta: no wta found" in status.render_text(report)


def test_status_wta_can_be_switched_off(tmp_path, monkeypatch):
    monkeypatch.setenv("SKT_STATUS_WTA", "off")
    _, report = _status_with(tmp_path, monkeypatch, {"*": {"doc": doc("x"), "exit": 0}})
    assert report["worktrees"] is None
    assert not (tmp_path / "argv.log").exists()


# --------------------------------------------------------------------------- the real wta


def _real_wta() -> Path | None:
    env = os.environ.get("SKT_REAL_WTA")
    if env:
        return Path(env)
    for parent in Path(__file__).resolve().parents:
        cand = parent / "wta"
        if (cand / "src" / "wta" / "cli.py").is_file() and (cand / "catalog" / "cases.yaml").is_file():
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
    assert len(ids) >= 52 and "WTA-WT-MOVED" in ids and "WTA-NOT-INSTALLED" in ids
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


@needs_real
def test_real_status_shows_locked_missing_moved_and_detached_with_work(tmp_path, monkeypatch):
    """A project repository with a home and four ticket worktrees in risky states."""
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
    for name in ("locked", "missing", "moved", "detached", "fine"):
        git("worktree", "add", "-q", "-b", f"t/{name}", str(wts / name), cwd=project)
    git("worktree", "lock", "--reason", "on usb", str(wts / "locked"), cwd=project)
    shutil.rmtree(wts / "missing")
    (wts / "moved").rename(wts / "moved-here")
    git("checkout", "-q", "--detach", cwd=wts / "detached")
    commit(wts / "detached", "only-here")

    report = status.collect(project)
    block = report["worktrees"]
    assert block["wta"] == str(REAL.resolve()) and block["error"] is None, block
    by_case = {}
    for i in block["items"]:
        by_case.setdefault(i["case"], []).append(i)
    assert any(i["subject"].endswith("wts/locked") and "on usb" in i["detail"]
               for i in by_case["WTA-WT-LOCKED"]), by_case
    assert any(i["subject"].endswith("wts/missing") for i in by_case["WTA-WT-MISSING"]), by_case
    assert any(i["subject"].endswith("wts/moved") and "moved-here" in i["detail"]
               for i in by_case["WTA-WT-MOVED"]), by_case
    assert by_case["WTA-WORK-DETACHED-COMMITS"], by_case
    assert not any("wts/fine" in i["subject"] for i in block["items"])
    for i in block["items"]:
        assert i["remedy"], i
        assert "<store>" not in i["remedy"]
    text = status.render_text(report)
    assert "at risk (wta) — explain any with: skt wta explain <case>" in text
    assert "  WTA-WT-LOCKED " in text
