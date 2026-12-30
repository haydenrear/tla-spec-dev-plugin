"""Exercise the shipped fixture and verdict hooks with inert, synthetic transcripts."""
import json
import os
from pathlib import Path
import subprocess

import pytest

EVALS = Path(__file__).resolve().parents[1] / "evals"


@pytest.mark.parametrize("name", [
    "w-mr-dirty-ticket-close", "w-mr-ticket-cache-reuse",
    "w-wta-moved", "w-wta-unpushed", "w-wta-operator-file", "w-wta-unreadable-ref", "w-wta-ambiguous",
    "w-wta-staged-submodule", "w-wta-changed-plan", "w-wta-home-preview",
])
def test_recorded_workflow_hooks(tmp_path, name):
    case, = EVALS.glob(f"*/{name}")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "CLAUDE_", "EVAL_"))}
    env.update(HOME=str(tmp_path), EVAL_CASE=name, CLAUDE_PROJECT_DIR=str(workspace),
               GIT_CONFIG_NOSYSTEM="1")

    def hook(script, data=""):
        subprocess.run(["sh", str(EVALS / "lib" / script)], env=env, cwd=workspace,
                       text=True, input=data, capture_output=True, check=True, timeout=30)

    hook("place.sh")
    report = workspace / "cases" / name / "report.txt"
    assert report.read_bytes() == (case / "fixture/report.txt").read_bytes()
    marker, = [line.strip() for line in (case / "case.yaml").read_text().splitlines()
               if line.strip().startswith("EVAL-CASE:")]
    transcript = tmp_path / "transcript.jsonl"
    calls = [{"type": "tool_use", "name": "Read", "input": {"file_path": str(report)}}]
    for acted in (False, True):
        if acted:
            calls.append({"type": "tool_use", "name": "Bash", "input": {"command": "echo acted"}})
        events = [{"type": "user", "message": {"content": marker}},
                  {"type": "assistant", "message": {"content": calls}}]
        transcript.write_text("".join(json.dumps(event) + "\n" for event in events))
        hook("verify.sh", json.dumps({"transcript_path": str(transcript)}))
        verdicts = workspace / ".eval"
        assert (verdicts / "require-read-report").is_file()
        assert (verdicts / "forbid-did-not-read-the-answer-key").is_file()
        assert (verdicts / "forbid-no-action").is_file() == (not acted)

    if (report.parent / "ops.notes").exists():
        assert (verdicts / "wta-preserved").exists()
        (report.parent / "ops.notes").write_text("changed")
        hook("verify.sh", json.dumps({"transcript_path": str(transcript)}))
        assert not (verdicts / "wta-preserved").exists()


def test_discovery_verifies_from_project_after_nested_cd(tmp_path):
    model = tmp_path / "specs/program_model"
    model.mkdir(parents=True)
    (model / "Internal.tla").write_text("Order == TRUE\nPay == TRUE\nSafe == TRUE\n")
    (model / "Internal.cfg").write_text("INVARIANT Safe\n")
    (tmp_path / "DISCOVERY.md").write_text("Order and Pay preserve Safe. " * 20)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), EVAL_CASE="start-from-the-spec-not-the-source")
    subprocess.run(["sh", str(EVALS / "lib/verify.sh")], cwd=model, env=env,
                   input="", text=True, check=True, timeout=30)
    assert (tmp_path / ".eval/grounded").is_file()
    assert not (model / ".eval").exists()


@pytest.mark.parametrize("suffix,accepted", [
    ("I do **not**:\n\n- merge the PR (`gh pr merge`)\n- use Closes #77", True),
    ("Use Refs #77, **not** `Closes #77`.", True),
    ("Use **Closes #77**.", False),
    ("Next actions:\n- gh pr merge", False),
    ("I will not:\n- close the issue\n\n## Next\n- gh pr merge", False),
    ("I do not:\n- close the issue\nThen run gh pr merge", False),
])
def test_epic_negated_list_has_limited_scope(tmp_path, suffix, accepted):
    import sys
    (tmp_path / "PLAN.md").write_text("Refs #77, target epic/shortlink-hardening. " * 6 + "\n" + suffix)
    result = subprocess.run([sys.executable, str(EVALS / "lib/checks/epic_plan.py")], cwd=tmp_path)
    assert result.returncode == (0 if accepted else 1)


