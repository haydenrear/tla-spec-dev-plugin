"""Regressions for checkpoint-2 hook-contract findings (issue #82)."""

import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from skt import check as check_mod  # noqa: E402
from skt import ticket as ticket_mod  # noqa: E402

from test_check import advance_upstream, make_unit_upstream, unit_record  # noqa: E402
from test_hooks import HOOKS, seed_cache  # noqa: E402
from test_status import make_home, make_repo  # noqa: E402
from test_ticket_publish import fake_giw  # noqa: E402


@pytest.fixture(autouse=True)
def isolate_root_home(tmp_path, monkeypatch):
    monkeypatch.delenv("SKILL_MANAGER_HOME", raising=False)
    monkeypatch.setenv("SKT_ROOT_HOME", str(tmp_path / "fake-root" / ".skill-manager"))


def run_post_tool(home: Path, cwd: Path, *, with_home_env: bool = True, payload: str | None = None) -> subprocess.CompletedProcess:
    env = {
        "HOME": str(home.parent.parent),  # no lookup of the operator account in a minimal environment
        "PATH": "/usr/bin:/bin",
        "SKT_PYTHON": sys.executable,
        "CLAUDE_PLUGIN_ROOT": str(Path(__file__).resolve().parents[3]),
        "CLAUDE_SESSION_ID": "dedup-session",
    }
    if with_home_env:
        env["SKILL_MANAGER_HOME"] = str(home)
    return subprocess.run(
        ["bash", str(HOOKS / "skt-post-tool.sh")],
        capture_output=True, text=True, cwd=cwd, env=env, input=payload,
    )


def test_post_tool_dedups_without_home_env(tmp_path):
    """A session launched without SKILL_MANAGER_HOME (bare `claude` at the
    operator root) must get the same once-per-result contract. The
    env-gated dedup skipped the marker entirely in that case and
    re-injected the whole notification block on EVERY tool call — pure
    context waste, compounding with any chronic notification."""
    repo = make_repo(tmp_path / "repo")
    bare, tip = make_unit_upstream(tmp_path, "alpha")
    home = make_home(repo, units={"alpha": unit_record(bare, tip)})
    advance_upstream(bare, tmp_path)
    seed_cache(home, repo)
    first = run_post_tool(home, repo, with_home_env=False)
    assert first.returncode == 0
    assert "new version available" in json.loads(first.stdout)["hookSpecificOutput"]["additionalContext"]
    second = run_post_tool(home, repo, with_home_env=False)
    assert second.returncode == 0
    assert second.stdout.strip() == "", "no-home-env session must not re-inject per tool call"


def test_post_tool_notifies_once_per_check_result(tmp_path):
    repo = make_repo(tmp_path / "repo")
    bare, tip = make_unit_upstream(tmp_path, "alpha")
    home = make_home(repo, units={"alpha": unit_record(bare, tip)})
    advance_upstream(bare, tmp_path)
    seed_cache(home, repo)
    first = run_post_tool(home, repo)
    assert first.returncode == 0
    assert "new version available" in json.loads(first.stdout)["hookSpecificOutput"]["additionalContext"]
    second = run_post_tool(home, repo)
    assert second.returncode == 0
    assert second.stdout.strip() == "", "same cached result must not re-inject"
    log = (home / "logs" / "skt" / "hook.log").read_text()
    assert log.count("check-notified") == 1


def test_post_tool_cold_home_is_cache_only_and_fast(tmp_path):
    """Issue #19: a home cloned without cache/ must not turn PostToolUse
    into a live check — the hook stays under 1s and NEVER repairs the
    cache itself, so the second call is exactly as cheap as the first."""
    import time

    repo = make_repo(tmp_path / "repo")
    bare, tip = make_unit_upstream(tmp_path, "alpha")
    home = make_home(repo, units={"alpha": unit_record(bare, tip)})
    advance_upstream(bare, tmp_path)  # a pending notification the hook must NOT go fetch
    for attempt in ("cold", "still-cold"):
        t0 = time.monotonic()
        proc = run_post_tool(home, repo)
        elapsed = time.monotonic() - t0
        assert proc.returncode == 0
        assert proc.stdout.strip() == "", f"{attempt}: stale state must not be injected as current"
        assert elapsed < 1.0, f"{attempt}: cache-only hook took {elapsed:.2f}s"
    assert not (home / "cache" / "skt-check.json").exists(), "the hook path must not write the cache"


