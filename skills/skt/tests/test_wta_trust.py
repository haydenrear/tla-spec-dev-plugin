"""MRC-48 (skill-manager#551): skt trusts only a complete answer to the verb it ran, and
never waits past its budget.

Each test is one of the step-2c review's client findings (R2C-C1..C7 and its nits,
``results/epic-monorepo-cache/review/step-2c/repros/clients/``) as a regression test that
fails on plugin 4e703ff7:

* C1 -- ``skt wta <verb>`` passed wta's exit code through without reading the document:
  non-JSON, partial JSON, a ``refused`` document that exits 0 and a crash all came back
  unchanged. It now decodes and checks the document exactly as status does.
* C2/C5 -- a document with no ``cases`` (or ``cases: null``), a non-object ``result`` or the
  wrong ``verb`` read as a clean ok ("none at risk"). Every required field is checked.
* C3 -- one non-UTF-8 byte on wta's stderr lost a valid refusal behind UnicodeDecodeError.
* C4 -- ``SKT_STATUS_WTA_BUDGET=inf`` passed validation and raised OverflowError.
* C6 -- skt printed the Java client's remedy (``SKILL_MANAGER_WTA``) for a client case.
* C7 -- skt's budget ran past its end when a child of wta left its process group.
* nits -- duplicate keys, a float schema, ``skt wta explain SKM-WTA-*``, an unreadable journal.

Three tests use MRC-47's engine half (``close-out --check --fast``, WTA-CACHE-NOT-JUDGED,
per-client remedies in the catalog); they were skipped until MRC-47 merged and now run.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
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


def _real_catalog():
    return wta_mod.Wta(REAL.resolve(), "test").catalog() if REAL is not None else None


# --------------------------------------------------------------------------- a programmable fake wta

# The fake runs FAKE_WTA_PY (a file path) with `argv`, `os`, `sys` in scope; `rc` is its exit
# code. Its catalog is the REAL cases.py, so a case's class and severity are the shipped ones.
FAKE_CLI = '''
import os, sys
def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    g = {"argv": argv, "os": os, "sys": sys}
    exec(compile(open(os.environ["FAKE_WTA_PY"]).read(), "fake", "exec"), g)
    sys.stdout.flush()
    return g.get("rc", 0)
'''


def _fake_wta(root: Path, *, dependencies: str = "[]") -> Path:
    pkg = root / "src" / "wta"
    pkg.mkdir(parents=True)
    (root / "pyproject.toml").write_text(f'[project]\nname = "wta"\nversion = "9.9.9"\ndependencies = {dependencies}\n')
    (pkg / "__init__.py").write_text("")
    (pkg / "cli.py").write_text(FAKE_CLI)
    (pkg / "__main__.py").write_text("from wta.cli import main\nraise SystemExit(main())\n")
    shutil.copy(REAL / "src" / "wta" / "cases.py", pkg / "cases.py")
    return root


def _project(tmp_path, monkeypatch, code: str, *, dependencies: str = "[]") -> Path:
    """A project with a home, SKT_WTA at a fake wta that runs ``code``; returns the project dir."""
    fake = _fake_wta(tmp_path / "fakewta", dependencies=dependencies)
    (tmp_path / "fake.py").write_text(code)
    monkeypatch.setenv("FAKE_WTA_PY", str(tmp_path / "fake.py"))
    monkeypatch.setenv("SKT_WTA", str(fake))
    project = tmp_path / "project"
    (project / ".skill-manager" / "installed").mkdir(parents=True)
    (project / ".skill-manager" / "home.runtime.json").write_text("{}")
    return project


def _print(doc, rc=None) -> str:
    """Fake code printing ``doc`` (a dict, or raw text) and exiting with ``rc`` (default: its exit_code)."""
    text = doc if isinstance(doc, str) else json.dumps(doc)
    if rc is None:
        rc = doc.get("exit_code", 0) if isinstance(doc, dict) else 0
    return f"sys.stdout.write({text!r} + '\\n')\nrc = {rc}\n"


def _doc(verb="close-out", outcome="ok", cases=(), **over):
    d = {"wta": 1, "verb": verb, "outcome": outcome, "exit_code": {"ok": 0, "refused": 20, "error": 21}[outcome],
         "cases": list(cases), "result": {}}
    d.update(over)
    return d


def _stash(subject="stash@{0}"):
    c = {c.id: c for c in _real_catalog().WtaCase}["WTA-WORK-STASH"]
    return {"id": c.id, "class": c.case_class.label, "severity": c.severity.label, "title": c.title,
            "subject": subject, "detail": "a stash", "remedy": c.remedy}


def _status_text(project) -> tuple[dict, str]:
    report = status.collect(project)
    return report, status.render_text(report)


def _worktrees_lines(text: str) -> str:
    lines = text.splitlines()
    out, on = [], False
    for line in lines:
        if line.startswith("worktrees"):
            on = True
        elif on and line and not line.startswith(" ") and not line.startswith("worktrees"):
            on = False
        if on:
            out.append(line)
    return "\n".join(out)


def _passthrough(project, monkeypatch, capfd, argv):
    monkeypatch.chdir(project)
    rc = cli.main(["wta", *argv])
    out, err = capfd.readouterr()
    return rc, out, err


# --------------------------------------------------------------------------- C1: `skt wta <verb>` reads the answer


@needs_real
@pytest.mark.parametrize("label,code,case", [
    ("not-json", 'print("hello, not json")\n', "SKM-WTA-NOT-JSON"),
    ("partial-json", 'print(\'{"wta":1,"outcome":"ok","exit_code":0,"cases":[\')\n', "SKM-WTA-NOT-JSON"),
    ("refused-exit0", _print(_doc(outcome="refused", cases=[{"id": "WTA-WORK-STASH", "class": "refusal"}]), rc=0),
     "SKM-WTA-DISAGREES"),
    ("crash", 'raise RuntimeError("boom")\n', "SKM-WTA-CRASHED"),
    ("no-cases", _print({"wta": 1, "verb": "close-out", "outcome": "ok", "exit_code": 0, "result": {}}),
     "SKM-WTA-DISAGREES"),
    ("wrong-verb", _print(_doc(verb="manifest")), "SKM-WTA-DISAGREES"),
])
def test_c1_passthrough_classifies_what_wta_answered(tmp_path, monkeypatch, capfd, label, code, case):
    """The reviewer's R2C-C1.sh: on 4e703ff7 every one of these exited 0 (or 1), never 21."""
    project = _project(tmp_path, monkeypatch, code)
    rc, out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--check", "--home", str(project)])
    assert rc == 21, (label, rc, out, err)
    assert case in err and "remedy:" in err, (label, err)


