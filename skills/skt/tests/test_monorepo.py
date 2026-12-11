"""MRC-14 (skill-manager#477): mono-repos in `skt status`, `skt repo`, and teardown.

The derived file is skill-manager's (`<home>/cache/mono-repos/<repo>.json`);
these tests write one by hand in the shape `repo show --json` has and check
what skt makes of it. Real git for the HEAD reader; a faked skill-manager for
the two places a CLI is started (`skt repo` with no file, and the release
before a home is removed).
"""

from __future__ import annotations

import hashlib
import json
import stat
import subprocess
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from skt import monorepo, status  # noqa: E402
from skt import publish as publish_mod  # noqa: E402
from skt import sweep as sweep_mod  # noqa: E402
from skt import ticket as ticket_mod  # noqa: E402
from test_status import make_home, make_repo  # noqa: E402
from test_ticket_publish import fake_giw  # noqa: E402
from test_ticket_sweep import CLEAN_VERDICT, add_worktree, epic_repo  # noqa: E402

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
GIT_ID = ["-c", "user.email=t@t", "-c", "user.name=t"]


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("SKT_ROOT_HOME", str(tmp_path / "fake-root" / ".skill-manager"))
    monkeypatch.delenv("SKILL_MANAGER_HOME", raising=False)
    monkeypatch.setenv("PATH", "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin")


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", "-C", str(cwd), *GIT_ID, *args],
                          capture_output=True, text=True, check=True).stdout.strip()


def install_repo(home: Path, name: str = "acme", *, members: list[dict] | None = None,
                 derived: bool = True, **overrides) -> dict:
    """Records for one mono-repo, a real checkout at `repos/<name>`, and its derived file."""
    (home / "installed" / name).mkdir(parents=True, exist_ok=True)
    (home / "installed" / f"{name}.json").write_text(json.dumps({"name": name, "unitKind": "REPO"}))
    checkout = make_repo(home / "repos" / name)
    manifest = checkout / "skill-manager-repo.toml"
    manifest.write_text(f'[repo]\nname = "{name}"\nversion = "1.2.3"\nmembers = ["skills/*"]\n')
    git("add", "-A", cwd=checkout)
    git("commit", "-q", "-m", "manifest", cwd=checkout)
    commit = git("rev-parse", "HEAD", cwd=checkout)
    members = members if members is not None else [
        {"name": f"{name}/alpha", "unit": "alpha", "kind": "skill", "path": "skills/alpha",
         "holds_flat_name": True, "skills": []},
        {"name": f"{name}/beta", "unit": "beta", "kind": "plugin", "path": "plugins/beta",
         "holds_flat_name": True,
         "skills": [{"name": f"{name}/beta:inner", "path": "plugins/beta/skills/inner"}]},
    ]
    doc = {
        "schema": 1, "name": name, "version": "1.2.3", "description": "fixture",
        "home": str(home), "holding": "primary",
        "checkout": {"path": str(checkout), "writable": True, "commit": commit,
                     "branch": "main", "detached": False},
        "manifest": str(manifest),
        "source_roots": [{"name": "cli", "path": "cli", "language": "python",
                          "absolute_path": str(checkout / "cli"), "present": True}],
        "members": members,
        "cache": {"classes": [{"class": "repos", "mode": "shared", "layer": "monorepo"}],
                  "dirs": [{"name": "moon-store", "mode": "shared",
                            "absolute_path": str(checkout / ".moon/cache")}]},
        "build": {
            "declared": True, "runner": "moon", "version": "2.6.8", "provisioned": True,
            "installed_version": "2.6.8", "pin_matches": True,
            "cache": {"mode": "shared", "store": "/store/acme"},
            "run_log": str(home / "logs" / "repo-build" / f"{name}.jsonl"),
            "targets": [
                {"target": "cli:build", "project": "cli", "task": "build", "state": "never-run",
                 "last_run": None},
                {"target": "workflows:smoke", "project": "workflows", "task": "smoke",
                 "state": "never-run", "last_run": None},
            ],
            "targets_error": None, "workflows": ["workflows:smoke"],
        },
        "agent": {"declared": True, "summary": "A fixture repository.",
                  "status_lines": ["build: skt moon run cli:build", "ask before touching plugins/"],
                  "entry_points": [{"name": "cli", "path": "cli/main.py",
                                    "absolute_path": str(checkout / "cli/main.py"), "present": True}],
                  "notes": None, "unknown": {}, "raw": {}},
        "dependencies": [],
        "derived": {"schema": 1, "kind": "skill-manager/mono-repo-derived",
                    "path": str(monorepo.derived_file(home, name)), "commit": commit,
                    "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
                    "generated_at": "2026-12-07T20:00:00Z"},
        "tables": ["repo"], "problems": [],
    }
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(doc.get(key), dict):
            doc[key].update(value)
        else:
            doc[key] = value
    build = doc.get("build") if isinstance(doc.get("build"), dict) else {}
    if build.get("provisioned") and build.get("installed_version"):
        _install_runner(home, name, build["installed_version"])
    if derived:
        path = monorepo.derived_file(home, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc))
    return {"checkout": checkout, "commit": commit, "doc": doc, "manifest": manifest}