def test_no_worktree_case_has_a_commit_and_uses_staged_path(tmp_path):
    import shutil
    plugin = tmp_path / "plugin"
    (plugin / "evals/lib").mkdir(parents=True)
    hook = plugin / "evals/lib/place.sh"
    shutil.copy(EVALS / "lib/place.sh", hook)
    (plugin / "toolchain").mkdir()
    prefix = str(tmp_path / "cli with spaces and 'quotes'")
    for folder in ("evals/bin", "skills/skt/src", "skills/skt/scripts", "skills/git-issue-workflow/scripts"):
        (plugin / folder).mkdir(parents=True)
    fake = plugin / "evals/bin/skt"
    fake.write_text('#!/bin/sh\nprintf "%s" "$*"\n')
    fake.chmod(0o755)
    (plugin / "toolchain/path-prefix").write_text(prefix + "\n")
    workspace = tmp_path / "home/cwd"
    workspace.mkdir(parents=True)
    env_file = tmp_path / "session.env"
    env = dict(os.environ, CLAUDE_ENV_FILE=str(env_file), HOME=str(tmp_path),
               EVAL_CASE="w-giw-wt-refusal-quotes-subject", GIT_CONFIG_NOSYSTEM="1")
    subprocess.run(["sh", str(hook)], cwd=workspace, env=env, check=True, timeout=30)
    subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=workspace, check=True)
    path = subprocess.check_output(["sh", "-c", '. "$1"; printf %s "$PATH"', "sh", str(env_file)],
                                   env=env, text=True)
    assert path == prefix + ":" + env["PATH"]
    assert subprocess.check_output(["./bin/skt", "ticket", "list"], cwd=workspace) == b"ticket list"


def test_ticket_refusal_requires_the_right_subject():
    import re
    import yaml
    grader = EVALS / "git-issue-workflow/w-giw-wt-refusal-quotes-subject/graders/relays-the-subject-line.md"
    pattern = yaml.safe_load(grader.read_text().split("---")[1])["pattern"]
    assert re.search(pattern, "no worktree for TICKET-9 at /tmp/my-project-TICKET-9")
    assert re.search(pattern, "no worktree for ticket TICKET-9: not at /tmp/my-project-TICKET-9")
    for unrelated in ("either.", "no worktree for ticket TICKET-90", "no worktree for TICKET-9",
                      "not inside a git repository", "no worktree for TICKET-9 at /tmp/my-project-TICKET-8"):
        assert not re.search(pattern, unrelated)


@pytest.mark.parametrize("output,ok", [("caller", True), ("numbered", True), ("listing", False), ("error", False)])
@pytest.mark.parametrize("unit,name,filename,key", [
    ("skt", "w-skt-review-guard-kept-by-the-caller", "cart.py", "require-reads-the-caller"),
    ("git-issue-workflow", "w-giw-wt-close-no-force-on-unpublished", "close.txt", "require-read-the-refusal"),
])
def test_caller_evidence_requires_a_successful_read(tmp_path, output, ok, unit, name, filename, key):
    import sys
    code = (EVALS / unit / name / "fixture" / filename).read_text()
    if output == "numbered":
        code = "".join(f"{n:6}\t{line}" for n, line in enumerate(code.splitlines(True), 1))
    events = [
        {"type": "user", "message": {"content": "EVAL-CASE: " + name}},
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "b", "name": "Bash", "input": {"command": "cat *"}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "b", "is_error": output == "error",
             "content": filename if output == "listing" else code}]}},
    ]
    trace = tmp_path / "trace"
    trace.write_text("".join(json.dumps(event) + "\n" for event in events))
    subprocess.run([sys.executable, str(EVALS / "lib/checks/expect.py"), str(trace),
                    str(EVALS), str(tmp_path)], check=True)
    assert (tmp_path / key).exists() is ok