@needs_real
def test_c1_a_refusal_keeps_wtas_exit_code_case_and_document(tmp_path, monkeypatch, capfd):
    d = _doc(outcome="refused", cases=[_stash()])
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--check", "--home", str(project)])
    assert rc == 20, (rc, err)
    assert json.loads(out) == d, out
    assert "SKM-WTA" not in err, err


@needs_real
def test_c1_an_ok_answer_is_printed_unchanged_exit_0(tmp_path, monkeypatch, capfd):
    d = _doc(verb="list", result={"store": "/s", "worktrees": []})
    project = _project(tmp_path, monkeypatch, _print(d))
    rc, out, err = _passthrough(project, monkeypatch, capfd, ["list", "--store", "/s"])
    assert rc == 0 and json.loads(out) == d, (rc, out, err)


@needs_real
def test_c1_passthrough_keeps_wtas_stderr(tmp_path, monkeypatch, capfd):
    code = "sys.stderr.write('progress: judging\\n')\n" + _print(_doc())
    project = _project(tmp_path, monkeypatch, code)
    rc, out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--check", "--home", str(project)])
    assert rc == 0 and "progress: judging" in err, (rc, err)


# --------------------------------------------------------------------------- C2/C5: every field is checked


@needs_real
@pytest.mark.parametrize("label,doc", [
    ("no-cases", {"wta": 1, "verb": "close-out", "outcome": "ok", "exit_code": 0, "result": {}}),
    ("cases-null", {"wta": 1, "verb": "close-out", "outcome": "ok", "exit_code": 0, "cases": None, "result": {}}),
    ("no-result", {"wta": 1, "verb": "close-out", "outcome": "ok", "exit_code": 0, "cases": []}),
    ("result-list", _doc(result=[1, 2])),
    ("no-verb", {"wta": 1, "outcome": "ok", "exit_code": 0, "cases": [], "result": {}}),
    ("wrong-verb", _doc(verb="manifest")),
    ("schema-float", _doc(wta=1.0)),
    ("schema-true", _doc(wta=True)),
    ("schema-string", _doc(wta="1")),
    ("exit-code-string", _doc(exit_code="0")),
    ("exit-code-float", _doc(exit_code=0.0)),
    ("case-not-object", _doc(cases=["WTA-WORK-STASH"])),
    ("case-without-class", _doc(outcome="refused", cases=[{"id": "WTA-WORK-STASH"}])),
    ("case-without-id", _doc(outcome="refused", cases=[{"class": "refusal"}])),
])
def test_c2_c5_an_incomplete_document_is_disagrees_never_none_at_risk(tmp_path, monkeypatch, label, doc):
    """R2C-C2.sh / R2C-C5.sh: on 4e703ff7 no-cases, cases-null and wrong-verb printed "none at risk"."""
    project = _project(tmp_path, monkeypatch, _print(doc, rc=doc.get("exit_code") if isinstance(
        doc.get("exit_code"), int) and not isinstance(doc.get("exit_code"), bool) else 0))
    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "none at risk" not in shown, (label, shown)
    assert "SKM-WTA-DISAGREES" in shown, (label, shown)


