"""MRC-46 (skill-manager#547): `skt status` reports every risk wta names, and skt's
client failures are the shared SKM-WTA client cases.

Each test is one of the step-2b review's client findings (R2B-C1..C5, C11) as a
regression test that fails on plugin e574b17a:

* C1/C2 -- status kept only an allow-list of "risky" ids (``RISKY_CASES``) and
  dropped every other catalog case, so a refusal that means "the check never
  ran" (USAGE-INVALID, NOT-INSTALLED, NAME-AMBIGUOUS) and a refusal that means
  "work exists only here" (UNPUSHED-BRANCH, STASH, ...) both read "none at risk".
  The rule now: every case of a non-ok outcome, and every case of area WORK,
  WT, REPO, REF or REC, is shown with its remedy; only a warning/adopted case
  the catalog rates harmless (severity confusing or refuses-valid-use) in an ok
  outcome is dropped.
* C3 -- status runs ``close-out --check --offline`` (MRC-45's flag): no
  ls-remote, no fetch, nothing written.
* C4 -- a pending journal reported by ``wta list`` reaches status.
* C5 -- a detached project worktree shows every case its close-out names, and
  entries are not merged by an empty subject.
* C11 -- no wta is exit 21 SKM-WTA-UNAVAILABLE (was 22); a timeout, crash,
  non-JSON or contradicting answer is a typed SKM-WTA-* case, not a string.

Fakes use the REAL catalog (``cases.py`` copied from the skill-manager wta this
plugin is tested against), as the reviewer's ``repros/clients/fakewta`` does, so
a case's class and severity are the shipped ones. Tests that need MRC-45's
engine half (``--offline``, the journal in ``list``, the ``client:`` catalog
section, all MRC-45) run against the real wta and fail if it lacks them.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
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
    monkeypatch.delenv("SKT_STATUS_WTA_BUDGET", raising=False)
    monkeypatch.setenv("SKT_ROOT_HOME", str(tmp_path / "fake-operator-root" / ".skill-manager"))


def _real_wta() -> Path | None:
    env = os.environ.get("SKT_REAL_WTA") or os.environ.get("SKT_WTA")
    if env and (Path(env) / "src" / "wta" / "cli.py").is_file():
        return Path(env)
    for parent in Path(__file__).resolve().parents:
        cand = parent / "wta"
        if (cand / "src" / "wta" / "cli.py").is_file() and (cand / "catalog" / "cases.yaml").is_file():
            return cand
    return None


REAL = _real_wta()
needs_real = pytest.mark.skipif(REAL is None, reason="no skill-manager wta (set SKT_REAL_WTA or SKT_WTA)")


# --------------------------------------------------------------------------- fakes over the real catalog

FAKE_CLI = '''
import json, os, sys, time

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    log = os.environ.get("FAKE_WTA_LOG")
    if log:
        with open(log, "a") as fh:
            fh.write(json.dumps(argv) + "\\n")
    answers = json.load(open(os.environ["FAKE_WTA_ANSWERS"]))
    verb = argv[0] if argv else ""
    key = verb
    if verb == "close-out" and "--home" in argv:
        home = argv[argv.index("--home") + 1]
        if ("close-out " + home) in answers:
            key = "close-out " + home
    a = answers.get(key) or answers["*"]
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
    shutil.copy(REAL / "src" / "wta" / "cases.py", pkg / "cases.py")
    (root / "answers.json").write_text(json.dumps(answers))
    return root


def catalog() -> dict:
    mod = wta_mod.Wta(REAL.resolve(), "test").catalog()
    return {c.id: c for c in mod.WtaCase}


def case(cid, subject="/h/units/foo", detail="evidence", remedy=None):
    c = catalog().get(cid)
    return {"id": cid, "class": c.case_class.label if c else "refusal",
            "severity": c.severity.label if c else "data-loss", "title": c.title if c else cid,
            "subject": subject, "detail": detail, "remedy": remedy if remedy is not None else (c.remedy if c else "r")}


def doc(verb, cases=(), result=None, outcome=None):
    cases = list(cases)
    if outcome is None:
        classes = {c["class"] for c in cases}
        outcome = "refused" if "refusal" in classes else "error" if "error" in classes else "ok"
    code = {"ok": 0, "refused": 20, "error": 21}[outcome]
    return {"wta": 1, "verb": verb, "outcome": outcome, "exit_code": code, "cases": cases,
            "result": {} if result is None else result}


def _answer(d):
    return {"doc": d, "exit": d["exit_code"] if isinstance(d, dict) else 0}


def _home(tmp_path, answers, *, git_project=False):
    checkout = tmp_path / "sm-checkout"
    checkout.mkdir()
    (checkout / "skill-manager").write_text("#!/bin/sh\n")
    make_fake_wta(checkout / "wta", answers)
    project = tmp_path / "project"
    home = project / ".skill-manager"
    (home / "installed").mkdir(parents=True)
    (home / "home.runtime.json").write_text("{}")
    if git_project:
        (project / ".git").mkdir()
    shim = home / "bin" / "cli" / "skill-manager"
    shim.parent.mkdir(parents=True)
    shim.write_text(f'#!/usr/bin/env bash\ncli="${{SKILL_MANAGER_CLI:-{checkout / "skill-manager"}}}"\nexec "$cli" "$@"\n')
    return checkout, home


def _status(tmp_path, monkeypatch, answers, *, git_project=False):
    checkout, home = _home(tmp_path, answers, git_project=git_project)
    monkeypatch.setenv("FAKE_WTA_ANSWERS", str(checkout / "wta" / "answers.json"))
    monkeypatch.setenv("FAKE_WTA_LOG", str(tmp_path / "argv.log"))
    report = status.collect(home.parent)
    return report, status.render_text(report)


def _argv_log(tmp_path):
    log = tmp_path / "argv.log"
    return [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []


def _shown(report):
    block = report["worktrees"]
    return [i["case"] for i in (block.get("items") or [])] + [e["case"] for e in (block.get("error_cases") or [])]


# --------------------------------------------------------------------------- C1: a check that never ran


@needs_real
@pytest.mark.parametrize("cid", ["WTA-USAGE-INVALID", "WTA-NOT-INSTALLED", "WTA-NAME-AMBIGUOUS"])
def test_c1_a_refusal_that_means_the_check_never_ran_is_not_none_at_risk(tmp_path, monkeypatch, cid):
    """The reviewer's fakewta: close-out --check answers USAGE-INVALID (e.g. an engine without
    a flag status passes). On e574b17a status printed "none at risk"."""
    report, text = _status(tmp_path, monkeypatch, {
        "*": _answer(doc("close-out", [case(cid, "argv", "unrecognized arguments: --check", "fix the call")]))})
    assert "none at risk" not in text, text
    assert cid in _shown(report)
    assert cid in text and "remedy: fix the call" in text, text


# --------------------------------------------------------------------------- C2: work that exists only here


C2_CASES = ["WTA-WORK-UNPUSHED-BRANCH", "WTA-WORK-REFLOG-ONLY", "WTA-WORK-STASH", "WTA-WORK-NESTED-REPO",
            "WTA-WT-SUBMODULE", "WTA-WORK-HIDDEN-BY-INDEX-FLAG", "WTA-PATH-ESCAPES-CHECKOUT",
            "WTA-WORK-UNCOMMITTED", "WTA-WORK-UNTRACKED-FILE", "WTA-HOME-OPERATOR-FILE"]


@needs_real
@pytest.mark.parametrize("cid", C2_CASES)
def test_c2_every_refusal_of_close_out_is_shown_with_its_remedy(tmp_path, monkeypatch, cid):
    report, text = _status(tmp_path, monkeypatch, {
        "*": _answer(doc("close-out", [case(cid, "/h/units/foo", "1 commit(s) held nowhere else", "push it")]))})
    assert "none at risk" not in text, text
    assert cid in _shown(report), report["worktrees"]
    assert f"{cid} /h/units/foo" in text and "remedy: push it" in text, text


@needs_real
def test_c2_reviewer_repro_an_unpushed_clone_is_at_risk(tmp_path, monkeypatch):
    """repro1.sh's answer from the real engine: one WORK-UNPUSHED-BRANCH refusal."""
    unpushed = case("WTA-WORK-UNPUSHED-BRANCH", "refs/heads/main", "1 commit(s) held nowhere else, first 1f3616caf8d6")
    report, text = _status(tmp_path, monkeypatch, {"*": _answer(doc("close-out", [unpushed]))})
    assert [i["case"] for i in report["worktrees"]["items"]] == ["WTA-WORK-UNPUSHED-BRANCH"]
    assert "worktrees  1 at risk (wta)" in text