# --------------------------------------------------------------- reading


def test_a_home_with_no_mono_repo_reports_none_and_prints_no_section(tmp_path):
    make_repo(tmp_path)
    home = make_home(tmp_path, units={"alpha": {}})
    assert monorepo.names(home) == []
    report = status.collect(tmp_path)
    assert report["schema"] == status.SCHEMA_VERSION == 5
    assert report["mono_repos"] == []
    assert "mono-repos" not in status.render_text(report)


def test_a_units_record_directory_is_not_mistaken_for_a_mono_repo(tmp_path):
    home = make_home(tmp_path, units={"alpha": {}})
    (home / "installed" / "alpha").mkdir()          # a directory beside a SKILL record
    (home / "installed" / "orphan").mkdir()         # a directory with no record at all
    (home / "cache" / monorepo.DERIVED_DIR).mkdir(parents=True)
    assert monorepo.names(home) == []


def test_status_prints_the_section_from_the_derived_file(tmp_path):
    make_repo(tmp_path)
    home = make_home(tmp_path)
    made = install_repo(home)
    report = status.collect(tmp_path)
    (row,) = report["mono_repos"]
    assert row["name"] == "acme" and row["commit"] == made["commit"]
    assert row["holding"] == "primary" and row["writable"] is True
    assert row["members"] == 2 and row["members_without_flat_name"] == []
    assert row["runner"]["targets"] == 2 and row["runner"]["workflows"] == 1
    assert row["cache"] == {"repos": "shared", "runner_store": "shared"}
    assert row["derived"]["current"] is True and row["problems"] == []

    text = status.render_text(report)
    assert "mono-repos 1 — how-to: the `mono-repo` skill" in text
    assert (f"  acme@{made['commit'][:7]} primary, writable — 2 members; "
            "moon 2.6.8 provisioned, 2 targets (1 workflow); "
            "cache repos=shared, moon-store=shared") in text
    # The repository's own lines, verbatim and in order.
    assert "    | build: skt moon run cli:build\n    | ask before touching plugins/" in text
    assert "    !" not in text


def test_the_status_path_starts_no_process_for_a_mono_repo(tmp_path, monkeypatch):
    home = make_home(tmp_path)
    install_repo(home)

    def refuse(*args, **kwargs):
        raise AssertionError(f"a process was started: {args}")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(subprocess, "run", refuse)
    rows = monorepo.read_all(home)
    assert rows[0]["derived"]["current"] is True
    assert monorepo.status_lines(rows)


def test_stale_derived_data_is_a_problem_naming_the_fix(tmp_path):
    home = make_home(tmp_path)
    made = install_repo(home)
    (made["checkout"] / "x.txt").write_text("x")
    git("add", "-A", cwd=made["checkout"])
    git("commit", "-q", "-m", "by hand", cwd=made["checkout"])
    now = git("rev-parse", "HEAD", cwd=made["checkout"])

    (row,) = monorepo.read_all(home)
    assert row["derived"]["current"] is False
    assert made["commit"][:7] in row["derived"]["reason"] and now[:7] in row["derived"]["reason"]
    text = "\n".join(monorepo.status_lines([row]))
    assert f"    ! derived data is stale (generated at {made['commit'][:7]}" in text
    assert f"run `skill-manager repo derive acme --home {home}`" in text