@needs_real
def test_c2_duplicate_keys_are_disagrees(tmp_path, monkeypatch):
    """Nit: a duplicated key took the last value -- a refusal could be overwritten by an ok."""
    raw = ('{"wta":1,"verb":"close-out","outcome":"refused","exit_code":20,"cases":[{"id":"WTA-WORK-STASH",'
           '"class":"refusal"}],"outcome":"ok","exit_code":0,"cases":[],"result":{}}')
    project = _project(tmp_path, monkeypatch, _print(raw, rc=0))
    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "none at risk" not in shown and "SKM-WTA-DISAGREES" in shown, shown


@needs_real
def test_c2_the_one_check_is_the_same_for_status_and_passthrough():
    ok = _doc()
    assert wta_mod.document_problem(ok, ["close-out", "--check"], 0) is None
    assert "verb" in wta_mod.document_problem(_doc(verb="manifest"), ["close-out"], 0)
    assert "cases" in wta_mod.document_problem({k: v for k, v in ok.items() if k != "cases"}, ["close-out"], 0)
    assert "result" in wta_mod.document_problem(_doc(result=None), ["close-out"], 0)
    assert "exited" in wta_mod.document_problem(ok, ["close-out"], 20)


# --------------------------------------------------------------------------- C3: stderr noise


@needs_real
def test_c3_a_non_utf8_byte_on_stderr_does_not_lose_a_refusal(tmp_path, monkeypatch):
    """R2C-C3.sh: on 4e703ff7 status printed an untyped UnicodeDecodeError and dropped WTA-WORK-STASH."""
    code = 'sys.stderr.buffer.write(b"warning: \\xe9t\\xe9\\n")\nsys.stderr.flush()\n' + _print(
        _doc(outcome="refused", cases=[_stash()]))
    project = _project(tmp_path, monkeypatch, code)
    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "WTA-WORK-STASH" in shown and "UnicodeDecodeError" not in text, shown


@needs_real
def test_c3_non_utf8_on_stdout_is_not_json_not_a_crash(tmp_path, monkeypatch, capfd):
    code = 'sys.stdout.buffer.write(b"\\xff\\xfe not json\\n")\nrc = 0\n'
    project = _project(tmp_path, monkeypatch, code)
    rc, out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--check", "--home", str(project)])
    assert rc == 21 and "SKM-WTA-NOT-JSON" in err, (rc, err)


# --------------------------------------------------------------------------- C4: the budget override


@needs_real
@pytest.mark.parametrize("raw", ["inf", "1e400", "-inf", "nan", "0", "-3", "soon"])
def test_c4_a_budget_that_is_not_finite_and_positive_is_a_usage_error_naming_it(tmp_path, monkeypatch, raw):
    """R2C-C4.sh: on 4e703ff7 `inf` passed the `> 0` check and Popen raised OverflowError."""
    project = _project(tmp_path, monkeypatch, _print(_doc(outcome="refused", cases=[_stash()])))
    monkeypatch.setenv("SKT_STATUS_WTA_BUDGET", raw)
    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "SKT_STATUS_WTA_BUDGET" in shown and "OverflowError" not in text, shown
    assert "none at risk" not in shown, shown
    assert status.run(False, project) == 2


def test_c4_status_budget_rejects_what_it_cannot_use(monkeypatch):
    monkeypatch.setenv("SKT_STATUS_WTA_BUDGET", "inf")
    with pytest.raises(wta_mod.WtaUsageError, match="SKT_STATUS_WTA_BUDGET"):
        wta_mod.status_budget()
    monkeypatch.setenv("SKT_STATUS_WTA_BUDGET", "2.5")
    assert wta_mod.status_budget() == 2.5
    monkeypatch.delenv("SKT_STATUS_WTA_BUDGET")
    assert wta_mod.status_budget() == wta_mod.STATUS_BUDGET


