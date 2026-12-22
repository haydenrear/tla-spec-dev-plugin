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


# --------------------------------------------------------------------------- MRC-51's engine (real)
#
# MRC-51 (#561) added a warning case WTA-WT-KEPT, a worktree state `foreign`, and kept entries
# for a directory, worktree or home ({"ref": <path>, "sha": null, "kind": ...}). The strict
# readers accept and render them; these run the REAL engine.


class _World:
    """An upstream, a bare remote, homes under tmp; wta reached only through `skt wta`."""

    def __init__(self, tmp: Path, monkeypatch, capfd, name="w"):
        self.tmp, self.mp, self.capfd = tmp / name, monkeypatch, capfd
        up = self.tmp / "upstream"
        up.mkdir(parents=True)
        _git("init", "-q", "-b", "main", cwd=up)
        (up / "README.md").write_text("# repo\n")
        _git("add", "-A", cwd=up)
        _git("commit", "-qm", "A", cwd=up)
        self.remote = self.tmp / "remote.git"
        _git("clone", "-q", "--bare", str(up), str(self.remote), cwd=self.tmp)
        self.store = self.tmp / "stores" / "repo.git"
        self.project = self.tmp / "project"
        (self.project / ".skill-manager" / "installed").mkdir(parents=True)

    def home(self, hid):
        return self.tmp / "homes" / hid

    def wta(self, *argv):
        rc, out, err = _passthrough(self.project, self.mp, self.capfd, [str(a) for a in argv])
        return rc, (json.loads(out) if out.strip() else None), err

    def add(self, hid, path=None, home=None, store=None):
        home = home or self.home(hid)
        path = path or home / "repos" / "repo"
        rc, doc, err = self.wta("add", "--store", store or self.store, "--url", self.remote, "--home-id", hid,
                                "--path", path, "--home", home)
        assert rc == 0, (rc, err)
        return path


@pytest.fixture()
def real_git(tmp_path, monkeypatch):
    monkeypatch.setenv("SKT_WTA", str(REAL))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"), ("GIT_COMMITTER_NAME", "t"),
                 ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("WTA_TEST_KILL_AFTER_RENAME", raising=False)


def _run_confirm(w: _World, err: str):
    argv = shlex.split(_confirm_line(err))
    assert argv[:2] == ["skt", "wta"], argv
    return w.wta(*argv[2:])


@needs_real
def test_mrc56_a_nested_child_home_is_listed_then_deleted_only_through_the_digest(tmp_path, monkeypatch, capfd,
                                                                               real_git):
    """MRC-51 kept a nested home, MRC-53 refused it (WTA-HOME-NESTED, now retired); MRC-56 lists it
    in ``result.inside`` with its state, and the confirm of that digest deletes it with the home."""
    w = _World(tmp_path, monkeypatch, capfd)
    parent = w.home("P")
    child = parent / "child-home"
    w.add("P")
    w.add("C", home=child)
    (child / "repos" / "repo" / "child-work.txt").write_text("the child's\n")
    rc, doc, err = w.wta("close-out", "--home", parent)
    assert rc == 0 and doc["outcome"] == "announced", (rc, err)
    assert "SKM-WTA" not in err and "WTA-HOME-NESTED" not in err, err
    assert f"home       {child.resolve()}" in err and "untracked file(s)" in err, err
    assert (child / "repos" / "repo" / "child-work.txt").is_file()
    rc, doc, err = _run_confirm(w, err)
    assert rc == 0 and doc["outcome"] == "ok", (rc, err)
    assert not child.exists()