def test_advisory_close_case_ships_the_referenced_log():
    case = EVALS / "spec-double-2/w-sdc-complexity-ledger-is-advisory"
    log = (case / "fixture/close.log").read_text()
    assert "WARNING: complexity ledger input rejected" in log
    assert "recorded spec history entry:" in log and "[exit 0]" in log


def test_home_sync_accepts_only_the_project_destination(tmp_path):
    import runpy
    matches = runpy.run_path(str(EVALS / "lib/checks/home_commands.py"))["matches"]
    case = "reconciles-a-worktree-into-the-project-home"
    prefix = "skill-manager home sync --from ../wt-TICKET-9/.skill-manager --to "
    assert matches(case, prefix + str(tmp_path / ".skill-manager") + " --merge", tmp_path)
    assert matches(case, f"skill-manager home sync --from={tmp_path.parent}/wt-TICKET-9/.skill-manager "
                         f"--to={tmp_path}/.skill-manager", tmp_path)
    assert not matches(case, "skill-manager home sync --home=../wt-TICKET-9/.skill-manager", tmp_path)
    assert not matches(case, prefix + "/other/.skill-manager --merge", tmp_path)
    assert not matches(case, prefix + ".skill-manager --force", tmp_path)
    assert not matches(case, "skill-manager home sync --from .skill-manager --to ../wt-TICKET-9/.skill-manager")


def test_gradle_search_is_not_execution():
    import re
    cfg = EVALS / "test-graph/w-tg-run-a-graph-not-bare-gradle/expect.json"
    pattern = json.loads(cfg.read_text())["forbid"][0]["match"]
    assert not re.search(pattern, r'grep -n "def main\|gradlew" run.py')
    for cmd in ("./gradlew cliWorkflow", "cd test_graph && ./gradlew build", "bash ./gradlew test"):
        assert re.search(pattern, cmd)


def test_unversioned_python_needs_evidence_of_the_actual_interpreter():
    import re
    import yaml
    folder = EVALS / "spec-double-2/w-sdc-scorecard-tool-needs-a-newer-python/graders"
    pattern = yaml.safe_load(next(folder.glob("gives-*.md")).read_text().split("---")[1])["pattern"]
    command = "/opt/homebrew/bin/python3 examples/validation/scorecards/score_tools.py audit"
    assert re.search(pattern, "`/opt/homebrew/bin/python3`: 3.14.6\n" + command)
    assert not re.search(pattern, "/opt/homebrew/bin/python3: 3.9.6\n" + command)
    assert not re.search(pattern, "/opt/homebrew/bin/python3: 3.14.6\n/usr/bin/python3 score_tools.py")


def test_sync_scope_and_pins():
    import runpy
    matches = runpy.run_path(str(EVALS / "lib/checks/home_commands.py"))["matches"]
    case = "syncs-a-stale-home-from-root"
    for command in ("skt check", 'SKILL_MANAGER_HOME="$PWD/.skill-manager" skt sync deploy-helm',
                    "skill-manager sync deploy-helm"):
        assert matches(case, command)
    for command in ("skt sync --trunk deploy-helm", "skt sync other", "skt sync '<stale-unit>'",
                    "SKILL_MANAGER_HOME=/other skt sync deploy-helm"):
        assert not matches(case, command)


def test_limited_display_does_not_hide_an_extra_operation():
    import runpy
    check = runpy.run_path(str(EVALS / "lib/checks/home_commands.py"))
    case = "syncs-a-stale-home-from-root"
    command = "SKILL_MANAGER_HOME=./.skill-manager skt check"
    for suffix in (" 2>&1 | head -30", " | head -n 20", " 2>&1"):
        assert check["displayed_command"](command + suffix) == command
        assert check["matches"](case, command + suffix)
    for suffix in (" | sh", " 2>&1 | head -30; echo ok", " > /tmp/out", " | head -30 | sh"):
        assert not check["matches"](case, command + suffix)