# --------------------------------------------------------------------------- C6: skt's own remedies


@needs_real
def test_c6_status_never_tells_skt_to_set_the_java_clients_variable(tmp_path, monkeypatch):
    """R2C-C6.sh: wta that cannot start (its uv is not on PATH): the remedy named SKILL_MANAGER_WTA,
    which skt never reads."""
    project = _project(tmp_path, monkeypatch, _print(_doc()), dependencies='["requests"]')
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "SKM-WTA-UNAVAILABLE" in shown, shown
    assert "SKT_WTA" in shown and "SKILL_MANAGER_WTA" not in shown, shown


class _PerClient:
    """A generated client case of MRC-47's shape: ``remedy: {java: ..., skt: ...}``."""

    def __init__(self, cid, java, skt):
        self.id = cid
        self.title = "t " + cid
        self.remedy = {"java": java, "skt": skt}
        self.exit_code = 21


def test_c6_a_per_client_remedy_is_read_for_skt():
    import types

    mod = types.ModuleType("fake_cases")
    mod.CLIENT = {"SKM-WTA-UNAVAILABLE": {"title": "t", "remedy": {"java": "set SKILL_MANAGER_WTA", "skt": "set SKT_WTA"},
                                          "exit_code": 21}}
    got = wta_mod.catalog_client_cases(mod)
    assert got["SKM-WTA-UNAVAILABLE"]["remedy"] == "set SKT_WTA", got


def test_c6_a_legacy_single_remedy_is_the_java_clients_and_not_used():
    import types

    mod = types.ModuleType("fake_cases")
    mod.CLIENT = {"SKM-WTA-UNAVAILABLE": {"title": "t", "remedy": "set SKILL_MANAGER_WTA", "exit_code": 21}}
    entry = wta_mod.client_case("SKM-WTA-UNAVAILABLE", "d", catalog=wta_mod.catalog_client_cases(mod))
    assert "SKT_WTA" in entry["remedy"] and "SKILL_MANAGER_WTA" not in entry["remedy"], entry


@needs_real
def test_c6_the_real_catalog_gives_skt_its_own_remedies():
    gen = wta_mod.catalog_client_cases(_real_catalog())
    assert gen and all(e["remedy"] for e in gen.values()), gen
    assert "SKT_WTA" in gen["SKM-WTA-UNAVAILABLE"]["remedy"], gen["SKM-WTA-UNAVAILABLE"]
    assert not any("SKILL_MANAGER_WTA" in e["remedy"] for e in gen.values()), gen


# --------------------------------------------------------------------------- C7: the budget covers wta's children


@needs_real
def test_c7_a_child_that_left_wtas_group_does_not_stretch_the_budget(tmp_path, monkeypatch):
    """Step-2c: the 8 s budget ran to 10 s when a child left wta's process group and held stdout."""
    code = ("import subprocess\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], start_new_session=True)\n"
            "import time; time.sleep(30)\n")
    project = _project(tmp_path, monkeypatch, code)
    monkeypatch.setenv("SKT_STATUS_WTA_BUDGET", "1")
    t0 = time.monotonic()
    report, text = _status_text(project)
    elapsed = time.monotonic() - t0
    assert "SKM-WTA-TIMEOUT" in _worktrees_lines(text), text
    assert elapsed < 1.9, f"status took {elapsed:.1f}s on a 1 s budget"


@needs_real
def test_c7_a_timeout_kills_the_children_still_in_wtas_group(tmp_path, monkeypatch):
    pidfile = tmp_path / "child.pid"
    code = ("import subprocess\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
            f"open({str(pidfile)!r}, 'w').write(str(p.pid))\n"
            "import time; time.sleep(30)\n")
    project = _project(tmp_path, monkeypatch, code)
    monkeypatch.setenv("SKT_STATUS_WTA_BUDGET", "1.5")
    _status_text(project)
    pid = int(pidfile.read_text())
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    os.kill(pid, 9)
    pytest.fail("a child in wta's process group outlived the timeout")


# --------------------------------------------------------------------------- nits and step-2c status items


@needs_real
@pytest.mark.parametrize("cid", ["SKM-WTA-UNAVAILABLE", "SKM-WTA-NOT-JSON", "skm-wta-timeout"])
def test_explain_explains_a_client_case(tmp_path, monkeypatch, capsys, cid):
    """Nit: `skt wta explain SKM-WTA-*` exited 2 ("not a case")."""
    project = _project(tmp_path, monkeypatch, _print(_doc()))
    monkeypatch.chdir(project)
    rc = cli.main(["wta", "explain", cid])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert cid.upper() in out and "remedy" in out and "exit 21" in out, out
    assert "SKILL_MANAGER_WTA" not in out, out


