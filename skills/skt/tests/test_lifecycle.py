"""A project plugin's worktree-pre-remove callback runs around every removal skt makes.

The callback is found as a standalone plugin and as a mono-repo member (installed or the
project itself), ``check`` runs before the home is deleted, ``release`` after the reviewed set
is confirmed and before the worktree goes, and a refusal keeps the worktree. Real git
worktrees and the real bundled wta.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from skt import closeout, lifecycle, project_checkout  # noqa: E402
from skt import sweep as sweep_mod  # noqa: E402
from skt import wta as wta_mod  # noqa: E402

from test_ticket_sweep import add_worktree, epic_repo, isolate, reviewed  # noqa: E402,F401
from test_wta_trust import REAL, needs_real  # noqa: E402

pytestmark = needs_real
COMMAND = ["skt", "ticket", "close", "T-1"]


@pytest.fixture(autouse=True)
def real_wta(isolate, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SKT_WTA", str(REAL))


def callback(plugin: Path, log: Path) -> Path:
    """Logs ``<operation> <worktree there?> <worktree home there?>``; fails while ``fail-<op>`` exists."""
    path = plugin / lifecycle.RELATIVE
    path.parent.mkdir(parents=True)
    path.write_text(
        "#!/usr/bin/env bash\n"
        'op="$1"; shift; while [ $# -gt 0 ]; do case "$1" in --worktree) wt="$2";; --worktree-home) wh="$2";;'
        ' --project-home) ph="$2";; esac; shift 2; done\n'
        f'echo "$op $([ -d "$wt" ] && echo wt) $([ -d "$wh" ] && echo home)" >> "{log}"\n'
        f'echo "diagnostic of $op"; [ -d "$ph" ] && [ ! -e "{log.parent}/fail-$op" ]\n')
    path.chmod(0o755)
    return path


def member(home: Path, *, project: bool, repo: str = "mono", name: str = "holder", kind: str = "PLUGIN") -> Path:
    """Record ``repo/name`` the way skill-manager does; return the member's directory."""
    record = {"name": repo, "unitKind": "REPO", **({"checkout": "project"} if project else {})}
    (home / "installed" / repo).mkdir(parents=True, exist_ok=True)
    (home / "installed" / f"{repo}.json").write_text(json.dumps(record))
    (home / "installed" / repo / f"{name}.json").write_text(
        json.dumps({"name": f"{repo}/{name}", "unitKind": kind, "subpath": f"units/{name}"}))
    (home / "installed" / repo / f"{name}.projections.json").write_text("[]")
    directory = (home.parent if project else home / "repos" / repo) / "units" / name
    directory.mkdir(parents=True)
    return directory


@pytest.fixture
def held(tmp_path):
    """A ticket worktree with a home, whose project's own member plugin holds state for it."""
    repo = epic_repo(tmp_path)
    log = tmp_path / "callback.log"
    callback(member(repo["home"], project=True), log)
    return {**repo, "log": log, "wt": add_worktree(repo, "T-1"), "tmp": tmp_path}


def ran(held) -> list[str]:
    return held["log"].read_text().splitlines() if held["log"].exists() else []


def close(held, plan=None):
    seen = []
    code, removed, lines = project_checkout.retirement(held["root"], held["wt"], COMMAND, yes=bool(plan), plan=plan,
                                                       reviewed=seen)
    return code, removed, "\n".join(lines), seen[0] if seen else None


# ------------------------------------------------------------------ discovery


def test_callbacks_are_found_in_every_place_a_plugin_lives(tmp_path):
    home = tmp_path / "p" / ".skill-manager"
    log = tmp_path / "log"
    alone = callback(home / "plugins" / "zeta", log)
    ours = callback(member(home, project=True, repo="ours"), log)
    theirs = callback(member(home, project=False, repo="theirs"), log)
    callback(member(home, project=False, repo="skills", kind="SKILL"), log)
    member(home, project=False, repo="quiet")
    assert lifecycle.callbacks(home) == [("ours/holder", ours), ("theirs/holder", theirs), ("zeta", alone)]
    alone.chmod(0o644)
    assert "zeta" not in dict(lifecycle.callbacks(home))
    assert lifecycle.callbacks(tmp_path / "absent") == []


@pytest.mark.parametrize("breakage", ["unreadable", "missing", "outside", "no-subpath"])
def test_a_record_that_cannot_be_followed_is_a_refusal_not_an_empty_answer(held, breakage):
    record = held["home"] / "installed" / "mono" / "holder.json"
    data = {"unitKind": "PLUGIN", "subpath": {"missing": "units/gone", "outside": "../elsewhere"}.get(breakage)}
    record.write_text("{" if breakage == "unreadable" else json.dumps(data))
    code, removed, text, plan = close(held)
    assert (code, removed, plan) == (4, False, None)
    assert "cannot establish" in text and "project resolve" in text
    assert (held["wt"] / ".skill-manager").is_dir()


# ------------------------------------------------------------- skt ticket close


def test_close_checks_before_the_home_goes_and_releases_before_the_worktree_goes(held):
    first = close(held)
    assert first[0] == 0 and ran(held) == ["check wt home"]
    assert close(held, first[3])[0] == 0 and not (held["wt"] / ".skill-manager").exists()
    second = close(held)
    assert "release" not in " ".join(ran(held))
    code, removed, _, _ = close(held, second[3])
    assert (code, removed) == (0, True) and not held["wt"].exists()
    assert ran(held) == ["check wt home", "check wt home", "check wt ", "check wt ", "release wt "]