def test_an_edited_manifest_is_stale_too(tmp_path):
    home = make_home(tmp_path)
    made = install_repo(home)
    made["manifest"].write_text(made["manifest"].read_text() + "# edited\n")
    (row,) = monorepo.read_all(home)
    assert row["derived"]["current"] is False and "manifest" in row["derived"]["reason"]


def test_missing_derived_data_names_the_command_and_nothing_else(tmp_path):
    home = make_home(tmp_path)
    install_repo(home, derived=False)
    (row,) = monorepo.read_all(home)
    assert row["derived"]["exists"] is False
    lines = monorepo.status_lines([row])
    assert lines[1] == f"  acme — no derived data: run `skill-manager repo derive acme --home {home}`"


def test_a_member_without_its_flat_name_and_an_unprovisioned_runner_are_named(tmp_path):
    home = make_home(tmp_path)
    install_repo(
        home,
        members=[{"name": "acme/alpha", "kind": "skill", "path": "skills/alpha",
                  "holds_flat_name": False, "skills": []}],
        build={"provisioned": False, "pin_matches": False, "targets": [],
               "targets_error": "not read: the runner is not provisioned in this home",
               "workflows": []},
        holding="link", checkout={"writable": False},
        problems=["acme/alpha: something disagrees"],
    )
    text = "\n".join(monorepo.status_lines(monorepo.read_all(home)))
    assert "link, read-only (a link to the parent's checkout) — 1 member;" in text
    assert "moon 2.6.8 NOT provisioned (skill-manager repo provision acme)" in text
    assert "no flat name (another unit holds it; address by qualified name): acme/alpha" in text
    assert "    ! acme/alpha: something disagrees" in text


def test_status_lines_are_bounded_whatever_the_file_says(tmp_path):
    home = make_home(tmp_path)
    install_repo(home, agent={"status_lines": ["ok"] + ["x" * 400] + ["two\nlines"]
                              + [f"line {i}" for i in range(20)]},
                 problems=[f"problem {i}" for i in range(9)])
    (row,) = monorepo.read_all(home)
    assert len(row["status_lines"]) == monorepo.MAX_STATUS_LINES
    assert all(len(line) <= monorepo.MAX_LINE_LENGTH and "\n" not in line for line in row["status_lines"])
    text = "\n".join(monorepo.status_lines([row]))
    assert text.count("    ! ") == monorepo.MAX_PROBLEMS + 1
    assert f"+{9 - monorepo.MAX_PROBLEMS} more (skt repo acme)" in text


# ------------------------------------------------------- HEAD without git


def test_head_is_read_for_a_clone_a_worktree_a_detached_head_and_a_packed_ref(tmp_path):
    repo = make_repo(tmp_path / "primary")
    first = git("rev-parse", "HEAD", cwd=repo)
    assert monorepo.head_commit(repo) == first

    worktree = tmp_path / "wt"
    git("worktree", "add", "-q", "--detach", str(worktree), "HEAD", cwd=repo)
    assert monorepo.head_commit(worktree) == first, "a detached git worktree"
    git("switch", "-q", "-c", "home/x-1", cwd=worktree)
    (worktree / "a.txt").write_text("a")
    git("add", "-A", cwd=worktree)
    git("commit", "-q", "-m", "a", cwd=worktree)
    second = git("rev-parse", "HEAD", cwd=worktree)
    assert monorepo.head_commit(worktree) == second, "a worktree on a branch: the ref is the clone's"
    assert monorepo.head_commit(repo) == first, "the primary did not move"

    git("pack-refs", "--all", cwd=repo)
    assert monorepo.head_commit(repo) == first, "a packed ref"
    assert monorepo.head_commit(worktree) == second
    assert monorepo.head_commit(tmp_path / "nowhere") is None


# ------------------------------------------------------------------ skt repo


def test_skt_repo_lists_and_shows_one_from_the_file(tmp_path, capsys, monkeypatch):
    make_repo(tmp_path)
    home = make_home(tmp_path)
    made = install_repo(home)
    assert monorepo.run(None, start=tmp_path) == 0
    assert "acme@" in capsys.readouterr().out

    def refuse(*args, **kwargs):
        raise AssertionError("skt repo started a process although the file is there")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    assert monorepo.run("acme", start=tmp_path) == 0
    out = capsys.readouterr().out
    assert "mono-repo acme@1.2.3" in out and "A fixture repository." in out
    assert f"checkout  {made['checkout']}" in out
    assert "acme/beta:inner" in out and "workflows:smoke" in out and "workflow" in out
    assert "repos         shared" in out
    assert f"from      {monorepo.derived_file(home, 'acme')}" in out

    assert monorepo.run("acme", as_json=True, start=tmp_path) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["source"] == "derived" and payload["freshness"]["current"] is True
    assert payload["repo"]["name"] == "acme"


