"""`skt moon`: a pass-through to the moon a mono-repo pins (MRC-13).

Every test drives real subprocesses: a fake home pin that answers
`skill-manager repo env --json` with a canned document, and a fake `moon`
that records its arguments, its working directory and the store variables it
was given, writes the run report the real one writes, and exits as told.
"""

import json
import os
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from skt import cli  # noqa: E402
from skt import moon  # noqa: E402

from test_status import make_home  # noqa: E402

HASH = "24cd6de47e9840e7a42d47987da3c3dc412fbbd49250f88f2a243de9e06738cf"


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.delenv("SKILL_MANAGER_HOME", raising=False)
    monkeypatch.delenv("MOON_CACHE", raising=False)
    monkeypatch.setenv("SKT_ROOT_HOME", str(tmp_path / "fake-root" / ".skill-manager"))


def executable(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def run_report(status: str, exit_code=0) -> dict:
    return {
        "actions": [
            {"label": "SyncWorkspace", "node": {"action": "sync-workspace"}, "status": "passed"},
            {
                "label": "RunTask(cli:build)",
                "node": {"action": "run-task", "params": {"target": "cli:build"}},
                "status": status,
                "duration": {"secs": 1, "nanos": 250_000_000},
                "operations": [
                    {"meta": {"type": "hash-generation", "hash": HASH}},
                    *([] if status == "cached"
                      else [{"meta": {"type": "task-execution", "exitCode": exit_code}}]),
                ],
            },
        ],
        "context": {"targetStates": {"cli:build": {"state": status, "hash": HASH}}},
    }


class Fixture:
    """A project whose home holds a mono-repo checkout, a fake pin and a fake moon."""

    def __init__(self, tmp_path: Path, *, mode="shared", wrap=(), runnable=True, refusal=None,
                 moon_exit=0, status="passed", env_doc=None, env_exit=0, env_extra=None):
        self.project = tmp_path / "project"
        self.home = make_home(self.project)
        self.checkout = self.home / "repos" / "hello"
        (self.checkout / "cli").mkdir(parents=True)
        self.calls = tmp_path / "moon-calls.jsonl"
        self.pin_calls = tmp_path / "pin-calls.txt"
        self.run_log = self.home / "logs" / "repo-build" / "hello.jsonl"
        report = tmp_path / "report.json"
        report.write_text(json.dumps(run_report(status, moon_exit)))
        self.moon = executable(tmp_path / "bin" / "moon", f"""#!/bin/sh
python3 - "$@" <<'PY'
import json, os, sys
with open({str(self.calls)!r}, "a") as out:
    out.write(json.dumps({{"args": sys.argv[1:], "cwd": os.getcwd(),
        "env": {{k: v for k, v in os.environ.items() if k.startswith("MOON_") or k == "CARGO_TARGET_DIR"}}}}) + "\\n")
PY
if [ "$1" = "run" ]; then
  mkdir -p {str(self.checkout)!r}/.moon/cache
  cp {str(report)!r} {str(self.checkout)!r}/.moon/cache/runReport.json
fi
exit {moon_exit}
""")
        self.wrapper = executable(tmp_path / "bin" / "wrapper", f"""#!/bin/sh
echo "wrapped $1" >> {str(tmp_path / 'wrapper-calls.txt')!r}
shift
exec "$@"
""")
        env = {"MOON_CACHE": "read" if mode == "link" else "off" if mode == "none" else "read-write"}
        if mode != "none":
            env["MOON_EXPERIMENT_CAS_OUTPUTS_CACHE"] = "true"
            env["MOON_CACHE_SHARED_WORKTREE_CACHE"] = "false" if mode == "private" else "true"
        env.update(env_extra or {})
        doc = env_doc if env_doc is not None else {
            "schema": 1,
            "name": "hello",
            "home": str(self.home),
            "holding": "primary",
            "checkout": str(self.checkout),
            "commit": None,
            "build": {
                "declared": True,
                "runner": "moon",
                "version": "2.6.8",
                "installed_version": "2.6.8",
                "wrap": [str(self.wrapper), "tag"] if wrap else [],
                "provisioned": runnable,
                "binary": str(self.moon) if runnable else None,
                "runnable": runnable,
                "refusal": refusal,
                "cache": {"dir": "moon-store", "mode": mode},
                "env": env,
                "run_log": str(self.run_log),
                "run_log_schema": 1,
            },
            "problems": [],
        }
        payload = tmp_path / "env.json"
        payload.write_text(json.dumps(doc))
        executable(self.home / "bin" / "cli" / "skill-manager", f"""#!/bin/sh
echo "$@" >> {str(self.pin_calls)!r}
cat {str(payload)!r}
exit {env_exit}
""")

    def moon_calls(self) -> list[dict]:
        if not self.calls.exists():
            return []
        return [json.loads(line) for line in self.calls.read_text().splitlines() if line.strip()]

    def log_lines(self) -> list[dict]:
        if not self.run_log.exists():
            return []
        return [json.loads(line) for line in self.run_log.read_text().splitlines() if line.strip()]


def test_arguments_pass_through_unchanged_and_the_exit_code_is_moons(tmp_path):
    f = Fixture(tmp_path, moon_exit=7, status="failed")
    code = moon.run(["run", "cli:build", "--force", "--", "--flag-for-the-task"], cwd=f.checkout)
    assert code == 7
    (call,) = f.moon_calls()
    assert call["args"] == ["run", "cli:build", "--force", "--", "--flag-for-the-task"]


def test_one_skill_manager_call_names_the_working_directory(tmp_path):
    f = Fixture(tmp_path)
    inside = f.checkout / "cli"
    assert moon.run(["run", "~:build"], cwd=inside) == 0
    calls = f.pin_calls.read_text().splitlines()
    assert calls == [f"repo env --dir {inside.resolve()} --json"]
    # moon's `~` scope is the project of the working directory, so the run
    # stays where the caller is.
    assert Path(f.moon_calls()[0]["cwd"]).resolve() == inside.resolve()


def test_repo_names_the_mono_repo_and_runs_at_the_checkout_root(tmp_path):
    f = Fixture(tmp_path)
    assert moon.run(["--repo", "hello", "run", "cli:build"], cwd=f.project) == 0
    assert f.pin_calls.read_text().splitlines() == [f"repo env hello --dir {f.project.resolve()} --json"]
    assert Path(f.moon_calls()[0]["cwd"]).resolve() == f.checkout.resolve()


@pytest.mark.parametrize("mode,expected", [
    ("shared", {"MOON_CACHE": "read-write", "MOON_CACHE_SHARED_WORKTREE_CACHE": "true"}),
    ("link", {"MOON_CACHE": "read", "MOON_CACHE_SHARED_WORKTREE_CACHE": "true"}),
    ("private", {"MOON_CACHE": "read-write", "MOON_CACHE_SHARED_WORKTREE_CACHE": "false"}),
    ("none", {"MOON_CACHE": "off"}),
])
def test_the_store_environment_skill_manager_derived_is_applied(tmp_path, mode, expected):
    f = Fixture(tmp_path, mode=mode, env_extra={"CARGO_TARGET_DIR": "/shared/target"})
    assert moon.run(["run", "cli:build"], cwd=f.checkout) == 0
    env = f.moon_calls()[0]["env"]
    for key, value in expected.items():
        assert env[key] == value
    # A [[cache.dir]] env entry reaches the task's environment too.
    assert env["CARGO_TARGET_DIR"] == "/shared/target"
    assert f.log_lines()[0]["cache_mode"] == mode


def test_the_environment_given_wins_over_an_inherited_one(tmp_path, monkeypatch):
    monkeypatch.setenv("MOON_CACHE", "off")
    f = Fixture(tmp_path, mode="shared")
    moon.run(["run", "cli:build"], cwd=f.checkout)
    assert f.moon_calls()[0]["env"]["MOON_CACHE"] == "read-write"


def test_the_wrap_prefix_goes_in_front_of_the_pinned_moon(tmp_path):
    f = Fixture(tmp_path, wrap=True)
    assert moon.run(["run", "cli:build"], cwd=f.checkout) == 0
    assert (tmp_path / "wrapper-calls.txt").read_text().strip() == "wrapped tag"
    assert f.moon_calls()[0]["args"] == ["run", "cli:build"]
    assert f.log_lines()[0]["wrap"] == [str(f.wrapper), "tag"]


def test_a_run_appends_one_line_of_the_documented_shape(tmp_path):
    f = Fixture(tmp_path, status="passed")
    moon.run(["run", "cli:build"], cwd=f.checkout)
    (line,) = f.log_lines()
    assert list(line) == [
        "schema", "at", "door", "repo", "home", "checkout", "commit", "dirty",
        "runner", "runner_version", "args", "wrap", "cache_mode", "targets",
        "exit_code", "wall_ms",
    ]
    assert line["schema"] == 1 and line["door"] == "skt moon"
    assert line["repo"] == "hello" and line["checkout"] == str(f.checkout)
    assert line["runner"] == "moon" and line["runner_version"] == "2.6.8"
    assert line["args"] == ["run", "cli:build"] and line["exit_code"] == 0
    assert isinstance(line["wall_ms"], int)
    (target,) = line["targets"]
    assert target == {
        "target": "cli:build", "hash": HASH, "hash_origin": "runner", "cache": "miss",
        "status": "passed", "exit_code": 0, "duration_ms": 1250,
    }


def test_a_cache_hit_is_logged_as_a_hit_with_moons_hash(tmp_path):
    f = Fixture(tmp_path, status="cached")
    moon.run(["run", "cli:build"], cwd=f.checkout)
    (target,) = f.log_lines()[0]["targets"]
    assert target["cache"] == "hit" and target["hash"] == HASH and target["exit_code"] is None


def test_a_second_run_appends_a_second_line(tmp_path):
    f = Fixture(tmp_path)
    moon.run(["run", "cli:build"], cwd=f.checkout)
    moon.run(["run", "cli:build"], cwd=f.checkout)
    assert len(f.log_lines()) == 2


def test_a_command_that_runs_no_target_is_not_logged(tmp_path):
    f = Fixture(tmp_path)
    assert moon.run(["query", "tasks"], cwd=f.checkout) == 0
    assert f.moon_calls()[0]["args"] == ["query", "tasks"]
    assert f.log_lines() == []


def test_a_stale_run_report_is_not_read_as_this_runs(tmp_path):
    f = Fixture(tmp_path)
    cache = f.checkout / ".moon" / "cache"
    cache.mkdir(parents=True)
    old = cache / "runReport.json"
    old.write_text(json.dumps(run_report("cached")))
    os.utime(old, (1_000_000, 1_000_000))
    # `check` is a pipeline command, and this fake writes a report only for `run`.
    moon.run(["check"], cwd=f.checkout)
    assert f.log_lines()[0]["targets"] == []


def test_refused_outside_any_mono_repo(tmp_path, capsys):
    f = Fixture(tmp_path, env_doc={"error": "no_repo", "message": "/x is not inside the checkout of a mono-repo installed in /h"}, env_exit=2)
    assert moon.run(["run", "cli:build"], cwd=f.project) == moon.REFUSED_EXIT
    err = capsys.readouterr().err
    assert "error: /x is not inside the checkout of a mono-repo" in err
    assert "--repo <name>" in err
    assert f.moon_calls() == []


def test_refused_when_the_pin_is_not_provisioned(tmp_path, capsys):
    refusal = ("runner moon@2.6.8 is pinned by mono-repo 'hello' and not provisioned in /h. "
               "Provision it: skill-manager repo provision hello --home /h")
    f = Fixture(tmp_path, runnable=False, refusal=refusal)
    assert moon.run(["run", "cli:build"], cwd=f.checkout) == moon.REFUSED_EXIT
    err = capsys.readouterr().err
    assert "not provisioned" in err and "skill-manager repo provision hello" in err
    assert f.moon_calls() == [] and f.log_lines() == []


def test_refused_when_the_mono_repo_declares_no_build_table(tmp_path, capsys):
    f = Fixture(tmp_path, env_doc={"error": "no_build", "message": "mono-repo 'hello' declares no [build] table"}, env_exit=1)
    assert moon.run(["run", "cli:build"], cwd=f.checkout) == moon.REFUSED_EXIT
    assert "[build]" in capsys.readouterr().err


def test_refused_with_no_home_pin(tmp_path, capsys):
    project = tmp_path / "bare"
    make_home(project)
    assert moon.run(["run", "x:y"], cwd=project) == moon.REFUSED_EXIT
    assert "error:" in capsys.readouterr().err


def test_help_is_skts_only_when_asked_first(tmp_path, capsys):
    assert moon.run(["--help"]) == 0
    assert "usage: skt moon" in capsys.readouterr().out
    assert moon.run([]) == 0
    f = Fixture(tmp_path)
    # `run --help` is moon's question, and it reaches moon.
    assert moon.run(["run", "--help"], cwd=f.checkout) == 0
    assert f.moon_calls()[0]["args"] == ["run", "--help"]


def test_the_cli_hands_everything_after_moon_through(tmp_path, monkeypatch):
    f = Fixture(tmp_path)
    monkeypatch.chdir(f.checkout)
    assert cli.main(["moon", "run", "cli:build", "--summary", "detailed", "-f"]) == 0
    assert f.moon_calls()[0]["args"] == ["run", "cli:build", "--summary", "detailed", "-f"]
    assert "moon" in cli.build_parser().format_help()


@pytest.mark.parametrize("state", ["missing", "foreign", "failed", "ready"])
def test_engine_only_runs_an_own_jar_after_a_successful_build(tmp_path, monkeypatch, state):
    f = Fixture(tmp_path, moon_exit=7 if state == "failed" else 0)
    monkeypatch.chdir(f.project)
    monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + os.environ["PATH"])
    root = f.checkout / "engine/skill-manager"
    jar = root / "dist/skill-manager.jar"
    jar.parent.mkdir(parents=True)
    (root / "SkillManager.java").touch()
    if state == "foreign":
        outside = tmp_path / "other.jar"
        outside.touch()
        jar.symlink_to(outside)
    elif state != "missing":
        jar.touch()
    record = tmp_path / "java-call"
    executable(tmp_path / "bin/java", f"""#!/bin/sh
printf '%s\\n' "$SKILL_MANAGER_HOME" "$SKILL_MANAGER_INSTALL_DIR" "$@" > "{record}"
exit 13
""")
    rc = cli.main(["engine", "repo", "env", "two words", "--json"])
    assert f.moon_calls()[0]["args"] == ["run", "engine-cli:build"]
    assert "repo env tla-spec-dev" in f.pin_calls.read_text()
    if state == "ready":
        assert rc == 13
        assert record.read_text().splitlines() == [
            str(f.home), str(root), "--enable-native-access=ALL-UNNAMED", "-jar",
            str(jar), "repo", "env", "two words", "--json"]
    else:
        assert rc == (7 if state == "failed" else moon.REFUSED_EXIT)
        assert not record.exists()


def test_plugin_source_refuses_inherited_engine(tmp_path, monkeypatch):
    f = Fixture(tmp_path)
    (f.project / "skill-manager-repo.toml").write_text('[repo]\nname = "tla-spec-dev"\n')
    root = f.project / "engine/skill-manager"
    root.mkdir(parents=True)
    (root / "SkillManager.java").touch()
    monkeypatch.chdir(root)
    doc, reason, _ = moon.describe(f.project / ".skill-manager", "tla-spec-dev", root)
    assert doc is None and str(f.project) in reason and str(f.checkout) in reason
    assert cli.main(["engine", "--version"]) == moon.REFUSED_EXIT
    assert cli.main(["moon", "--repo", "tla-spec-dev", "run", "engine-cli:build"]) == moon.REFUSED_EXIT
    assert not f.moon_calls()
