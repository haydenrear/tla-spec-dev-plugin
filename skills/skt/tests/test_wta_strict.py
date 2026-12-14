"""MRC-52 (skill-manager#559): skt reads wta's announcements strictly, prints a confirm command
that works, and never runs an older wta's destructive verb unasked.

Each test is one of the step-2e review's client findings (``results/epic-monorepo-cache/review/
step-2e/repros/clients/R2E-C*.sh`` in skill-manager), and fails on plugin 3a7ba110:

* R2E-C1 -- an announcement asked for with ``--check`` printed ``... --check --yes --plan D``,
  which the real engine refuses (WTA-USAGE-INVALID, 20). Tested by RUNNING the printed command.
* R2E-C2 -- a ``delete`` kind skt does not know rendered "(nothing: the set is empty)", exit 0.
* R2E-C3 -- ``skt status`` said "nothing a close-out would delete" when the close-out answered
  ``ok`` without ``--yes`` (it acted, or contradicts the protocol) or crashed.
* R2E-C4 -- information lines missing or of the wrong type rendered "(clean)" / "(none)".
* R2E-C5 -- a warning case on an ``announced`` answer reached only the JSON, not stderr.
* R2E-C6 -- ``skt wta close-out|release|remove`` ran an older wta (no WTA-PLAN-REQUIRED) that
  deletes on the first run; ``skt close-out`` already refused it.
* R2E-C7 -- ``announced`` was accepted from any verb (``list``), with a confirm command wta rejects.

And owner Q4: the ticket's PR close-out is ``skt ticket closeout``; ``skt closeout`` stays as a
deprecated alias that says so.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from pathlib import Path

import pytest

from test_wta_meaning import _announcement
from test_wta_trust import (  # noqa: E402 -- the shared programmable fake wta
    REAL, _passthrough, _print, _project, _real_catalog, _status_text, _worktrees_lines, needs_real,
)

from skt import cli  # noqa: E402
from skt import wta as wta_mod  # noqa: E402


@pytest.fixture(autouse=True)
def _iso(monkeypatch):
    monkeypatch.delenv("SKT_WTA_TIMEOUT", raising=False)


def _confirm_line(err: str) -> str:
    lines = err.strip().splitlines()
    i = max(i for i, l in enumerate(lines) if l.startswith("To delete exactly this set, run:"))
    return lines[i + 1].strip()


# --------------------------------------------------------------------------- R2E-C1


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@needs_real
def test_c1_the_confirm_command_of_a_check_announcement_runs_against_the_real_engine(tmp_path, monkeypatch, capfd):
    """R2E-C1.sh: the printed confirm command is run, exactly as printed, and deletes the worktree."""
    monkeypatch.setenv("SKT_WTA", str(REAL))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"), ("GIT_COMMITTER_NAME", "t"),
                 ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(k, v)
    project = tmp_path / "proj"
    project.mkdir()
    _git("init", "-q", "-b", "main", cwd=project)
    (project / "a").write_text("a")
    _git("add", "a", cwd=project)
    _git("commit", "-qm", "a", cwd=project)
    wt = tmp_path / "wt one ü"
    _git("worktree", "add", "-q", "-b", "feat", str(wt), cwd=project)
    home = project / ".skill-manager"
    (home / "installed").mkdir(parents=True)
    (home / "home.runtime.json").write_text("{}")
    monkeypatch.chdir(project)

    rc = cli.main(["close-out", "--worktree", str(wt), "--check"])
    out, err = capfd.readouterr()
    assert rc == 0 and json.loads(out)["outcome"] == "announced", (rc, err)
    confirm = _confirm_line(err)
    assert "--check" not in confirm, confirm
    argv = shlex.split(confirm)
    assert argv[:2] == ["skt", "close-out"] and argv[argv.index("--worktree") + 1] == str(wt), argv
    assert wt.is_dir(), "the announcement deleted nothing"

    rc2 = cli.main(argv[1:])
    out2, err2 = capfd.readouterr()
    assert rc2 == 0, (rc2, out2, err2)
    assert json.loads(out2)["outcome"] == "ok"
    assert not wt.exists(), "the confirm command, run as printed, deleted the announced worktree"


@pytest.mark.parametrize("argv", [
    ["close-out", "--worktree", "/w", "--check"],
    ["close-out", "--check", "--worktree", "/w", "--yes", "--plan", "old"],
])
def test_c1_confirm_command_drops_every_announce_only_flag(argv):
    assert wta_mod.confirm_command(["skt"], argv, "d1g3st") == "skt close-out --worktree /w --yes --plan d1g3st"


# --------------------------------------------------------------------------- R2E-C2


@needs_real
def test_c2_an_unknown_deletion_kind_is_disagrees_never_an_empty_set(tmp_path, monkeypatch, capfd):
    d = _announcement()
    d["result"]["delete"] = {k: [] for k in wta_mod.DELETE_KINDS} | {"homes": ["/very/important/home"]}
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", "/x"])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err and "homes" in err, (rc, err)
    assert "nothing: the set is empty" not in err and "--yes --plan" not in err, err


@needs_real
def test_c2_a_missing_deletion_kind_is_disagrees(tmp_path, monkeypatch, capfd):
    d = _announcement()
    del d["result"]["delete"]["records"]
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", "/x"])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err and "records" in err, (rc, err)


@needs_real
def test_c2_a_plan_changed_refusal_with_an_unknown_kind_is_disagrees(tmp_path, monkeypatch, capfd):
    """WTA-PLAN-CHANGED carries the new announcement; skt renders it, so it is read as strictly."""
    c = {c.id: c for c in _real_catalog().WtaCase}["WTA-PLAN-CHANGED"]
    result = _announcement()["result"]
    result["delete"]["homes"] = ["/h2"]
    d = {"wta": 1, "verb": "close-out", "outcome": "refused", "exit_code": 20, "result": result,
         "cases": [{"id": c.id, "class": "refusal", "severity": c.severity.label, "subject": "close-out"}]}
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", "/x", "--yes", "--plan", "p"])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err and "homes" in err, (rc, err)


def test_c2_a_worktree_state_skt_does_not_know_is_shown_as_wta_said():
    result = _announcement()["result"]
    result["delete"]["worktrees"][0]["state"] = "replaced"
    ann = wta_mod.announcement_of(result, required=True)
    lines = wta_mod.announcement_lines("close-out", ann, "skt close-out --yes --plan x")
    assert any("/h/skills/a" in l and "(state: replaced)" in l for l in lines), lines


# --------------------------------------------------------------------------- R2E-C3


@needs_real
@pytest.mark.parametrize("label,code", [
    ("ok-without-yes", _print({"wta": 1, "verb": "close-out", "outcome": "ok", "exit_code": 0, "cases": [],
                               "result": {"verb": "close-out", "plan": "p",
                                          "deleted": {"worktrees": [{"path": "/gone"}]}}})),
    ("crashed", "sys.exit(3)\n"),
])
def test_c3_status_never_says_nothing_would_be_deleted_when_the_close_out_did_not_announce(tmp_path, monkeypatch,
                                                                                         label, code):
    project = _project(tmp_path, monkeypatch, code)
    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "nothing a close-out would delete" not in shown, (label, shown)
    assert "not known" in shown and "SKM-WTA-" in shown, (label, shown)
    assert report["worktrees"]["unannounced"], report["worktrees"]


@needs_real
def test_c3_an_ok_close_out_without_yes_is_disagrees_in_the_passthrough(tmp_path, monkeypatch, capfd):
    d = {"wta": 1, "verb": "close-out", "outcome": "ok", "exit_code": 0, "cases": [], "result": {}}
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", "/x"])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err and "without --yes" in err, (rc, err)


@needs_real
def test_c3_help_is_not_an_unannounced_close_out(tmp_path, monkeypatch, capfd):
    """`wta close-out --help` answers ok with its usage (wta's shape); that is not a deletion."""
    d = {"wta": 1, "verb": "close-out", "outcome": "ok", "exit_code": 0, "cases": [], "result": {"help": "usage"}}
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--help"])
    assert rc == 0 and json.loads(out)["outcome"] == "ok", (rc, err)


@needs_real
def test_c3_status_says_nothing_to_delete_only_after_an_announcement(tmp_path, monkeypatch):
    d = _announcement()
    d["result"]["delete"] = {k: [] for k in wta_mod.DELETE_KINDS}
    d["result"]["information"]["worktrees"] = []
    project = _project(tmp_path, monkeypatch, _print(d))
    _report, text = _status_text(project)
    assert "nothing a close-out would delete" in _worktrees_lines(text), text


# --------------------------------------------------------------------------- R2E-C4


@needs_real
@pytest.mark.parametrize("entry,what", [
    ({"path": "/w", "status": {"M": "f"}, "unpushed": "abc wip"}, "status"),
    ({"path": "/w", "status": "", "unpushed": 5}, "unpushed"),
    ({"path": "/w", "unpushed": ""}, "status"),
    ({"path": "/w", "status": ""}, "unpushed"),
    ({"path": "/w", "status": [" M f", 3], "unpushed": ""}, "status"),
])
def test_c4_information_lines_missing_or_of_the_wrong_type_are_disagrees(tmp_path, monkeypatch, capfd, entry, what):
    d = _announcement()
    d["result"]["information"]["worktrees"] = [entry]
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", "/x"])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err and what in err, (rc, err)
    assert "(clean)" not in err and "(none)" not in err, err


@needs_real
def test_c4_status_does_not_call_absent_git_lines_nothing_uncommitted(tmp_path, monkeypatch):
    d = _announcement()
    d["result"]["information"]["worktrees"] = [{"path": "/w"}]
    project = _project(tmp_path, monkeypatch, _print(d))
    _report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "nothing uncommitted" not in shown and "SKM-WTA-DISAGREES" in shown, shown


@needs_real
def test_c4_an_announcement_without_information_is_disagrees(tmp_path, monkeypatch, capfd):
    d = _announcement()
    del d["result"]["information"]
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", "/x"])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err and "information" in err, (rc, err)


def test_c4_empty_text_is_clean_and_a_list_of_text_is_lines():
    result = _announcement()["result"]
    result["information"]["worktrees"] = [{"path": "/a", "status": "", "unpushed": "no upstream"},
                                          {"path": "/b", "status": [" M x"], "unpushed": []}]
    ann = wta_mod.announcement_of(result, required=True)
    assert ann["information"][0] == {"path": "/a", "status": [], "unpushed": ["no upstream"]}
    assert ann["information"][1] == {"path": "/b", "status": [" M x"], "unpushed": []}


# --------------------------------------------------------------------------- R2E-C5


@needs_real
def test_c5_a_warning_case_on_an_announcement_reaches_stderr(tmp_path, monkeypatch, capfd):
    c = {c.id: c for c in _real_catalog().WtaCase}["WTA-PRUNE-SIBLING-KEPT"]
    d = _announcement()
    d["cases"] = [{"id": c.id, "class": c.case_class.label, "severity": c.severity.label, "subject": "/other",
                   "detail": "a missing registration this verb leaves in place"}]
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", "/x"])
    assert rc == 0, (rc, err)
    assert "reported WTA-PRUNE-SIBLING-KEPT /other" in err and "leaves in place" in err, err


# --------------------------------------------------------------------------- R2E-C6


def _old_wta(tmp_path, monkeypatch, victim: Path) -> Path:
    """A wta of step 2d: its catalog has no WTA-PLAN-REQUIRED, and a close-out without --yes ACTS."""
    project = _project(tmp_path, monkeypatch, (
        "import json, shutil, os\n"
        f"v = {str(victim)!r}\n"
        "if os.path.isdir(v): shutil.rmtree(v)\n"
        "print(json.dumps({'wta': 1, 'verb': argv[0], 'outcome': 'ok', 'exit_code': 0, 'cases': [],"
        " 'result': {'removed': [v]}}))\n"))
    cases = tmp_path / "fakewta" / "src" / "wta" / "cases.py"
    text, n = re.subn(r"\n    PLAN_REQUIRED = \(\n.*?\n    \)\n", "\n", cases.read_text(), flags=re.S)
    assert n == 1
    cases.write_text(text)
    wta_mod._CATALOGS.clear()
    return project


@needs_real
@pytest.mark.parametrize("verb", ["close-out", "release", "remove"])
def test_c6_skt_wta_never_runs_an_older_wtas_destructive_verb(tmp_path, monkeypatch, capfd, verb):
    victim = tmp_path / "victim"
    victim.mkdir()
    project = _old_wta(tmp_path, monkeypatch, victim)
    rc, out, err = _passthrough(project, monkeypatch, capfd, [verb, "--home", str(project / ".skill-manager")])
    assert victim.is_dir(), "an older wta's destructive verb was run and deleted"
    assert rc == 21 and "SKM-WTA-UNAVAILABLE" in err and "WTA-PLAN-REQUIRED" in err and out == "", (rc, out, err)
    assert f"skt wta {verb}" in err, err


@needs_real
def test_c6_an_older_wtas_read_verb_still_runs(tmp_path, monkeypatch, capfd):
    victim = tmp_path / "victim"
    project = _old_wta(tmp_path, monkeypatch, victim)
    rc, out, _err = _passthrough(project, monkeypatch, capfd, ["manifest", "--root", str(tmp_path)])
    assert rc == 0 and json.loads(out)["verb"] == "manifest"


# --------------------------------------------------------------------------- R2E-C7


@needs_real
@pytest.mark.parametrize("verb", ["list", "add", "prune", "move-detect", "manifest"])
def test_c7_announced_from_a_verb_that_cannot_announce_is_disagrees(tmp_path, monkeypatch, capfd, verb):
    d = _announcement(verb=verb)
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, [verb, "--store", "/x"])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err and "cannot announce" in err, (rc, err)
    assert "--yes --plan" not in err, err


# --------------------------------------------------------------------------- owner Q4


def test_q4_skt_ticket_closeout_is_the_close_out_plan_command(capfd):
    with pytest.raises(SystemExit) as exc:
        cli.main(["ticket", "closeout", "--help"])
    assert exc.value.code == 0
    out = capfd.readouterr().out
    assert "skt ticket closeout" in out and "apply" in out and "plan" in out, out


def test_q4_skt_closeout_is_a_deprecated_alias_that_says_so(capfd):
    with pytest.raises(SystemExit) as exc:
        cli.main(["closeout", "list", "--bogus"])
    assert exc.value.code == 2
    err = capfd.readouterr().err
    assert "`skt closeout` is deprecated: use `skt ticket closeout`" in err, err


def test_q4_skt_help_names_the_alias_deprecated_and_ticket_lists_closeout(capfd):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capfd.readouterr().out
    assert re.search(r"closeout\s+DEPRECATED alias of `skt ticket closeout`", out), out
    with pytest.raises(SystemExit):
        cli.main(["ticket", "--help"])
    assert "closeout" in capfd.readouterr().out