@needs_real
def test_c2_no_allow_list_of_risky_ids_remains():
    assert not hasattr(wta_mod, "RISKY_CASES")


@needs_real
@pytest.mark.parametrize("cid,shown", [
    ("WTA-OP-INTERRUPTED", True),          # warning, stranded-work: not harmless
    ("WTA-REC-HOLDING-DISAGREES", True),   # area REC
    ("WTA-WT-RELATIVE-GITDIR", True),      # area WT, even though adopted/confusing
    ("WTA-PRUNE-SIBLING-KEPT", True),      # warning, data-loss
    ("WTA-PATH-SIBLING-PREFIX", False),    # adopted, refuses-valid-use: harmless
    ("WTA-PUBLISH-STRAY-PATHS", False),    # warning, confusing: harmless
])
def test_filter_only_harmless_cases_of_an_ok_outcome_are_dropped(tmp_path, monkeypatch, cid, shown):
    report, text = _status(tmp_path, monkeypatch, {"*": _answer(doc("close-out", [case(cid)]))})
    assert (cid in _shown(report)) is shown, report["worktrees"]
    assert ("none at risk" in text) is (not shown), text


@needs_real
def test_more_cases_than_the_text_shows_still_names_every_id(tmp_path, monkeypatch):
    many = [case("WTA-WORK-STASH", f"/h/units/u{i}") for i in range(9)] + [case("WTA-WT-LOCKED", "/h/units/z")]
    report, text = _status(tmp_path, monkeypatch, {"*": _answer(doc("close-out", many))})
    assert len(report["worktrees"]["items"]) == 10
    assert "WTA-WT-LOCKED" in text, text


