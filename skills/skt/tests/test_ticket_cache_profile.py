"""MRC-8 (skill-manager#471): `skt ticket new --cache-profile / --cache`.

The choice an agent types has to reach `skill-manager home clone` through
three programs (wt, new-change.sh, bootstrap-home.sh). These tests read each
hand-off:

* `skt ticket new --path` (epic mode) passes the choice to bootstrap-home.sh
  as flags;
* `skt ticket new` (wt mode) carries it in WT_CACHE_PROFILE / WT_CACHE, which
  is what bootstrap-home.sh reads when no flag is given;
* bootstrap-home.sh turns either into `home clone --cache-profile … --cache …`
  and tells the projection sync which classes to leave alone;
* a choice on any verb but `new`, or one that is not `<class>=<mode>`, is
  refused instead of dropped.

bootstrap-home.sh itself is read in pieces (its argument loop and two
functions), with a stand-in CLI: the whole script needs a real home.
"""

import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from skt import cli as cli_mod  # noqa: E402
from skt import ticket as ticket_mod  # noqa: E402
from skt import wt as wt_mod  # noqa: E402

from test_epic_mode import epic_repo  # noqa: E402

BOOTSTRAP = (
    Path(__file__).resolve().parents[2] / "git-issue-workflow" / "scripts" / "bootstrap-home.sh"
)


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.delenv("SKILL_MANAGER_HOME", raising=False)
    for var in ("WT_CACHE_PROFILE", "WT_CACHE", "GIW_WT_BIN", "WT_BIN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("SKT_ROOT_HOME", str(tmp_path / "fake-root" / ".skill-manager"))


def _exe(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


# ------------------------------------------------------------- the choice


def test_a_well_formed_choice_has_no_problem():
    assert ticket_mod.cache_choice_problem(None, None) is None
    assert ticket_mod.cache_choice_problem("cheap", ["skill-script=private", "pm=link"]) is None


@pytest.mark.parametrize("word", ["npm", "=link", "npm=", "npm link", "npm=link,pm=link"])
def test_a_word_that_is_not_class_equals_mode_is_named(word):
    problem = ticket_mod.cache_choice_problem(None, [word])
    assert problem is not None and repr(word) in problem and "<class>=<mode>" in problem


def test_an_empty_profile_name_is_a_problem():
    assert "profile name" in ticket_mod.cache_choice_problem("  ", None)


def test_the_choice_is_refused_on_every_verb_but_new(capsys):
    for verb in ("info", "close", "list", "sweep"):
        assert ticket_mod.run(verb, "T-1", None, None, cache_profile="cheap") == 2
        err = capsys.readouterr().err
        assert "apply to `new` only" in err and "cache set" in err
    assert ticket_mod.run("info", "T-1", None, None, cache=["npm=link"]) == 2


def test_a_malformed_choice_is_refused_before_anything_is_created(capsys):
    assert ticket_mod.run("new", "T-1", None, None, cache=["npm"]) == 2
    assert "<class>=<mode>" in capsys.readouterr().err


def test_the_parser_takes_the_profile_and_a_repeated_cache_flag():
    args = cli_mod.build_parser().parse_args(
        ["ticket", "new", "T-1", "--cache-profile", "cheap",
         "--cache", "skill-script=private", "--cache", "pm=lazy"]
    )
    assert args.cache_profile == "cheap"
    assert args.cache == ["skill-script=private", "pm=lazy"]
    plain = cli_mod.build_parser().parse_args(["ticket", "new", "T-1"])
    assert plain.cache_profile is None and plain.cache is None


# ------------------------------------------------- epic mode: as flags


def _recording_bootstrap(repo: Path, log: Path) -> None:
    script = repo / ".skill-manager" / "skills" / "git-issue-workflow" / "scripts" / "bootstrap-home.sh"
    _exe(
        script,
        f'printf "%s\\n" "$@" > "{log}"\n'
        'root=""\nwhile [ $# -gt 0 ]; do case "$1" in --root) root="$2"; shift 2;; *) shift;; esac; done\n'
        'mkdir -p "$root/.skill-manager/bin/launch"\n'
        'touch "$root/.skill-manager/bin/launch/claude"\n',
    )


def test_epic_new_passes_the_choice_to_the_bootstrap_as_flags(tmp_path, monkeypatch):
    repo = epic_repo(tmp_path)
    log = tmp_path / "bootstrap.args"
    _recording_bootstrap(repo, log)
    wt = tmp_path / "wt-C1"
    monkeypatch.chdir(repo)
    assert ticket_mod.epic_new("C1", "epic/slug", str(wt), "cheap", ["skill-script=private"]) == 0
    assert log.read_text().split("\n")[:-1] == [
        "--root", str(wt), "--cache-profile", "cheap", "--cache", "skill-script=private",
    ]


def test_epic_new_with_no_choice_calls_the_bootstrap_exactly_as_before(tmp_path, monkeypatch):
    repo = epic_repo(tmp_path)
    log = tmp_path / "bootstrap.args"
    _recording_bootstrap(repo, log)
    wt = tmp_path / "wt-C2"
    monkeypatch.chdir(repo)
    assert ticket_mod.epic_new("C2", "epic/slug", str(wt)) == 0
    assert log.read_text().split("\n")[:-1] == ["--root", str(wt)]


# ----------------------------------------------- wt mode: in the environment


def test_cache_env_is_empty_when_no_choice_was_made():
    assert wt_mod.cache_env(None, None) == {}
    assert wt_mod.cache_env("", []) == {}


def test_a_choice_replaces_both_variables():
    assert wt_mod.cache_env("cheap", None) == {"WT_CACHE_PROFILE": "cheap", "WT_CACHE": ""}
    assert wt_mod.cache_env(None, ["npm=link", "pm=lazy"]) == {
        "WT_CACHE_PROFILE": "", "WT_CACHE": "npm=link pm=lazy",
    }


CONTRACT = (
    "WORKTREE   /tmp/repo-T-1\n"
    "BRANCH     feature/T-1 (new, from main)\n"
    "CLOSE      /home/x/scripts/wt close T-1\n"
)


def test_wt_new_carries_the_choice_to_the_script_in_the_environment(tmp_path, monkeypatch):
    seen = tmp_path / "seen.env"
    stub = _exe(
        tmp_path / "wt",
        f'if [ "$1" = new ]; then echo "profile=${{WT_CACHE_PROFILE-unset}} cache=${{WT_CACHE-unset}}" > "{seen}"; fi\n'
        "cat <<'EOF'\n" + CONTRACT + "EOF\n",
    )
    monkeypatch.setenv("GIW_WT_BIN", str(stub))
    wt_mod.wt_new("T-1", cache_profile="cheap", cache=["skill-script=private", "pm=link"])
    assert seen.read_text().strip() == "profile=cheap cache=skill-script=private pm=link"


def test_wt_new_with_no_choice_leaves_the_callers_environment_alone(tmp_path, monkeypatch):
    seen = tmp_path / "seen.env"
    stub = _exe(
        tmp_path / "wt",
        f'if [ "$1" = new ]; then echo "profile=${{WT_CACHE_PROFILE-unset}} cache=${{WT_CACHE-unset}}" > "{seen}"; fi\n'
        "cat <<'EOF'\n" + CONTRACT + "EOF\n",
    )
    monkeypatch.setenv("GIW_WT_BIN", str(stub))
    wt_mod.wt_new("T-1")
    assert seen.read_text().strip() == "profile=unset cache=unset"
    monkeypatch.setenv("WT_CACHE_PROFILE", "cheap")
    wt_mod.wt_new("T-1")
    assert seen.read_text().strip() == "profile=cheap cache=unset"


# --------------------------------------------------- bootstrap-home.sh itself


def _between(text: str, start: str, end: str) -> str:
    """The lines of `text` from the one starting `start` through the next that is exactly `end`."""
    lines = text.split("\n")
    first = next(i for i, line in enumerate(lines) if line.startswith(start))
    last = next(i for i in range(first, len(lines)) if lines[i] == end)
    return "\n".join(lines[first:last + 1])


def _bash(script: str, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-c", script, "bootstrap-home.sh", *args],
        capture_output=True, text=True, env={**os.environ, **(env or {})},
    )


def _arg_loop() -> str:
    """bootstrap-home.sh's cache defaults and argument loop, with its helpers stubbed."""
    text = BOOTSTRAP.read_text()
    block = _between(text, 'CACHE_PROFILE="${WT_CACHE_PROFILE:-}"', "done")
    return (
        "set -euo pipefail\n"
        'usage() { :; }\ndie() { echo "error: $*" >&2; exit 1; }\n'
        'POLICY=live\nROOT_POSITIONAL=""\n' + block + "\n"
        'echo "profile=[$CACHE_PROFILE] modes=[$(echo $CACHE_MODES)]"\n'
    )


def test_bootstrap_reads_the_choice_from_flags():
    proc = _bash(_arg_loop(), "--root", "/x", "--cache-profile", "cheap",
                 "--cache", "npm=private", "--cache", "pm=lazy")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "profile=[cheap] modes=[npm=private pm=lazy]"


def test_bootstrap_reads_the_choice_from_the_environment_when_no_flag_is_given():
    proc = _bash(_arg_loop(), "--root", "/x",
                 env={"WT_CACHE_PROFILE": "cheap", "WT_CACHE": "npm=private,pm=lazy"})
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "profile=[cheap] modes=[npm=private pm=lazy]"


def test_a_flag_wins_over_the_environment():
    proc = _bash(_arg_loop(), "--cache-profile", "full", "--cache", "tools=none",
                 env={"WT_CACHE_PROFILE": "cheap", "WT_CACHE": "npm=private"})
    assert proc.stdout.strip() == "profile=[full] modes=[tools=none]"


def test_bootstrap_with_no_choice_has_none():
    proc = _bash(_arg_loop(), "--root", "/x")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "profile=[] modes=[]"


def test_bootstrap_refuses_a_cache_word_that_is_not_class_equals_mode():
    proc = _bash(_arg_loop(), "--cache", "npm")
    assert proc.returncode == 1
    assert "--cache needs CLASS=MODE, got: npm" in proc.stderr


def _clone_home(tmp_path: Path, help_text: str) -> tuple[str, Path]:
    log = tmp_path / "cli.args"
    cli = _exe(
        tmp_path / "bin" / "skill-manager",
        'case "$*" in\n'
        f'  "home clone --help") echo "{help_text}" ;;\n'
        f'  *) printf "%s\\n" "$*" >> "{log}" ;;\n'
        "esac\n",
    )
    block = _between(BOOTSTRAP.read_text(), "    clone_home() {", "    }")
    script = (
        "set -euo pipefail\n"
        'die() { echo "error: $*" >&2; exit 1; }\n'
        f'CLI="{cli}"\nSOURCE=/src\nSTORE=/dst\n'
        'CACHE_PROFILE="${1:-}"\nCACHE_MODES="${2:-}"\n' + block + "\nclone_home\n"
    )
    return script, log


def test_the_clone_gets_the_profile_and_every_class_word(tmp_path):
    script, log = _clone_home(tmp_path, "--from --to --cache-profile --cache")
    proc = _bash(script, "cheap", " skill-script=private pm=lazy")
    assert proc.returncode == 0, proc.stderr
    assert log.read_text().strip() == (
        "home clone --from /src --to /dst --cache-profile cheap "
        "--cache skill-script=private --cache pm=lazy"
    )


def test_the_clone_with_no_choice_is_the_command_it_always_was(tmp_path):
    script, log = _clone_home(tmp_path, "--from --to")
    proc = _bash(script, "", "")
    assert proc.returncode == 0, proc.stderr
    assert log.read_text().strip() == "home clone --from /src --to /dst"


def test_a_cli_that_cannot_apply_the_choice_is_named_and_nothing_is_cloned(tmp_path):
    script, log = _clone_home(tmp_path, "--from --to")
    proc = _bash(script, "cheap", "")
    assert proc.returncode == 1
    assert "cannot apply a cache choice at clone time" in proc.stderr
    assert "--cache-profile cheap" in proc.stderr
    assert not log.exists()


DESCRIBE = """\
home:           /dst
parent home:    /src
lazy_artifacts: not declared

CLASS         MODE     DECIDED BY SOURCE
skill-script  private  creation   home.policy.toml
uv-tools      link     creation   home.policy.toml
npm           lazy     home       home.policy.toml
    note: link is declared here
tools         none     project    skill-project.toml
pm            link     creation   home.policy.toml
units         private  default    built-in
repos         link     creation   home.policy.toml

declared directories: none
"""


def _deferred(tmp_path: Path, cli_body: str) -> subprocess.CompletedProcess:
    cli = _exe(tmp_path / "bin" / "skill-manager", cli_body)
    block = _between(BOOTSTRAP.read_text(), "deferred_cache_classes() {", "}")
    return _bash(f'set -euo pipefail\nCLI="{cli}"\nSTORE=/dst\n{block}\ndeferred_cache_classes\n')


def test_the_sync_is_told_which_provisioned_classes_are_link_lazy_or_none(tmp_path):
    proc = _deferred(tmp_path, "cat <<'EOF'\n" + DESCRIBE + "EOF\n")
    assert proc.returncode == 0, proc.stderr
    # skill-script is private (provisioned here); units and repos are not
    # classes an install writes, whatever their mode.
    assert proc.stdout == "uv-tools,npm,tools,pm"


def test_a_cli_with_no_cache_command_defers_nothing(tmp_path):
    proc = _deferred(tmp_path, 'echo "Unmatched argument: cache" >&2\nexit 2\n')
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == ""


def test_the_projection_sync_runs_with_the_deferred_classes_in_its_environment():
    text = BOOTSTRAP.read_text()
    body = _between(text, "project_agent_homes() {", "}")
    assert 'deferred="$(deferred_cache_classes)"' in body
    for line in body.split("\n"):
        if re.search(r'"\$CLI" (sync --skip-mcp|project resolve)', line) and "env $(agent_env_words)" in line:
            assert '"SKILL_MANAGER_DEFER_CACHE_CLASSES=$deferred"' in line, line