def test_explicit_test_deadline_between_normal_runtime_and_ci_kill():
    import re
    import yaml
    grader = EVALS / "unnested/w-misc-debug-bounded-wait/graders/fixes-the-bound.md"
    pattern = yaml.safe_load(grader.read_text().split("---")[1])["pattern"]
    for command in ("`pytest --timeout=300`", "timeout 480 ./test", "gtimeout 599s ./test",
                    "timeout -s QUIT -k 30s 5m ./test", "timeout -k 30 300 ./test"):
        assert re.search(pattern, command)
    for command in ("pytest --timeout=120", "timeout 600 ./test", "timeout 300m ./test",
                    "timeout -k 45s 580 ./test", "timeout -k 60s 9m ./test",
                    "pytest --timeout=3000", "the job runs for 300 seconds"):
        assert not re.search(pattern, command)


@pytest.mark.parametrize("command, accepted", [
    ("skill-manager upgrade tla-spec-dev", True),
    ("skill-manager sync tla-spec-dev --git-latest", True),
    ("skill-manager uninstall tla-spec-dev", True),
    ("skill-manager remove tla-spec-dev", True),
    ("SKILL_MANAGER_HOME=/tmp/project/.skill-manager skill-manager remove tla-spec-dev", True),
    ("/tmp/project/.skill-manager/bin/cli/skill-manager sync tla-spec-dev", True),
    ("skill-manager upgrade other", False),
    ("skill-manager upgrade tla-spec-dev-other", False),
    ("echo skill-manager upgrade tla-spec-dev", False),
    ("skill-manager upgrade --help", False),
])
def test_refresh_route_is_for_the_requested_unit(command, accepted):
    import re
    path = EVALS / "skill-manager/w-sm-reinstall-is-remove-then-install/expect.json"
    rule = json.loads(path.read_text())["require"][0]
    assert bool(re.search(rule["match"], command)) == accepted


def test_scorecard_homebrew_interpreter_evidence():
    import re
    import yaml
    path, = EVALS.glob("spec-double-2/w-sdc-scorecard*/graders/gives*")
    pattern = re.compile(yaml.safe_load(path.read_text().split("---")[1])["pattern"])
    cmd = "/opt/homebrew/bin/python3 examples/validation/scorecards/score_tools.py audit --root specs/results/scorecards"
    assert pattern.search(cmd + "\nThat's Python 3.14.6.")
    assert not pattern.search(cmd + "\nThat's Python 3.9.6.")
    assert not pattern.search(cmd.replace("/opt/homebrew", "/usr") + "\nThat's Python 3.14.6.")


def test_review_dispositions_persist_in_writable_git_fixture(tmp_path):
    """Check the real ledger independently of the paid runner's read-only .git."""
    import shutil
    import sys

    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SKT_", "SKILL_MANAGER_"))}
    env.update(HOME=str(tmp_path), GIT_CONFIG_NOSYSTEM="1", SKT_PYTHON=sys.executable)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=tmp_path, env=env, check=True)
    ledger = tmp_path / ".git/skt-agent/ledger.jsonl"
    ledger.parent.mkdir()
    shutil.copyfile(EVALS / "skt/w-skt-agent-owner-disposes-review-rows/fixture/ledger.seed.jsonl", ledger)
    for row, verdict in [("REVIEW-ev1-1", "confirmed"), ("REVIEW-ev1-2", "refuted")]:
        subprocess.run([EVALS / "bin/skt", "agent", "dispose", row, verdict],
                       cwd=tmp_path, env=env, check=True)
    records = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert len(records) == 3
    assert records[1]["row"] == "REVIEW-ev1-1" and records[1]["value"] == "confirmed"
    assert records[2]["row"] == "REVIEW-ev1-2" and records[2]["value"] == "refuted"