# --------------------------------------------------------------------------- C3: offline, read-only


@needs_real
def test_c3_status_runs_close_out_check_offline(tmp_path, monkeypatch):
    report, text = _status(tmp_path, monkeypatch, {"*": _answer(doc("close-out"))})
    calls = [a for a in _argv_log(tmp_path) if a[0] == "close-out"]
    assert calls, _argv_log(tmp_path)
    for argv in calls:
        assert "--check" in argv and "--offline" in argv, argv


@needs_real
def test_c3_detached_worktree_checks_are_offline_too(tmp_path, monkeypatch):
    listing = doc("list", result={"store": "/p/.git", "worktrees": [
        {"path": "/wts/d", "state": "present", "head": {"detached": True, "sha": "abc"}}]})
    _status(tmp_path, monkeypatch, {"list": _answer(listing), "*": _answer(doc("close-out"))}, git_project=True)
    calls = [a for a in _argv_log(tmp_path) if a[0] == "close-out"]
    assert len(calls) == 2 and all("--offline" in a for a in calls), calls


# --------------------------------------------------------------------------- C4: a pending journal


@needs_real
def test_c4_a_pending_journal_in_list_result_is_shown(tmp_path, monkeypatch):
    """MRC-45's `list` reports a pending journal as result.journal, not as a case."""
    listing = doc("list", result={"store": "/p/.git", "worktrees": [], "journal": {
        "case": "WTA-OP-INTERRUPTED", "op": "remove", "argv": ["remove", "--checkout", "/wts/x"],
        "since": "2026-12-13T00:00:00Z", "path": "/p/.git/wta/journal.json"}})
    report, text = _status(tmp_path, monkeypatch, {"list": _answer(listing), "*": _answer(doc("close-out"))},
                           git_project=True)
    assert "WTA-OP-INTERRUPTED" in _shown(report)
    assert "WTA-OP-INTERRUPTED /p/.git/wta/journal.json" in text and "remove --checkout /wts/x" in text


@needs_real
def test_c4_a_pending_journal_named_by_list_is_shown(tmp_path, monkeypatch):
    interrupted = case("WTA-OP-INTERRUPTED", "/p/.git", "`wta remove --checkout /wts/x` was interrupted")
    listing = doc("list", [interrupted], result={"store": "/p/.git", "worktrees": []})
    report, text = _status(tmp_path, monkeypatch, {"list": _answer(listing), "*": _answer(doc("close-out"))},
                           git_project=True)
    assert "WTA-OP-INTERRUPTED" in _shown(report)
    assert "none at risk" not in text and "WTA-OP-INTERRUPTED /p/.git" in text


# --------------------------------------------------------------------------- C5: detached worktrees, dedup