def test_a_failing_check_keeps_the_home_and_offers_no_plan(held):
    plan = close(held)[3]
    (held["tmp"] / "fail-check").touch()
    for given in (None, plan):
        code, removed, text, shown = close(held, given)
        assert (code, removed, shown) == (4, False, None)
        assert "mono/holder refused lifecycle check" in text and "diagnostic of check" in text and "--yes" not in text
    assert (held["wt"] / ".skill-manager").is_dir()


def test_a_failing_release_keeps_the_worktree_and_the_next_close_retries_it(held):
    assert close(held, close(held)[3])[0] == 0
    plan = close(held)[3]
    (held["tmp"] / "fail-release").touch()
    code, removed, text, _ = close(held, plan)
    assert (code, removed) == (4, False) and "refused lifecycle release" in text and held["wt"].is_dir()
    (held["tmp"] / "fail-release").unlink()
    assert close(held, plan)[:2] == (0, True)
    assert [line.split()[0] for line in ran(held)][-3:] == ["release", "check", "release"]


def test_a_changed_deletion_set_releases_nothing(held):
    assert close(held, close(held)[3])[0] == 0
    plan = close(held)[3]
    (held["wt"] / "late.txt").write_text("late\n")
    code, removed, text, _ = close(held, plan)
    assert (code, removed) == (20, False) and "Nothing was released" in text
    assert held["wt"].is_dir() and "release" not in " ".join(ran(held))


def test_a_callback_that_hangs_is_killed_and_refuses(held, monkeypatch):
    monkeypatch.setattr(lifecycle, "TIMEOUT_SECONDS", 1)
    path = held["root"] / "units" / "holder" / lifecycle.RELATIVE
    path.write_text("#!/usr/bin/env bash\nsleep 60 & wait\n")
    code, _, text, _ = close(held)
    assert code == 4 and "exit 124" in text and "exceeded 1 seconds" in text


# --------------------------------------------------- the other ways skt removes


def test_sweep_releases_before_it_removes(held):
    reviewed(held["root"], held["wt"])
    assert ran(held)[-1] == "release wt " and sum(line.startswith("release") for line in ran(held)) == 1


def test_sweep_reports_a_refused_check_and_removes_nothing(held):
    (held["tmp"] / "fail-check").touch()
    result = sweep_mod.sweep(start=held["root"])
    assert result.exit_code and held["wt"].is_dir()
    step = next(s for s in result.steps if s.path.resolve() == held["wt"].resolve())
    assert step.action == "failed" and "refused lifecycle check" in "\n".join(step.reasons)


@pytest.mark.parametrize("spelling", [["--worktree", "{}"], ["--worktree={}"]])
def test_skt_close_out_and_skt_wta_are_gated(held, capsys, spelling):
    target = [s.format(held["wt"]) for s in spelling]
    assert wta_mod.close_out(target, start=held["root"]) == 0
    capsys.readouterr()
    assert wta_mod.passthrough(["close-out", *target], start=held["root"]) == 0
    plan = json.loads(capsys.readouterr().out)["result"]["plan"]
    confirm = ["close-out", *target, "--yes", "--plan"]
    assert wta_mod.passthrough([*confirm, "0" * 16], start=held["root"]) == 4
    assert "Nothing was released" in capsys.readouterr().err and "release" not in " ".join(ran(held))
    (held["tmp"] / "fail-release").touch()
    assert wta_mod.passthrough([*confirm, plan], start=held["root"]) == 4
    assert held["wt"].is_dir()
    (held["tmp"] / "fail-release").unlink()
    assert wta_mod.passthrough([*confirm, plan], start=held["root"]) == 0
    assert not held["wt"].exists() and ran(held)[-1] == "release wt home"


def test_the_closeout_plan_is_gated(held):
    step = {"id": "worktree-close-out", "worktree": str(held["wt"])}
    (held["tmp"] / "fail-check").touch()
    assert "refused lifecycle check" in "\n".join(closeout.announce_worktree(step, held["root"])["problems"])
    (held["tmp"] / "fail-check").unlink()
    entry = closeout.announce_worktree(step, held["root"])
    assert entry["problems"] == []

    stale = closeout._confirm_worktree({**step, "wta_plan": "0" * 16}, held["root"], [])
    assert stale["charge"] == "plan-changed" and "release" not in " ".join(ran(held))

    step["wta_plan"] = entry["plan"]
    (held["tmp"] / "fail-release").touch()
    log = []
    stopped = closeout._confirm_worktree(step, held["root"], log)
    assert stopped["charge"] == "refused" and stopped["deleted"] == [] and held["wt"].is_dir()
    assert log[-1]["lifecycle"] == "refused"
    (held["tmp"] / "fail-release").unlink()
    assert closeout._confirm_worktree(step, held["root"], []) is None
    assert not held["wt"].exists()


# ------------------------------------------------------- the file on its own


def test_the_shell_close_reads_the_same_answer(held):
    argv = [sys.executable, "-I", lifecycle.__file__, "list", "--project-home", str(held["home"])]
    done = subprocess.run(argv, capture_output=True, text=True)
    path = held["root"] / "units" / "holder" / lifecycle.RELATIVE
    assert (done.returncode, done.stdout) == (0, f"mono/holder\t{path}\n")
    (held["home"] / "installed" / "mono.json").write_text("[]")
    assert subprocess.run(argv, capture_output=True, text=True).returncode == 4