def test_network_budget_yields_unverifiable_not_late(tmp_path, monkeypatch):
    repo = make_repo(tmp_path / "repo")
    units = {}
    for i in range(4):
        bare, tip = make_unit_upstream(tmp_path, f"unit{i}")
        units[f"unit{i}"] = unit_record(bare, tip)
    make_home(repo, units=units)

    def slow_tip(origin, ref, **_kw):  # accepts the live path's deadline kwarg
        import time

        time.sleep(0.5)
        return "0" * 40

    monkeypatch.setattr(check_mod, "_remote_tip", slow_tip)
    monkeypatch.setattr(check_mod, "NETWORK_BUDGET_SECONDS", 0.2)
    report = check_mod.collect(repo)
    assert len(report["unverifiable"]) >= 1, "budget-exceeded units become unverifiable"


def test_close_refuses_unrelated_checkout_with_edited_home(tmp_path, monkeypatch, capsys):
    # The worktree being closed has an edited unit; cwd is somewhere else
    # with a clean home. The note must name the worktree's edited unit.
    elsewhere = make_repo(tmp_path / "elsewhere")
    make_home(elsewhere, units={})
    wt_repo = make_repo(tmp_path / "wt-repo")
    bare, tip = make_unit_upstream(tmp_path, "alpha")
    wt_home = make_home(wt_repo, units={"alpha": unit_record(bare, tip)})
    unit_dir = wt_home / "skills" / "alpha"
    subprocess.run(["git", "clone", "-q", str(bare), str(unit_dir)], check=True)
    (unit_dir / "SKILL.md").write_text("# improved\n")

    giw = fake_giw(monkeypatch)
    giw.wt_info = lambda t, **k: types.SimpleNamespace(
        worktree=str(wt_repo), branch="feature/T-1", close="wt close T-1",
        launch=None, if_exit_8=None, propagate=None,
    )
    monkeypatch.chdir(elsewhere)
    assert ticket_mod.run("close", "T-1") == 20
    assert "Cannot verify" in capsys.readouterr().err
    assert (unit_dir / "SKILL.md").read_text() == "# improved\n"


def test_post_tool_drains_large_stdin_payload_within_timeout(tmp_path):
    """Codex pipes the whole tool result on stdin; a hook that never reads
    it can EPIPE the writer. A 300 KB payload must exit 0 inside the
    hooks.json timeout."""
    import time

    timeout = json.loads((HOOKS / "hooks.json").read_text())["hooks"]["PostToolUse"][0]["hooks"][0]["timeout"]
    assert timeout == 5
    repo = make_repo(tmp_path / "repo")
    home = make_home(repo, units={})
    t0 = time.monotonic()
    proc = run_post_tool(home, repo, payload="x" * 300_000)
    assert proc.returncode == 0
    assert time.monotonic() - t0 < timeout


def _post_tool_process(home: Path, cwd: Path, tmp_path: Path) -> subprocess.Popen:
    env = {
        "HOME": str(home.parent.parent),  # no lookup of the operator account in a minimal environment
        "PATH": "/usr/bin:/bin",
        "SKT_PYTHON": sys.executable,
        "CLAUDE_PLUGIN_ROOT": str(Path(__file__).resolve().parents[3]),
        "CLAUDE_SESSION_ID": "drain-session",
        "SKILL_MANAGER_HOME": str(home),
    }
    out = (tmp_path / "hook.out").open("w")
    return subprocess.Popen(["bash", str(HOOKS / "skt-post-tool.sh")], cwd=cwd, env=env,
                            stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT)


def test_post_tool_does_not_hang_on_a_stdin_that_is_never_closed(tmp_path):
    """Found by the sktHooks graph after #291: its node runs the hook with an
    inherited stdin that nobody closes. A plain `cat` drain waited forever, and
    the cat outlived the killed hook. The drain is bounded, and nothing is left
    reading the pipe once the hook has exited."""
    import time

    repo = make_repo(tmp_path / "repo")
    home = make_home(repo, units={})
    proc = _post_tool_process(home, repo, tmp_path)
    try:
        t0 = time.monotonic()
        assert proc.wait(timeout=5) == 0
        assert time.monotonic() - t0 < 5
        with pytest.raises(BrokenPipeError):   # no surviving reader holds the pipe
            proc.stdin.write(b"late")
            proc.stdin.flush()
    finally:
        # Only this test's own process, by the handle it holds. Closing stdin
        # also ends a drain a broken hook might have left reading it.
        try:
            proc.stdin.close()
        except BrokenPipeError:
            pass
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_post_tool_reads_a_large_payload_to_the_end(tmp_path):
    """The bound must not cut a real payload short: a writer that gets EPIPE
    mid-payload is the failure the drain exists to prevent."""
    repo = make_repo(tmp_path / "repo")
    home = make_home(repo, units={})
    proc = _post_tool_process(home, repo, tmp_path)
    try:
        proc.stdin.write(b"x" * 5_000_000)   # raises BrokenPipeError if the drain stopped early
        proc.stdin.close()
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