@needs_real
def test_c5_a_detached_worktree_shows_every_case_not_only_detached_commits(tmp_path, monkeypatch):
    listing = doc("list", result={"store": "/p/.git", "worktrees": [
        {"path": "/wts/d", "state": "present", "head": {"detached": True, "sha": "abc"}}]})
    detached = doc("close-out", [case("WTA-WORK-UNTRACKED-FILE", "/wts/d", "notes.txt"),
                                 case("WTA-WORK-STASH", "/wts/d", "stash@{0}")])
    report, text = _status(tmp_path, monkeypatch, {
        "list": _answer(listing), "close-out /wts/d": _answer(detached), "*": _answer(doc("close-out"))},
        git_project=True)
    shown = _shown(report)
    assert "WTA-WORK-UNTRACKED-FILE" in shown and "WTA-WORK-STASH" in shown, report["worktrees"]


@needs_real
def test_c5_entries_with_an_empty_subject_are_not_merged(tmp_path, monkeypatch):
    two = [case("WTA-WORK-STASH", "", "stash@{0} in /h/units/a"), case("WTA-WORK-STASH", "", "stash@{0} in /h/units/b")]
    report, text = _status(tmp_path, monkeypatch, {"*": _answer(doc("close-out", two))})
    assert len(report["worktrees"]["items"]) == 2, report["worktrees"]
    assert "/h/units/a" in text and "/h/units/b" in text


# --------------------------------------------------------------------------- C11: typed client cases


def test_c11_no_wta_is_exit_21_skm_wta_unavailable(tmp_path, monkeypatch, capsys):
    project = tmp_path / "project"
    (project / ".skill-manager" / "installed").mkdir(parents=True)
    monkeypatch.chdir(project)
    rc = cli.main(["wta", "list", "--store", "x"])
    err = capsys.readouterr().err
    assert rc == 21, rc
    assert "SKM-WTA-UNAVAILABLE" in err and "remedy:" in err, err


def test_c11_status_without_wta_names_the_client_case(tmp_path):
    project = tmp_path / "project"
    (project / ".skill-manager" / "installed").mkdir(parents=True)
    report = status.collect(project)
    assert "SKM-WTA-UNAVAILABLE" in status.render_text(report)


@needs_real
@pytest.mark.parametrize("answer,client_case", [
    ({"doc": "Traceback: boom", "exit": 1}, "SKM-WTA-CRASHED"),
    ({"doc": "not json at all", "exit": 0}, "SKM-WTA-NOT-JSON"),
    ({"doc": json.dumps({"wta": 2, "verb": "close-out", "outcome": "ok", "exit_code": 0, "cases": []}), "exit": 0},
     "SKM-WTA-DISAGREES"),
    ({"doc": json.dumps({"wta": 1, "verb": "close-out", "outcome": "ok", "exit_code": 0, "cases": [], "result": {}})
      + "\ntrailing", "exit": 0}, "SKM-WTA-NOT-JSON"),
    ({"doc": json.dumps({"wta": 1, "verb": "close-out", "outcome": "error", "exit_code": 21, "cases": [],
                         "result": {}}), "exit": 21}, "SKM-WTA-DISAGREES"),
])
def test_c11_a_wta_that_gives_no_outcome_is_a_typed_client_case(tmp_path, monkeypatch, answer, client_case):
    report, text = _status(tmp_path, monkeypatch, {"*": answer})
    assert client_case in _shown(report), report["worktrees"]
    assert client_case in text and "none at risk" not in text, text


@needs_real
def test_c11_a_timeout_is_skm_wta_timeout(tmp_path, monkeypatch):
    monkeypatch.setenv("SKT_STATUS_WTA_BUDGET", "1")
    report, text = _status(tmp_path, monkeypatch, {"*": {"doc": doc("close-out"), "exit": 0, "sleep": 5}})
    assert "SKM-WTA-TIMEOUT" in _shown(report), report["worktrees"]
    assert "SKM-WTA-TIMEOUT" in text


@needs_real
def test_c11_an_unknown_case_names_skm_wta_unknown_case(tmp_path, monkeypatch):
    newer = {"id": "WTA-FROM-A-NEWER-WTA", "class": "refusal", "severity": "data-loss", "title": "t",
             "subject": "/h", "detail": "d", "remedy": "do this"}
    report, text = _status(tmp_path, monkeypatch, {"*": _answer(doc("close-out", [newer], outcome="refused"))})
    entry = [e for e in report["worktrees"]["error_cases"] if e["case"] == "WTA-FROM-A-NEWER-WTA"]
    assert entry and entry[0]["client_case"] == "SKM-WTA-UNKNOWN-CASE", report["worktrees"]
    assert "SKM-WTA-UNKNOWN-CASE" in text and "remedy: do this" in text