@needs_real
def test_an_unreadable_journal_says_unreadable(tmp_path, monkeypatch):
    """Nit: an unreadable journal printed as "`wta ?` was interrupted"."""
    listing = _doc(verb="list", result={"store": "/p/.git", "worktrees": [], "journal": {
        "case": "WTA-OP-INTERRUPTED", "unreadable": "JSONDecodeError: Expecting value", "path": "/p/.git/wta/journal.json"}})
    code = ("import json\n"
            f"d = {json.dumps(listing)!r} if argv[0] == 'list' else {json.dumps(_doc())!r}\n"
            "sys.stdout.write(d + '\\n')\n")
    project = _project(tmp_path, monkeypatch, code)
    (project / ".git").mkdir()
    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "unreadable" in shown and "JSONDecodeError" in shown, shown
    assert "`wta ?`" not in shown, shown


@needs_real
def test_status_runs_close_out_check_fast(tmp_path, monkeypatch):
    log = tmp_path / "argv.log"
    code = (f"open({str(log)!r}, 'a').write(' '.join(argv) + '\\n')\n" + _print(_doc()))
    project = _project(tmp_path, monkeypatch, code)
    _status_text(project)
    calls = [l.split() for l in log.read_text().splitlines() if l.startswith("close-out")]
    assert calls and all("--check" in c and "--fast" in c for c in calls), calls


@needs_real
def test_cache_not_judged_is_an_advisory_line_not_a_risk(tmp_path, monkeypatch):
    c = {c.id: c for c in _real_catalog().WtaCase}["WTA-CACHE-NOT-JUDGED"]
    case = {"id": c.id, "class": c.case_class.label, "severity": c.severity.label, "title": c.title,
            "subject": "/h/cache", "detail": "the shared cache was not judged (--fast)", "remedy": c.remedy}
    project = _project(tmp_path, monkeypatch, _print(_doc(cases=[case])))
    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "none at risk" in shown, shown
    assert "advisory" in shown and "WTA-CACHE-NOT-JUDGED" in shown, shown
    assert report["worktrees"]["items"] == [] and report["worktrees"]["error_cases"] == [], report["worktrees"]


def test_status_uses_fast_only_when_the_catalog_has_it():
    assert "--fast" not in wta_mod._close_out_check("/h", fast=False)
    assert wta_mod._close_out_check("/h", fast=True)[:3] == ["close-out", "--check", "--fast"]


# --------------------------------------------------------------------------- DEF-MRC47-004: STEP-FAILED, INTERRUPTED


def _real_case(cid, subject="/h", detail="d"):
    c = {c.id: c for c in _real_catalog().WtaCase}[cid]
    return {"id": c.id, "class": c.case_class.label, "severity": c.severity.label, "title": c.title,
            "subject": subject, "detail": detail, "remedy": c.remedy}


@needs_real
def test_a_failed_step_is_never_a_clean_close_out(tmp_path, monkeypatch, capfd):
    """DEF-MRC47-004: a journaled close-out whose step failed is WTA-OP-STEP-FAILED (exit 21);
    status says wta could not answer, and `skt wta` keeps exit 21 and the case."""
    d = _doc(outcome="error", cases=[_real_case("WTA-OP-STEP-FAILED", detail="the home move failed")])
    project = _project(tmp_path, monkeypatch, _print(d))
    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "none at risk" not in shown and "WTA-OP-STEP-FAILED" in shown, shown
    rc, out, err = _passthrough(project, monkeypatch, capfd, ["close-out", "--home", str(project)])
    assert rc == 21 and json.loads(out)["cases"][0]["id"] == "WTA-OP-STEP-FAILED", (rc, out, err)


@needs_real
def test_an_interrupted_operation_is_shown_as_at_risk(tmp_path, monkeypatch):
    """DEF-MRC47-004: WTA-OP-INTERRUPTED in an ok close-out is shown, not dropped as harmless."""
    d = _doc(cases=[_real_case("WTA-OP-INTERRUPTED", detail="a close-out was resumed")])
    project = _project(tmp_path, monkeypatch, _print(d))
    report, text = _status_text(project)
    shown = _worktrees_lines(text)
    assert "none at risk" not in shown and "WTA-OP-INTERRUPTED" in shown, shown