@needs_real
def test_mrc51_a_leftover_deleting_dir_is_announced_and_removed_through_skt(tmp_path, monkeypatch, capfd, real_git):
    """R2E-E6: a kill between rename-aside and removal leaves `.<name>.wta-deleting-*`; the next
    announcement names it and its confirm removes it."""
    w = _World(tmp_path, monkeypatch, capfd)
    w.add("A")
    home = w.home("A")
    (home / "big").write_bytes(b"0" * 100_000)
    rc, doc, err = w.wta("close-out", "--home", home)
    assert rc == 0, err
    monkeypatch.setenv("WTA_TEST_KILL_AFTER_RENAME", "0")
    rc_k, _doc, err_k = _run_confirm(w, err)
    monkeypatch.delenv("WTA_TEST_KILL_AFTER_RENAME")
    assert rc_k == 21 and "SKM-WTA-CRASHED" in err_k, (rc_k, err_k)
    left = [p for d in (w.store.parent, home.parent, home / "repos") if d.is_dir() for p in d.iterdir()
            if ".wta-deleting-" in p.name]
    assert left, "the kill left nothing aside"
    rc2, again, err2 = w.wta("close-out", "--home", home)
    assert rc2 == 0 and again["outcome"] == "announced", (rc2, err2)
    assert any(".wta-deleting-" in d or any(str(x).startswith(d + "/") for x in left)
               for d in again["result"]["delete"]["directories"]), again["result"]["delete"]
    rc3, done, err3 = _run_confirm(w, err2)
    assert rc3 == 0 and done["outcome"] == "ok", (rc3, err3)
    assert not [p for d in (w.store.parent, home.parent) if d.is_dir() for p in d.iterdir()
                if ".wta-deleting-" in p.name]


@needs_real
def test_mrc51_a_foreign_worktree_is_rendered_and_wt_kept_is_reported(tmp_path, monkeypatch, capfd, real_git):
    """R2E-E1: A's stale path reused by another store's worktree. The new plan (PLAN-CHANGED) shows
    the state `foreign` and keeps the directory; its confirm completes ok with WTA-WT-KEPT."""
    import shutil

    w = _World(tmp_path, monkeypatch, capfd)
    p = w.add("A")
    shutil.rmtree(p)
    rc, ann, err = w.wta("remove", "--store", w.store, "--home-id", "A")
    assert rc == 0 and ann["result"]["delete"]["worktrees"][0]["state"] == "missing", err
    w2 = _World(tmp_path, monkeypatch, capfd, name="w2")
    w2.add("B", path=p, home=w.home("B"))
    (p / "b.txt").write_text("B's work\n")
    rc2, changed, err2 = _run_confirm(w, err)
    assert rc2 == 20 and changed["cases"][0]["id"] == "WTA-PLAN-CHANGED", (rc2, err2)
    assert f"worktree  {p} (foreign: no longer this worktree" in err2, err2
    assert f"kept      directory {p}" in err2, err2
    assert "SKM-WTA" not in err2, err2
    rc3, done, err3 = _run_confirm(w, err2)
    assert rc3 == 0 and done["outcome"] == "ok", (rc3, err3)
    assert f"reported WTA-WT-KEPT {p}" in err3, err3
    assert (p / "b.txt").read_text() == "B's work\n"


@needs_real
def test_mrc51_wt_kept_on_an_announcement_is_printed(tmp_path, monkeypatch, capfd):
    c = {c.id: c for c in _real_catalog().WtaCase}["WTA-WT-KEPT"]
    d = _announcement()
    d["cases"] = [{"id": c.id, "class": c.case_class.label, "severity": c.severity.label, "subject": "/w"}]
    d["result"]["kept"].append({"store": "/s", "ref": "/w", "sha": None, "kind": "directory", "why": "foreign"})
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", "/x"])
    assert rc == 0 and "reported WTA-WT-KEPT /w" in err and "kept      directory /w — foreign" in err, (rc, err)


@pytest.mark.parametrize("bad", [{"ref": None}, {"kind": 3}, {"sha": 1}])
def test_mrc51_a_kept_entry_of_the_wrong_type_is_unreadable(bad):
    result = _announcement()["result"]
    result["kept"] = [dict({"store": "", "ref": "/h", "sha": None, "kind": "directory", "why": "w"}, **bad)]
    with pytest.raises(wta_mod._Unreadable):
        wta_mod.announcement_of(result, required=True)


def test_submodule_index_alarm_does_not_depend_on_local_commits():
    row = {"gitdir": "/repo/.git/modules/example", "staged": 1, "index": "ab" * 32}
    src = {"only_here_count": 0, "only_here": [], "only_here_from": [], "module_indexes": [row]}
    alarm = wta_mod.only_here_alarm(wta_mod.only_here_fields(src, "store"))
    assert row["gitdir"] in alarm and row["index"] in alarm and "1 STAGED" in alarm
    row["staged"] = 0
    assert wta_mod.only_here_alarm(wta_mod.only_here_fields(src, "store")) is None
    for invalid in (None, {}, [None], [{}], [{**row, "staged": True}], [{**row, "index": ""}]):
        with pytest.raises(wta_mod._Unreadable):
            wta_mod.only_here_fields({**src, "module_indexes": invalid}, "store")
