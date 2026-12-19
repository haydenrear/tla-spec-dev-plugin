"""MRC-54 (skill-manager#563): the step-2f review's client findings, skt's half.

Each test is one of ``results/epic-monorepo-cache/review/step-2f/repros/clients/R2F-C*.sh`` in
skill-manager, and fails on plugin ece7d54d:

* R2F-C1 -- ``skt status`` read only ``information`` (present worktrees), so a home with no
  present checkout was "nothing a close-out would delete" while the announcement deleted the
  home's directory and every file in it. Status now reads the deletion set, every kind.
* R2F-C2 -- wta's argparse accepted ``--ye --pl D`` (allow_abbrev) and deleted; skt looked for
  the literal ``--yes`` and called the completed deletion SKM-WTA-DISAGREES, exit 21.
* R2F-C3 -- an announce run with ``--chec`` printed ``... --chec --yes --plan D``, which wta
  refuses. Any prefix wta accepts for ``--yes``, ``--plan`` or ``--check`` is now read as it.
* R2F-C4 (skt's half) -- the older-engine guard sat only in the front doors (``skt wta``,
  ``skt close-out``, status's own check); :func:`skt.wta.run_json`, the call every other path
  uses, started an older wta's destructive verb, which deletes on the first run.
* R2F-C5 -- a deletion kind of JSON ``null`` read as ``[]``: "(nothing: the set is empty)",
  exit 0, with a confirm command. It is SKM-WTA-DISAGREES now.

C2/C3 are belt and braces: MRC-53 sets ``allow_abbrev=False`` in wta, after which a prefix is a
usage refusal. The real-engine tests accept either engine, but never DISAGREES and never a
confirm command wta refuses.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_wta_meaning import _announcement
from test_wta_strict import _old_wta
from test_wta_trust import REAL, _passthrough, _print, _project, _status_text, _worktrees_lines, needs_real

from skt import cli  # noqa: E402
from skt import wta as wta_mod  # noqa: E402


@pytest.fixture(autouse=True)
def _iso(monkeypatch):
    monkeypatch.delenv("SKT_WTA_TIMEOUT", raising=False)


def _confirm_line(err: str) -> str | None:
    lines = err.strip().splitlines()
    hits = [i for i, l in enumerate(lines) if l.startswith("To delete exactly this set, run:")]
    return lines[hits[-1] + 1].strip() if hits else None


# --------------------------------------------------------------------------- the real engine


def _git_env(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"), ("GIT_COMMITTER_NAME", "t"),
                 ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(k, v)


def _wta(*argv: str) -> dict:
    env = dict(os.environ, PYTHONPATH=str(REAL / "src"))
    p = subprocess.run([sys.executable, "-m", "wta", *argv], env=env, capture_output=True, text=True)
    return json.loads(p.stdout)


def _upstream(tmp_path) -> Path:
    up = tmp_path / "up"
    up.mkdir()
    for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "a"]):
        subprocess.run(["git", *args], cwd=up, check=True, capture_output=True)
    return up


def _real_project(tmp_path, monkeypatch) -> Path:
    """A project dir with a home (not a git checkout) and SKT_WTA at the real engine."""
    _git_env(tmp_path, monkeypatch)
    monkeypatch.setenv("SKT_WTA", str(REAL))
    project = tmp_path / "project"
    home = project / ".skill-manager"
    (home / "installed").mkdir(parents=True)
    (home / "home.runtime.json").write_text("{}")
    return project


# --------------------------------------------------------------------------- R2F-C1


@needs_real
def test_r2f_c1_status_reports_the_deletion_set_of_a_home_with_no_present_checkout(tmp_path, monkeypatch):
    """R2F-C1.sh: the home's one worktree directory is gone and the home holds a file; the real
    engine announces the home directory, and status says so -- never "nothing a close-out would delete"."""
    project = _real_project(tmp_path, monkeypatch)
    home = project / ".skill-manager"
    up = _upstream(tmp_path)
    added = _wta("add", "--store-root", str(tmp_path / "stores"), "--url", str(up), "--home-id", "H",
                 "--path", str(home / "skills" / "u1"), "--home", str(home))
    assert added["outcome"] == "ok", added
    shutil.rmtree(home / "skills" / "u1")
    (home / "notes.txt").write_text("my notes")
    engine = _wta("close-out", "--home", str(home))["result"]
    assert str(home) in engine["delete"]["directories"] and engine["information"]["worktrees"] == [], engine

    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "nothing a close-out would delete" not in shown, shown
    assert "a close-out would delete" in shown and f"directory {home}" in shown, shown
    assert any(d["kind"] == "directory" and d["what"] == str(home) for d in report["worktrees"]["deletes"]), report


@needs_real
def test_r2f_c1_every_kind_of_the_set_is_reported_not_only_present_worktrees(tmp_path, monkeypatch):
    d = _announcement()
    d["result"]["information"]["worktrees"] = []
    d["result"]["delete"]["worktrees"][0]["state"] = "missing"
    project = _project(tmp_path, monkeypatch, _print(d))
    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "nothing a close-out would delete" not in shown, shown
    assert "would delete 5 item(s)" in shown, shown
    for kind in ("worktree", "branch", "store", "record", "directory"):
        assert f"  {kind}" in shown, (kind, shown)
    assert {x["kind"] for x in report["worktrees"]["deletes"]} == {"worktree", "branch", "store", "record",
                                                                   "directory"}


@needs_real
def test_r2f_c1_an_empty_set_is_still_said_as_nothing(tmp_path, monkeypatch):
    d = _announcement()
    d["result"]["delete"] = {k: [] for k in wta_mod.DELETE_KINDS}
    d["result"]["information"]["worktrees"] = []
    project = _project(tmp_path, monkeypatch, _print(d))
    report, text = _status_text(project)
    assert "nothing a close-out would delete" in _worktrees_lines(text), text
    assert report["worktrees"]["deletes"] == []


def test_r2f_c1_status_lines_never_call_a_non_empty_set_nothing():
    block = {"wta": "/w", "items": [], "error_cases": [], "information": [], "unannounced": [],
             "deletes": [{"kind": "directory", "what": "/h", "source": "close-out"}]}
    lines = "\n".join(wta_mod.status_lines(block))
    assert "nothing a close-out would delete" not in lines and "directory /h" in lines, lines


# --------------------------------------------------------------------------- R2F-C2


@pytest.mark.parametrize("argv", [
    ["close-out", "--worktree", "/w", "--ye", "--pl", "D"],
    ["close-out", "--worktree", "/w", "--y", "--pla=D"],
    ["release", "--checkout", "/w", "--ye", "--plan", "D"],
    ["--pretty", "remove", "--checkout", "/w", "--yes", "--p", "D"],
])
def test_r2f_c2_a_prefix_of_yes_is_a_confirm(argv):
    doc = {"verb": argv[1] if argv[0].startswith("-") else argv[0], "outcome": "ok"}
    assert wta_mod.protocol_problem(doc, argv) is None, argv


@pytest.mark.parametrize("argv", [
    ["close-out", "--worktree", "/w"],
    ["close-out", "--worktree", "/w", "--check"],
    ["close-out", "--home", "/yes"],
])
def test_r2f_c2_without_any_yes_an_ok_is_still_disagrees(argv):
    assert wta_mod.protocol_problem({"verb": "close-out", "outcome": "ok"}, argv), argv


@needs_real
def test_r2f_c2_an_abbreviated_confirm_against_the_real_engine_is_never_disagrees(tmp_path, monkeypatch, capfd):
    """R2F-C2.sh: `skt wta close-out --worktree W --ye --pl D`. An engine that accepts the
    abbreviation deletes W and skt reports ok, exit 0; one that refuses it (MRC-53) keeps W and
    skt reports the refusal, exit 20. Never SKM-WTA-DISAGREES."""
    project = _real_project(tmp_path, monkeypatch)
    up = _upstream(tmp_path)
    wt = tmp_path / "wt1"
    assert _wta("add", "--store-root", str(tmp_path / "stores"), "--url", str(up), "--home-id", "A",
                "--path", str(wt))["outcome"] == "ok"
    digest = _wta("close-out", "--worktree", str(wt))["result"]["plan"]
    rc, out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--worktree", str(wt), "--ye", "--pl", digest])
    assert "SKM-WTA-DISAGREES" not in err, (rc, err)
    if wt.exists():
        assert rc == 20 and json.loads(out)["outcome"] == "refused", (rc, out, err)
    else:
        assert rc == 0 and json.loads(out)["outcome"] == "ok", (rc, out, err)


# --------------------------------------------------------------------------- R2F-C3


@pytest.mark.parametrize("argv", [
    ["close-out", "--worktree", "/w", "--chec"],
    ["close-out", "--worktree", "/w", "--ch", "--ye", "--pl", "old"],
    ["close-out", "--c", "--worktree", "/w", "--pla=old", "--y"],
])
def test_r2f_c3_the_confirm_command_drops_every_prefix_of_an_announce_only_or_confirm_flag(argv):
    assert wta_mod.confirm_command(["skt"], argv, "d1g3st") == "skt close-out --worktree /w --yes --plan d1g3st"


def test_r2f_c3_on_remove_a_prefix_of_check_is_checkout_and_is_kept():
    """remove/release have no --check: there `--chec` abbreviates `--checkout`, so it is not dropped."""
    assert (wta_mod.confirm_command(["skt", "wta"], ["remove", "--chec", "/w"], "d")
            == "skt wta remove --chec /w --yes --plan d")


def test_r2f_c3_an_ambiguous_prefix_is_not_resolved():
    assert wta_mod.resolve_option("close-out", "--home") == "--home"  # exact beats prefix
    assert wta_mod.resolve_option("close-out", "--h") is None  # --home, --home-id, --help
    assert wta_mod.resolve_option("close-out", "--wor") == "--worktree"
    assert wta_mod.resolve_option(None, "--p") == "--pretty"


@needs_real
def test_r2f_c3_the_confirm_command_of_a_chec_announcement_is_one_the_real_engine_runs(tmp_path, monkeypatch, capfd):
    """R2F-C3.sh: an announce run with `--chec`. If the engine announces (allow_abbrev), the printed
    confirm command, run as printed, deletes the worktree; if it refuses `--chec` (MRC-53), no
    confirm command is printed at all."""
    project = _real_project(tmp_path, monkeypatch)
    up = _upstream(tmp_path)
    wt = tmp_path / "wt1"
    assert _wta("add", "--store-root", str(tmp_path / "stores"), "--url", str(up), "--home-id", "A",
                "--path", str(wt))["outcome"] == "ok"
    rc, out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--worktree", str(wt), "--chec"])
    confirm = _confirm_line(err)
    if json.loads(out)["outcome"] != "announced":
        assert rc == 20 and confirm is None, (rc, err)
        return
    assert rc == 0 and confirm and "--chec" not in confirm, (rc, confirm)
    argv = shlex.split(confirm)
    assert argv[:2] == ["skt", "wta"], argv
    rc2 = cli.main(argv[1:])
    out2, err2 = capfd.readouterr()
    assert rc2 == 0 and json.loads(out2)["outcome"] == "ok", (rc2, out2, err2)
    assert not wt.exists(), "the confirm command, run as printed, deleted the announced worktree"


# --------------------------------------------------------------------------- R2F-C4


@needs_real
@pytest.mark.parametrize("verb", ["close-out", "release", "remove"])
def test_r2f_c4_run_json_never_starts_an_older_wtas_destructive_verb(tmp_path, monkeypatch, verb):
    victim = tmp_path / "victim"
    victim.mkdir()
    project = _old_wta(tmp_path, monkeypatch, victim)
    wta = wta_mod.locate(project / ".skill-manager")
    doc = wta_mod.run_json(wta, [verb, "--home", str(project / ".skill-manager")])
    assert victim.is_dir(), "an older wta's destructive verb was run through run_json and deleted"
    assert doc.get("client_case") == "SKM-WTA-UNAVAILABLE" and "WTA-PLAN-REQUIRED" in doc["skt_error"], doc


@needs_real
def test_r2f_c4_run_json_still_runs_an_older_wtas_read_verb(tmp_path, monkeypatch):
    project = _old_wta(tmp_path, monkeypatch, tmp_path / "victim")
    doc = wta_mod.run_json(wta_mod.locate(project / ".skill-manager"), ["manifest", "--root", str(tmp_path)])
    assert doc.get("verb") == "manifest", doc


# --------------------------------------------------------------------------- R2F-C5


@pytest.mark.parametrize("kind", wta_mod.DELETE_KINDS)
def test_r2f_c5_a_null_deletion_kind_is_unreadable(kind):
    result = _announcement()["result"]
    result["delete"][kind] = None
    with pytest.raises(wta_mod._Unreadable, match=kind):
        wta_mod.announcement_of(result, required=True)


@needs_real
def test_r2f_c5_null_kinds_are_disagrees_never_an_empty_set(tmp_path, monkeypatch, capfd):
    """R2F-C5.sh: all five kinds null rendered "(nothing: the set is empty)", exit 0, with a confirm."""
    d = _announcement()
    d["result"]["delete"] = {k: None for k in wta_mod.DELETE_KINDS}
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, _out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", "/x"])
    assert rc == 21 and "SKM-WTA-DISAGREES" in err, (rc, err)
    assert "nothing: the set is empty" not in err and "--yes --plan" not in err, err


@needs_real
def test_r2f_c5_status_says_not_known_for_null_kinds(tmp_path, monkeypatch):
    d = _announcement()
    d["result"]["delete"]["directories"] = None
    project = _project(tmp_path, monkeypatch, _print(d))
    _report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "nothing a close-out would delete" not in shown and "SKM-WTA-DISAGREES" in shown, shown


# ------------------------------------------- MRC-53's nested homes, listed since MRC-56 (WTA-HOME-NESTED retired)


def _nested(tmp_path, monkeypatch) -> tuple[Path, Path, Path]:
    """The session's home P (``project/.skill-manager``) with a checkout, and another home C nested
    INSIDE P's checkout (R2F-E1's layout) with its own checkout holding uncommitted work. Real engine."""
    project = _real_project(tmp_path, monkeypatch)
    parent = project / ".skill-manager"
    child = parent / "repos" / "repo" / "sub" / "C"
    up = _upstream(tmp_path)
    for hid, home in (("P", parent), ("C", child)):
        added = _wta("add", "--store-root", str(tmp_path / "stores"), "--url", str(up), "--home-id", hid,
                     "--path", str(home / "repos" / "repo"), "--home", str(home))
        assert added["outcome"] == "ok", added
    (child / "repos" / "repo" / "child-work.txt").write_text("the child's\n")
    return project, parent, child


def _intact(parent: Path, child: Path) -> None:
    assert (child / "repos" / "repo" / "child-work.txt").read_text() == "the child's\n"
    assert (parent / "repos" / "repo" / ".git").exists()


@needs_real
def test_mrc56_nested_status_lists_the_nested_home_and_its_work(tmp_path, monkeypatch):
    """MRC-56 retired WTA-HOME-NESTED: a home nested inside a deleted directory is LISTED with what it
    holds (``result.inside``), and status shows each item and its state among what would be deleted."""
    project, parent, child = _nested(tmp_path, monkeypatch)
    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    block = report["worktrees"]
    assert not [i for i in block["items"] if i["case"] == "WTA-HOME-NESTED"], block
    assert "SKM-WTA" not in shown and not block["error_cases"], shown
    rows = [d for d in block["deletes"] if d["kind"].startswith("inside:")]
    assert any(d["kind"] == "inside:home" and str(child.resolve()) in d["what"] for d in rows), rows
    work = [d for d in rows if str((child / "repos" / "repo").resolve()) in d["what"]]
    assert work and "untracked file(s)" in work[0]["what"], rows
    assert "inside:home" in shown and "nothing a close-out would delete" not in shown, shown
    _intact(parent, child)


@needs_real
@pytest.mark.parametrize("front", ["skt close-out --home", "skt wta close-out --home", "skt wta close-out --worktree",
                                   "skt wta remove --checkout"])
def test_mrc56_nested_close_out_and_announce_list_every_item_and_delete_nothing(tmp_path, monkeypatch, capfd, front):
    project, parent, child = _nested(tmp_path, monkeypatch)
    argv = {"skt close-out --home": ["close-out", "--home", str(parent)],
            "skt wta close-out --home": ["wta", "close-out", "--home", str(parent)],
            "skt wta close-out --worktree": ["wta", "close-out", "--worktree", str(parent / "repos" / "repo")],
            "skt wta remove --checkout": ["wta", "remove", "--checkout", str(parent / "repos" / "repo")]}[front]
    monkeypatch.chdir(project)
    rc = cli.main(argv)
    out, err = capfd.readouterr()
    doc = json.loads(out)
    assert rc == 0 and doc["outcome"] == "announced", (rc, err)
    assert "SKM-WTA" not in err, err
    listed = [i for e in doc["result"]["inside"] for i in e["items"]]
    assert any(i["kind"] == "home" and i["path"] == str(child.resolve()) for i in listed), listed
    assert "deleted with it, each of these:" in err, err
    assert f"home       {child.resolve()}" in err, err
    assert "untracked file(s)" in err, err                          # the child's work stands out
    assert "note      deleted with" not in err, err                  # said once, not again as notes
    _intact(parent, child)


@needs_real
def test_mrc53_the_engine_refuses_an_abbreviation_and_no_client_expands_it(tmp_path, monkeypatch, capfd):
    """allow_abbrev=False (MRC-53): `--ye --pl D` and `--chec` are WTA-USAGE-INVALID. skt reports the
    refusal (20) as wta's, deletes nothing and prints no confirm command for it."""
    project = _real_project(tmp_path, monkeypatch)
    up = _upstream(tmp_path)
    wt = tmp_path / "wt1"
    assert _wta("add", "--store-root", str(tmp_path / "stores"), "--url", str(up), "--home-id", "A",
                "--path", str(wt))["outcome"] == "ok"
    digest = _wta("close-out", "--worktree", str(wt))["result"]["plan"]
    for argv in (["close-out", "--worktree", str(wt), "--ye", "--pl", digest],
                 ["close-out", "--worktree", str(wt), "--chec"]):
        rc, out, err = _passthrough(project, monkeypatch, capfd, argv)
        doc = json.loads(out)
        assert rc == 20 and [c["id"] for c in doc["cases"]] == ["WTA-USAGE-INVALID"], (argv, rc, err)
        assert "SKM-WTA" not in err and _confirm_line(err) is None and wt.is_dir(), (argv, err)