def test_skt_repo_lays_the_run_log_over_the_files_targets(tmp_path, capsys):
    make_repo(tmp_path)
    home = make_home(tmp_path)
    made = install_repo(home)
    log = Path(made["doc"]["build"]["run_log"])
    log.parent.mkdir(parents=True)
    log.write_text(
        json.dumps({"at": "2026-12-07T21:00:00Z", "commit": made["commit"], "targets": [
            {"target": "cli:build", "hash": "abc", "cache": "miss", "status": "passed", "exit_code": 0}]})
        + "\n"
        + json.dumps({"at": "2026-12-07T21:05:00Z", "commit": made["commit"], "targets": [
            {"target": "cli:build", "hash": "abc", "cache": "hit", "status": "cached", "exit_code": None},
            {"target": "workflows:smoke", "hash": "def", "cache": "miss", "status": "failed",
             "exit_code": 1}]})
        + "\n"
    )
    assert monorepo.run("acme", as_json=True, start=tmp_path) == 0
    targets = {t["target"]: t for t in json.loads(capsys.readouterr().out)["repo"]["build"]["targets"]}
    assert targets["cli:build"]["state"] == "passed"
    assert targets["cli:build"]["last_run"]["cache"] == "hit", "the later line wins"
    assert targets["workflows:smoke"]["state"] == "failed"


def fake_cli(home: Path, body: str) -> Path:
    cli = home / "bin" / "cli" / "skill-manager"
    cli.parent.mkdir(parents=True, exist_ok=True)
    cli.write_text("#!/usr/bin/env bash\n" + body)
    cli.chmod(cli.stat().st_mode | stat.S_IEXEC)
    return cli


def test_skt_repo_asks_skill_manager_when_the_file_is_missing(tmp_path, capsys):
    make_repo(tmp_path)
    home = make_home(tmp_path)
    made = install_repo(home, derived=False)
    shown = dict(made["doc"])
    shown["derived"] = {"current": False}
    fake_cli(home, f'echo "$@" >> "{home}/calls.log"\ncat <<\'DOC\'\n{json.dumps(shown)}\nDOC\n')
    assert monorepo.run("acme", start=tmp_path) == 0
    out = capsys.readouterr().out
    assert "mono-repo acme@1.2.3" in out
    assert "from      skill-manager repo show --json" in out
    assert "repo show acme" in (home / "calls.log").read_text()


def test_skt_repo_refuses_an_unknown_name_and_lists_what_is_there(tmp_path, capsys):
    make_repo(tmp_path)
    home = make_home(tmp_path)
    install_repo(home)
    assert monorepo.run("nope", start=tmp_path) == 2
    err = capsys.readouterr().err
    assert "no mono-repo named 'nope'" in err and "installed: acme" in err


