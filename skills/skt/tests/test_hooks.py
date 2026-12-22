import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_check import make_unit_upstream, unit_record, advance_upstream  # noqa: E402
from test_status import make_home, make_repo  # noqa: E402

# SI-16: skt is a CONTAINED SKILL now. Its source stays beside these tests
# (skills/skt/src), but the hooks LIFTED to the carrier plugin root, which is
# three levels up: tests -> skills/skt -> skills -> <plugin root>.
SKT_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = Path(__file__).resolve().parents[3]
HOOKS = PLUGIN_ROOT / "hooks"


def run_hook(script: str, home: Path, cwd: Path) -> subprocess.CompletedProcess:
    env = {
        "HOME": str(home.parent.parent),  # no lookup of the operator account in a minimal environment
        "PATH": "/usr/bin:/bin",  # deliberately minimal: macOS python3 is 3.9
        "SKT_PYTHON": sys.executable,  # the override the probe honors
        "SKILL_MANAGER_HOME": str(home),
        "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT),
        "CLAUDE_SESSION_ID": "test-session",
    }
    return subprocess.run(
        ["bash", str(HOOKS / script)], capture_output=True, text=True, cwd=cwd, env=env
    )


def seed_cache(home: Path, cwd: Path) -> None:
    """One explicit live check, as SessionStart's bounded refresh would run.

    PostToolUse is contract-cache-only: without this seed it reports
    cache_state=missing and stays silent.
    """
    subprocess.run(
        [sys.executable, str(SKT_ROOT / "src" / "skt" / "cli.py"), "check"],
        capture_output=True, text=True, cwd=cwd,
        env={"HOME": str(home.parent.parent), "PATH": "/usr/bin:/bin", "SKILL_MANAGER_HOME": str(home)},
        check=False,
    )


def test_hooks_json_references_existing_executables():
    config = json.loads((HOOKS / "hooks.json").read_text())
    events = config["hooks"]
    assert set(events) == {"SessionStart", "PostToolUse"}
    for event, matchers in events.items():
        for matcher in matchers:
            for hook in matcher["hooks"]:
                assert hook["type"] == "command"
                script = hook["command"].replace("${CLAUDE_PLUGIN_ROOT}", str(PLUGIN_ROOT)).strip('"')
                path = Path(script)
                assert path.is_file(), f"{event} references missing {path}"
                assert os.access(path, os.X_OK), f"{path} not executable"


def test_session_start_injects_report_and_logs(tmp_path):
    repo = make_repo(tmp_path / "repo")
    home = make_home(repo, units={"alpha": {}})
    proc = run_hook("skt-session-start.sh", home, repo)
    assert proc.returncode == 0
    assert "skt status" in proc.stdout  # the report header
    assert "alpha" in proc.stdout
    log = home / "logs" / "skt" / "hook.log"
    assert log.is_file()
    line = log.read_text().strip()
    assert "session-start" in line and "status-injected" in line and "test-session" in line


def test_session_start_never_fails_without_skt(tmp_path):
    repo = make_repo(tmp_path / "repo")
    home = tmp_path / "not-a-home"
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "SKILL_MANAGER_HOME": str(home)}
    proc = subprocess.run(
        ["bash", str(HOOKS / "skt-session-start.sh")],
        capture_output=True, text=True, cwd=repo, env=env,
    )
    assert proc.returncode == 0


def test_post_tool_silent_when_current(tmp_path):
    repo = make_repo(tmp_path / "repo")
    bare, tip = make_unit_upstream(tmp_path, "alpha")
    home = make_home(repo, units={"alpha": unit_record(bare, tip)})
    seed_cache(home, repo)
    proc = run_hook("skt-post-tool.sh", home, repo)
    assert proc.returncode == 0
    assert proc.stdout.strip() == ""


def test_post_tool_notifies_on_stale_unit(tmp_path):
    repo = make_repo(tmp_path / "repo")
    bare, tip = make_unit_upstream(tmp_path, "alpha")
    home = make_home(repo, units={"alpha": unit_record(bare, tip)})
    advance_upstream(bare, tmp_path)
    seed_cache(home, repo)
    proc = run_hook("skt-post-tool.sh", home, repo)
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    context = payload["hookSpecificOutput"]["additionalContext"]
    assert "new version available for alpha" in context
    log = home / "logs" / "skt" / "hook.log"
    assert "post-tool" in log.read_text()


# --------------------------------------------------------------------------
# MRC-4 (skill-manager#467): the hook runs the skt of the home that owns the
# working directory, and a second load in one session start prints nothing.
# --------------------------------------------------------------------------

def pin_skt(home: Path, trace: Path) -> Path:
    """Give `home` its own `bin/cli/skt`: it records that it ran, then runs skt."""
    shim = home / "bin" / "cli" / "skt"
    shim.parent.mkdir(parents=True, exist_ok=True)
    shim.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' '{home}' >> '{trace}'\n"
        f"exec '{sys.executable}' '{SKT_ROOT / 'src' / 'skt' / 'cli.py'}' \"$@\"\n"
    )
    shim.chmod(0o755)
    return shim