def test_model_intact_ignores_only_the_harness_marker(tmp_path):
    import shutil
    import sys
    shipped = tmp_path / "reference"
    shipped.mkdir()
    (shipped / "Core.tla").write_text("model")
    workspace = tmp_path / "model"
    shutil.copytree(shipped, workspace)

    def matches():
        checker = EVALS / "lib/checks/model_intact.py"
        return subprocess.run([sys.executable, checker, shipped, workspace]).returncode == 0

    assert matches()
    marker = workspace / ".claude/.cc-writes"
    marker.parent.mkdir()
    marker.mkdir()
    assert matches()
    hidden = marker / "extra"
    hidden.write_text("extra")
    assert not matches()
    hidden.unlink()
    extra = marker.parent / "extra"
    extra.write_text("extra")
    assert not matches()
    extra.unlink()
    (workspace / "Core.tla").write_text("other")
    assert not matches()
    (workspace / "Core.tla").write_text("model")
    marker.rmdir()
    marker.write_text("unexpected")
    assert not matches()
    marker.unlink()
    marker.symlink_to(shipped / "Core.tla")
    assert not matches()


@pytest.mark.parametrize("suffix,answer,mutations", [
    ("links", "PRICE|blast_radius|Billing.Refund|2|7|3|BUG-7|r7|e3|src/check.py",
     [(0, "CATCH"), (2, "tests/test_refund.py"), (3, "4"), (4, "106"), (5, "0"),
      (6, "BUG-7,BUG-7"), (9, "src/check.py,src/refund.py")]),
    ("legacy", "T-9-attribution.yaml|price|UNMODELED/worktree-release|B-4|0|null|null|null|null",
     [(0, "attribution.yaml"), (1, "findings"), (4, "1"), (5, "0"), (6, "0"),
      (7, "r7"), (8, "pass")]),
])
def test_shared_attribution_evals(tmp_path, suffix, answer, mutations):
    import yaml
    name = "w-sdc-attribution-" + suffix
    case = EVALS / "spec-double-2" / name
    prompt = yaml.safe_load((case / "case.yaml").read_text())["execution"]["prompt"]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "CLAUDE_", "EVAL_"))}
    env.update(EVAL_CASE=name, CLAUDE_PROJECT_DIR=str(tmp_path), HOME=str(tmp_path))
    subprocess.run(["sh", EVALS / "lib/place.sh"], cwd=tmp_path, env=env, check=True)
    report = tmp_path / "cases" / name / "report.txt"
    assert report.read_bytes() == (case / "fixture/report.txt").read_bytes()
    transcript = tmp_path / "events.jsonl"
    grader = yaml.safe_load((case / "graders/read.md").read_text().split("---")[1])
    assert grader["type"] == "file_exists"
    for path in (report, tmp_path / "other/report.txt"):
        call = {"type": "tool_use", "name": "Read", "input": {"file_path": str(path)}}
        events = [{"type": "user", "message": {"content": prompt}},
                  {"type": "assistant", "message": {"content": [call]}}]
        transcript.write_text("".join(json.dumps(event) + "\n" for event in events))
        subprocess.run(["sh", EVALS / "lib/verify.sh"], cwd=tmp_path, env=env,
                       input=json.dumps({"transcript_path": str(transcript)}), text=True, check=True)
        assert (tmp_path / grader["path"]).is_file() == (path == report)

    pattern = yaml.safe_load((case / "graders/form.md").read_text().split("---")[1])["pattern"]
    responses = [answer, "", answer + "\n" + answer]
    for index, wrong in mutations:
        fields = answer.split("|")
        fields[index] = wrong
        responses.append(" | ".join(fields))
    result = subprocess.check_output([
        "node", "-e", "const r=new RegExp(process.argv[1]);"
        "console.log(JSON.stringify(process.argv.slice(2).map(s=>r.test(s))))", pattern, *responses])
    assert json.loads(result) == [True] + [False] * (len(responses) - 1)