def test_the_cli_has_the_repo_verb(tmp_path):
    make_repo(tmp_path)
    home = make_home(tmp_path)
    install_repo(home)
    cli = Path(__file__).resolve().parents[1] / "src" / "skt" / "cli.py"
    proc = subprocess.run([sys.executable, str(cli), "repo", "acme"], capture_output=True, text=True,
                          cwd=tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert "mono-repo acme@1.2.3" in proc.stdout


# ---------------------------------------------------- no new hook (MRC-4 guard)


def test_the_plugin_registers_the_same_two_hooks_and_ships_the_same_two_scripts():
    """GOAL-one-hook-per-session: MRC-14 adds lines to the report, never a registration."""
    manifest = json.loads((PLUGIN_ROOT / "hooks" / "hooks.json").read_text())
    registered = {event: sum(len(group.get("hooks", [])) for group in groups)
                  for event, groups in manifest["hooks"].items()}
    assert registered == {"SessionStart": 1, "PostToolUse": 1}
    assert sorted(p.name for p in (PLUGIN_ROOT / "hooks").iterdir()) == [
        "hooks.json", "skt-post-tool.sh", "skt-session-start.sh"]
    # The one skill about mono-repos ships no hook surface of its own.
    skill = PLUGIN_ROOT / "skills" / "mono-repo"
    assert (skill / "SKILL.md").is_file()
    assert not (skill / "hooks").exists() and not (skill / ".claude-plugin").exists()


# --------------------------------------------- release before a home is removed


def releasing_cli(home: Path, *, release_exit: int = 0) -> Path:
    """A pin that passes the gate and logs (and answers) `repo release`."""
    log = home / "cli-calls.log"
    fake_cli(
        home,
        'case "$*" in *--help*) echo "      --into=<into>   The project home"; exit 0;; esac\n'
        f'echo "$@" >> "{log}"\n'
        f'case "$*" in "repo release"*) echo "acme: refused or released"; exit {release_exit};; esac\n'
        'case "$*" in "cache report"*) exit 2;; esac\n'
        f"cat <<'VERDICT'\n{CLEAN_VERDICT}\nVERDICT\n",
    )
    return log


def hold_repo(worktree: Path, name: str = "acme") -> Path:
    home = worktree / ".skill-manager"
    (home / "installed" / name).mkdir(parents=True, exist_ok=True)
    (home / "installed" / f"{name}.json").write_text(json.dumps({"name": name, "unitKind": "REPO"}))
    return home


def test_sweep_releases_a_homes_mono_repos_after_the_gate_and_before_removal(tmp_path, capsys):
    repo = epic_repo(tmp_path)
    path = add_worktree(repo, "T-80")
    home = hold_repo(path)
    log = releasing_cli(repo["home"])

    assert ticket_mod.run("sweep", None, start=repo["root"], yes=True, as_json=True) == 0
    payload = json.loads(capsys.readouterr().out)
    step = next(s for s in payload["steps"] if s["action"] == "removed")
    assert step["mono_repos"] == ["acme"]
    assert step["release"]["exit_code"] == 0
    assert step["release"]["command"].endswith(f"repo release --all --home {home}")
    calls = log.read_text()
    assert calls.index("home close-out") < calls.index(f"repo release --all --home {home}")
    assert not path.is_dir(), "then the worktree is removed"
    assert any("released mono-repo acme" in note for note in step["notes"])


def test_a_sweep_dry_run_shows_the_release_and_runs_nothing(tmp_path, capsys):
    repo = epic_repo(tmp_path)
    path = add_worktree(repo, "T-81")
    home = hold_repo(path)
    log = releasing_cli(repo["home"])

    assert ticket_mod.run("sweep", None, start=repo["root"], yes=False) == 0
    out = capsys.readouterr().out
    assert f"would run: skill-manager repo release --all --home {home}" in out
    assert "holds mono-repo acme" in out
    assert not log.exists() or "repo release" not in log.read_text()
    assert path.is_dir()


def test_a_refused_release_leaves_the_worktree_and_fails_the_step(tmp_path, capsys):
    repo = epic_repo(tmp_path)
    path = add_worktree(repo, "T-82")
    hold_repo(path)
    releasing_cli(repo["home"], release_exit=1)

    assert ticket_mod.run("sweep", None, start=repo["root"], yes=True) == 1
    out = capsys.readouterr().out
    assert "FAILED" in out and "`repo release --all` exited 1 for acme" in out
    assert "the worktree was NOT removed" in out
    assert path.is_dir()


def test_a_home_with_no_mono_repo_runs_no_release(tmp_path):
    repo = epic_repo(tmp_path)
    path = add_worktree(repo, "T-83")
    log = releasing_cli(repo["home"])
    result = sweep_mod.sweep(start=repo["root"], yes=True)
    assert result.count("removed") == 1 and not path.is_dir()
    assert "repo release" not in log.read_text()
    assert sweep_mod.sweep_json(result)["steps"][-1]["release"] is None


def _closing(monkeypatch, tmp_path, *, clean: bool = True):
    repo = epic_repo(tmp_path)
    path = add_worktree(repo, "T-90")
    home = hold_repo(path)
    calls: list[dict] = []

    def close(ticket, **kwargs):
        calls.append(kwargs)
        return types.SimpleNamespace(worktree=str(path), branch="feature/T-90", delete=None,
                                     home_work=None, dry_run_clean=clean)

    contract = types.SimpleNamespace(worktree=str(path), branch="feature/T-90", close="wt close T-90",
                                     launch="", if_exit_8=None, propagate=None)
    fake_giw(monkeypatch, wt_close=close, wt_info=lambda t, **k: contract)
    monkeypatch.setattr(publish_mod, "edited_units", lambda *_: [])
    return repo, home, calls


def test_ticket_close_releases_after_the_gate_accepts(tmp_path, monkeypatch, capsys):
    repo, home, calls = _closing(monkeypatch, tmp_path)
    log = releasing_cli(repo["home"])
    assert ticket_mod.run("close", "T-90") == 0
    assert calls == [{"dry_run": True}, {"force": False}], "the gate is asked, then the close runs"
    assert f"repo release --all --home {home}" in log.read_text()
    assert "released mono-repo acme" in capsys.readouterr().out


def test_ticket_close_dry_run_shows_the_release(tmp_path, monkeypatch, capsys):
    repo, home, calls = _closing(monkeypatch, tmp_path)
    log = releasing_cli(repo["home"])
    assert ticket_mod.run("close", "T-90", dry_run=True) == 0
    out = capsys.readouterr().out
    assert f"repo release --all --home {home}" in out and "would run" in out
    assert calls == [{"dry_run": True}]
    released = [line for line in log.read_text().splitlines() if line.startswith("repo release")]
    assert released and all(line.endswith("--dry-run") for line in released), "only ever a dry run"


def test_ticket_close_does_not_release_when_the_gate_refuses(tmp_path, monkeypatch):
    repo, home, calls = _closing(monkeypatch, tmp_path, clean=False)
    log = releasing_cli(repo["home"])
    ticket_mod.run("close", "T-90")
    assert not log.exists() or "repo release" not in log.read_text()


def test_ticket_close_stops_when_the_release_is_refused(tmp_path, monkeypatch, capsys):
    repo, home, calls = _closing(monkeypatch, tmp_path)
    releasing_cli(repo["home"], release_exit=1)
    assert ticket_mod.run("close", "T-90") == 4
    assert calls == [{"dry_run": True}], "the removal never ran"
    assert "close refused" in capsys.readouterr().out


def _install_runner(home: Path, repo: str, version: str) -> None:
    """The pinned runner as `build`/`repo provision` leave it: npm/<repo>/.../@moonrepo/cli."""
    pkg = home / "npm" / repo / "lib" / "node_modules" / "@moonrepo" / "cli"
    pkg.mkdir(parents=True)
    (pkg / "package.json").write_text(json.dumps({"name": "@moonrepo/cli", "version": version}))


def test_a_runner_provisioned_after_the_derived_data_is_not_called_unprovisioned(tmp_path):
    """MAN2-16: `build --stale` installs moon and moves no checkout, so the derived
    file still says `provisioned: false`. Status read that and printed
    "NOT provisioned (skill-manager repo provision ...)" over an installed runner.
    It must read what the home holds and name `repo derive` for the stale file."""
    home = make_home(tmp_path)
    install_repo(
        home,
        build={"provisioned": False, "pin_matches": False, "installed_version": None,
               "targets": [], "targets_error": "not read: the runner is not provisioned in this home",
               "workflows": []},
    )
    _install_runner(home, "acme", "2.6.8")
    (row,) = monorepo.read_all(home)
    assert row["derived"]["current"] is False
    assert "provisioned or removed" in row["derived"]["reason"]
    text = "\n".join(monorepo.status_lines([row]))
    assert "NOT provisioned" not in text
    assert "repo provision" not in text
    assert "moon 2.6.8 provisioned" in text
    assert f"skill-manager repo derive acme --home {home}" in text


def test_a_runner_removed_after_the_derived_data_is_not_called_provisioned(tmp_path):
    """The control: the file says provisioned, the home holds no runner."""
    home = make_home(tmp_path)
    install_repo(home)
    import shutil
    shutil.rmtree(home / "npm" / "acme")
    (row,) = monorepo.read_all(home)
    assert row["derived"]["current"] is False
    text = "\n".join(monorepo.status_lines([row]))
    assert "moon 2.6.8 NOT provisioned (skill-manager repo provision acme)" in text