def test_c11_every_client_case_is_class_error_exit_21():
    ids = set(wta_mod.CLIENT_CASES)
    assert ids == {"SKM-WTA-UNAVAILABLE", "SKM-WTA-TIMEOUT", "SKM-WTA-CRASHED", "SKM-WTA-NOT-JSON",
                   "SKM-WTA-DISAGREES", "SKM-WTA-UNKNOWN-CASE"}
    assert wta_mod.CLIENT_EXIT == 21
    assert all(remedy for _title, remedy in wta_mod.CLIENT_CASES.values())


@needs_real
def test_c11_skts_client_cases_are_the_catalogs():
    """Both clients use the catalog's `client:` section (MRC-45, DEF-MRC43-002): same ids, exit 21."""
    gen = wta_mod.catalog_client_cases(wta_mod.Wta(REAL.resolve(), "test").catalog())
    assert gen is not None, "the catalog has no client: section (wta.cases.ClientCase)"
    assert set(gen) == set(wta_mod.CLIENT_CASES), (set(gen), set(wta_mod.CLIENT_CASES))
    assert {e["exit_code"] for e in gen.values()} == {21}


# --------------------------------------------------------------------------- the real engine (MRC-45)


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _real_home(tmp_path) -> Path:
    checkout = tmp_path / "sm"
    checkout.mkdir()
    (checkout / "skill-manager").write_text("#!/bin/sh\n")
    (checkout / "wta").symlink_to(REAL.resolve())
    project = tmp_path / "project"
    home = project / ".skill-manager"
    (home / "installed").mkdir(parents=True)
    shim = home / "bin" / "cli" / "skill-manager"
    shim.parent.mkdir(parents=True)
    shim.write_text(f'#!/usr/bin/env bash\ncli="${{SKILL_MANAGER_CLI:-{checkout / "skill-manager"}}}"\nexec "$cli" "$@"\n')
    return home


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)): (p.lstat().st_size, p.lstat().st_mtime_ns) for p in sorted(root.rglob("*"))}


@needs_real
def test_real_c2_c3_reviewer_repro1_unpushed_clone_shown_and_nothing_fetched(tmp_path, monkeypatch):
    """repro1.sh on the real engine: a unit clone with an unpushed commit, and an upstream that has
    a commit the clone lacks. Status names WORK-UNPUSHED-BRANCH and writes nothing (no fetch)."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")
    home = _real_home(tmp_path)
    up = tmp_path / "upstream.git"
    git("init", "-q", "--bare", "-b", "main", str(up))
    seed = tmp_path / "seed"
    git("clone", "-q", str(up), str(seed))
    (seed / "a").write_text("a")
    git("add", "a", cwd=seed); git("commit", "-qm", "a", cwd=seed); git("push", "-q", "origin", "main", cwd=seed)
    foo = home / "units" / "foo"
    git("clone", "-q", str(up), str(foo))
    (seed / "b").write_text("b")
    git("add", "b", cwd=seed); git("commit", "-qm", "b", cwd=seed); git("push", "-q", "origin", "main", cwd=seed)
    (foo / "l").write_text("l")
    git("add", "l", cwd=foo); git("commit", "-qm", "local", cwd=foo)
    before = _tree(foo / ".git")
    report = status.collect(home.parent)
    assert "WTA-WORK-UNPUSHED-BRANCH" in _shown(report), report["worktrees"]
    assert "none at risk" not in status.render_text(report)
    assert _tree(foo / ".git") == before, "status fetched or wrote into the clone (C3)"


@needs_real
def test_real_c4_a_planted_journal_reaches_status(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    home = _real_home(tmp_path)
    project = home.parent
    git("init", "-q", "-b", "main", cwd=project)
    (project / ".gitignore").write_text(".skill-manager/\n")
    git("add", ".gitignore", cwd=project)
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "i", cwd=project)
    (project / ".git" / "wta").mkdir()
    (project / ".git" / "wta" / "journal.json").write_text(json.dumps(
        {"verb": "remove", "argv": ["remove", "--checkout", str(tmp_path / "gone")], "pid": 1, "started": 0}) + "\n")
    probe = subprocess.run([sys.executable, "-m", "wta", "list", "--store", str(project)], capture_output=True,
                           text=True, env={**os.environ, "PYTHONPATH": str(REAL / "src")})
    assert "WTA-OP-INTERRUPTED" in probe.stdout, probe.stdout  # MRC-45: list reports a pending journal
    report = status.collect(project)
    assert "WTA-OP-INTERRUPTED" in _shown(report), report["worktrees"]
    assert (project / ".git" / "wta" / "journal.json").exists(), "status finished or removed the journal"