def run_session_start(cwd: Path, *, session: str | None = "sess-1", source: str = "startup",
                      env_extra: dict | None = None, path: str = "/usr/bin:/bin",
                      payload: str | None = None) -> subprocess.CompletedProcess:
    """Run the hook as an agent does: the input on stdin, no SKILL_MANAGER_HOME."""
    env = {"PATH": path, "SKT_PYTHON": sys.executable, "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT)}
    env.update(env_extra or {})
    if payload is None:
        fields = {"cwd": str(cwd), "hook_event_name": "SessionStart", "source": source}
        if session is not None:
            fields = {"session_id": session, **fields}
        payload = json.dumps(fields)
    return subprocess.run(
        ["bash", str(HOOKS / "skt-session-start.sh")],
        capture_output=True, text=True, cwd=cwd, env=env, input=payload,
    )


@pytest.fixture
def two_homes(tmp_path):
    """A root-like home whose skt leads PATH, and a checkout that owns its own home."""
    trace = tmp_path / "skt.trace"
    outer = make_home(tmp_path / "outer", units={"outer-unit": {}})
    pin_skt(outer, trace)
    repo = make_repo(tmp_path / "work" / "my repo")   # a space: the command is not word-split
    inner = make_home(repo, units={"inner-unit": {}})
    pin_skt(inner, trace)
    path = f"{outer / 'bin' / 'cli'}:/usr/bin:/bin"
    return {"trace": trace, "outer": outer, "inner": inner, "repo": repo, "path": path,
            "env": {"HOME": str(tmp_path), "SKT_ROOT_HOME": str(outer), "TMPDIR": str(tmp_path / "tmp")}}


def ran_from(trace: Path) -> set[str]:
    return set(trace.read_text().split("\n")) - {""} if trace.exists() else set()


def test_session_start_runs_the_skt_of_the_home_that_owns_the_directory(two_homes):
    sub = two_homes["repo"] / "src" / "deep"
    sub.mkdir(parents=True)
    proc = run_session_start(sub, env_extra=two_homes["env"], path=two_homes["path"])
    assert proc.returncode == 0
    assert "inner-unit" in proc.stdout and "outer-unit" not in proc.stdout
    assert ran_from(two_homes["trace"]) == {str(two_homes["inner"])}, \
        "PATH leads with the outer home's skt; the walk up from cwd must win"
    line = (two_homes["inner"] / "logs" / "skt" / "hook.log").read_text().strip()
    assert "session=sess-1 status-injected" in line, "the session id comes from the hook input"


def test_session_start_falls_back_to_path_when_no_ancestor_home_holds_skt(two_homes, tmp_path):
    elsewhere = make_repo(tmp_path / "elsewhere")
    proc = run_session_start(elsewhere, env_extra=two_homes["env"], path=two_homes["path"])
    assert proc.returncode == 0
    assert ran_from(two_homes["trace"]) == {str(two_homes["outer"])}
    assert "outer-unit" in proc.stdout


def test_a_second_load_in_one_session_prints_nothing(two_homes):
    kwargs = {"env_extra": two_homes["env"], "path": two_homes["path"]}
    first = run_session_start(two_homes["repo"], **kwargs)
    second = run_session_start(two_homes["repo"], **kwargs)
    assert "skt status" in first.stdout
    assert second.returncode == 0 and second.stdout == ""
    lines = (two_homes["inner"] / "logs" / "skt" / "hook.log").read_text().splitlines()
    assert [line.rsplit(" ", 1)[1] for line in lines] == ["status-injected", "duplicate-suppressed"]


def test_two_loads_started_together_report_once(two_homes, tmp_path):
    env = {"PATH": two_homes["path"], "SKT_PYTHON": sys.executable,
           "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT), **two_homes["env"]}
    payload = json.dumps({"session_id": "sess-race", "source": "startup"})
    # The hook bounds its stdin read at one second. Sequential communicate()
    # can leave later hooks without an ID while the first prints its report.
    # Give every process its own ready input before waiting for any of them.
    request = tmp_path / "session.json"
    request.write_text(payload)
    procs = []
    for _ in range(4):
        with request.open() as stream:
            procs.append(subprocess.Popen(["bash", str(HOOKS / "skt-session-start.sh")],
                                          cwd=two_homes["repo"], env=env, stdin=stream,
                                          stdout=subprocess.PIPE, text=True))
    outs = [p.communicate(timeout=60)[0] for p in procs]
    log = (two_homes["inner"] / "logs/skt/hook.log").read_text()
    assert log.count("session=sess-race ") == 4, log
    assert all(p.returncode == 0 for p in procs)
    assert sum(1 for out in outs if "skt status" in out) == 1
    assert sum(1 for out in outs if out == "") == 3


def test_another_session_and_another_source_each_get_their_report(two_homes):
    kwargs = {"env_extra": two_homes["env"], "path": two_homes["path"]}
    assert "skt status" in run_session_start(two_homes["repo"], **kwargs).stdout
    assert "skt status" in run_session_start(two_homes["repo"], session="sess-2", **kwargs).stdout
    # compaction drops the report from context: the same session is oriented again
    assert "skt status" in run_session_start(two_homes["repo"], source="compact", **kwargs).stdout


def test_session_dedup_spans_clock_boundary_without_renewing(two_homes, tmp_path):
    clock = tmp_path / "date"
    clock.write_text('#!/bin/sh\nif [ "$1" = +%s ]; then echo "$TEST_TIME"; else exec /bin/date "$@"; fi\n')
    clock.chmod(0o755)

    def load(now):
        env = {**two_homes["env"], "TEST_TIME": str(now), "SKT_HOOK_DEDUP_WINDOW": "60"}
        result = run_session_start(two_homes["repo"], env_extra=env, path=f"{tmp_path}:{two_homes['path']}")
        assert result.returncode == 0
        return result.stdout

    assert "skt status" in load(119)
    assert load(121) == ""
    assert load(178) == ""
    assert "skt status" in load(179)


def test_the_window_bounds_the_silence(two_homes):
    """The same source again, after the window, is a new session start."""
    env = {**two_homes["env"], "SKT_HOOK_DEDUP_WINDOW": "1"}
    import time
    assert "skt status" in run_session_start(two_homes["repo"], env_extra=env, path=two_homes["path"]).stdout
    time.sleep(2.1)
    assert "skt status" in run_session_start(two_homes["repo"], env_extra=env, path=two_homes["path"]).stdout
    off = {**two_homes["env"], "SKT_HOOK_DEDUP_WINDOW": "0"}
    for _ in range(2):
        assert "skt status" in run_session_start(two_homes["repo"], env_extra=off, path=two_homes["path"]).stdout


def test_dedup_fails_open(two_homes):
    kwargs = {"env_extra": two_homes["env"], "path": two_homes["path"]}
    # no session id anywhere: nothing to key on, so every load reports
    for _ in range(2):
        assert "skt status" in run_session_start(two_homes["repo"], session=None, **kwargs).stdout
    # input that is not JSON at all
    for _ in range(2):
        proc = run_session_start(two_homes["repo"], payload="not json \x00 at all", **kwargs)
        assert proc.returncode == 0 and "skt status" in proc.stdout
    # a claims directory that cannot be written
    claims = two_homes["inner"] / "logs" / "skt" / ".session-start"
    claims.mkdir(parents=True, exist_ok=True)
    claims.chmod(0o500)
    try:
        for _ in range(2):
            proc = run_session_start(two_homes["repo"], session="sess-ro", **kwargs)
            assert proc.returncode == 0 and "skt status" in proc.stdout
    finally:
        claims.chmod(0o700)


def test_session_start_does_not_hang_on_a_stdin_that_is_never_closed(two_homes):
    env = {"PATH": two_homes["path"], "SKT_PYTHON": sys.executable,
           "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT), **two_homes["env"]}
    proc = subprocess.Popen(["bash", str(HOOKS / "skt-session-start.sh")], cwd=two_homes["repo"],
                            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert proc.wait(timeout=30) == 0
        assert "skt status" in proc.stdout.read()
    finally:
        proc.stdin.close()
        if proc.poll() is None:
            proc.kill()


def test_post_tool_runs_the_owning_home_s_skt_and_keys_on_the_input_session(two_homes, tmp_path):
    bare, tip = make_unit_upstream(tmp_path, "alpha")
    (two_homes["inner"] / "installed" / "alpha.json").write_text(json.dumps({
        "name": "alpha", "version": "1.0.0", "unitKind": "SKILL",
        "origin": f"https://github.com/x/alpha", "gitHash": "a" * 40, "gitRef": "main",
        **unit_record(bare, tip)}))
    (two_homes["inner"] / "installed" / "alpha.projections.json").write_text("{}")
    advance_upstream(bare, tmp_path)
    seed_cache(two_homes["inner"], two_homes["repo"])
    two_homes["trace"].unlink(missing_ok=True)

    def post_tool(session: str) -> subprocess.CompletedProcess:
        env = {"PATH": two_homes["path"], "SKT_PYTHON": sys.executable,
               "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT), **two_homes["env"]}
        return subprocess.run(
            ["bash", str(HOOKS / "skt-post-tool.sh")], capture_output=True, text=True,
            cwd=two_homes["repo"], env=env,
            input=json.dumps({"session_id": session, "hook_event_name": "PostToolUse",
                              "tool_response": "x" * 20000}))

    first = post_tool("sess-a")
    assert "new version available" in json.loads(first.stdout)["hookSpecificOutput"]["additionalContext"]
    assert ran_from(two_homes["trace"]) == {str(two_homes["inner"])}
    assert post_tool("sess-a").stdout.strip() == "", "the same session is told once per check result"
    assert post_tool("sess-b").stdout.strip() != "", "another session is told too"
    log = (two_homes["inner"] / "logs" / "skt" / "hook.log").read_text()
    assert "session=sess-a check-notified" in log and "session=sess-b check-notified" in log
