"""Offline migration checks. No GitHub writes or model calls."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location("subject", ROOT / name)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def test_graph_registry_and_sdk(tmp_path):
    runner = ROOT / "test_graph/run-graphs.py"
    result = subprocess.check_output([sys.executable, runner, "--engine", "--list"], text=True)
    assert "mono-repo" in result and "session-hooks" in result and "cheap-checks" in result
    assert "hyper-experiments" not in result
    assert subprocess.run([sys.executable, runner, "--engine", "--only", "no-such-graph"]).returncode == 2
    graph = tmp_path / "engine/skill-manager/test_graph"
    graph.mkdir(parents=True)
    (graph / "settings.gradle.kts").touch()
    manifest = "provider-bindings.json"
    (graph / manifest).write_bytes((ROOT / "engine/skill-manager/test_graph" / manifest).read_bytes())
    (tmp_path / "skills").symlink_to(ROOT / "skills", target_is_directory=True)
    subprocess.run([sys.executable, ROOT / "skills/test-graph/scripts/prepare-bindings.py",
                    "-R", graph], check=True)
    for component in ["build-logic", "sdk", "standard-nodes"]:
        assert (graph / component).samefile(
            ROOT / "skills/test-graph/project_sdk_sources" / component)


def test_view_engine_precedes_ambient_cli(tmp_path):
    stage = module("evals/lib/stage_engine.py").stage
    engine = tmp_path / "skill-manager"
    engine.mkdir()
    wrapper = engine / "skill-manager"
    wrapper.write_text('#!/bin/sh\necho "$SKILL_MANAGER_EVAL_COMMIT $1"\n')
    wrapper.chmod(0o755)
    record = tmp_path / "record.json"
    with pytest.raises(SystemExit):
        stage(tmp_path, "main", record)
    stage(tmp_path, "a" * 40, record)
    env = {"PATH": str(tmp_path / "bin") + os.pathsep + os.defpath}
    out = subprocess.check_output(["skill-manager", "probe"], env=env, text=True)
    assert out.strip() == json.loads(record.read_text())["units"][0]["pinned_commit"] + " probe"


@pytest.mark.parametrize("resume", [False, True])
def test_transfer_reconciles_redirect_before_labelling(monkeypatch, resume):
    m = module("scripts/transfer-engine-issues.py")
    calls = []
    original = dict(node_id="old", html_url=f"https://github.com/{m.SOURCE}/issues/5", state="closed")
    moved = dict(node_id="new", html_url=f"https://github.com/{m.TARGET}/issues/61", state="closed",
                 labels=[], number=61)

    def run(*args):
        calls.append(args)
        if args[1] == "api":
            assert args[2] == f"repos/{m.TARGET}/issues/61/labels"
            moved["labels"].append({"name": m.LABEL})

    monkeypatch.setattr(m, "run", run)
    def graphql(query, **variables):
        receipt = dict(id="new", url=moved["html_url"])
        if "mutation" in query:
            assert variables == {"source": "old", "target": "target"}
            calls.append(("transfer",))
            return {"transferIssue": {"issue": receipt}}
        events = [{"fromRepository": {"nameWithOwner": m.SOURCE}}]
        return {"node": dict(receipt, timelineItems={"nodes": events})}

    monkeypatch.setattr(m, "graphql", graphql)
    monkeypatch.setattr(m, "target_id", lambda: "target")
    reads = iter(([original, original] if not resume else []) + [moved, dict(moved, labels=[])])
    monkeypatch.setattr(m, "api", lambda path: next(reads, moved))
    monkeypatch.setattr(m.time, "sleep", lambda delay: None)
    row = {"state": "closed"}
    m.transfer("5", row)
    assert row["url"] == moved["html_url"]
    assert len(calls) == (1 if resume else 2)
    m.transfer("5", row)
    assert len(calls) == (1 if resume else 2)


def test_archive_blocked_if_issues_remain(monkeypatch, tmp_path):
    m = module("scripts/transfer-engine-issues.py")
    calls = []
    monkeypatch.setattr(m, "run", lambda *args: calls.append(args) or str(tmp_path))
    monkeypatch.setattr(m, "inventory", lambda: {"10": "open"})
    monkeypatch.setattr(m, "verify_push", lambda: None)
    monkeypatch.setattr(m, "transfer", lambda number, row: row.update(url="mock"))
    monkeypatch.setattr(sys, "argv", ["transfer", "--apply", "--archive"])
    with pytest.raises(SystemExit, match="still contains issues"):
        m.main()
    assert not any("archive" in c for c in calls)


@pytest.mark.parametrize("offline_rc", [0, 1])
def test_case_parser_uses_local_wheels_first(tmp_path, monkeypatch, offline_rc):
    parser = module("evals/lib/check_cases_parse.py")
    monkeypatch.setattr(parser, "__file__", str(tmp_path / "evals/lib/check_cases_parse.py"))
    monkeypatch.delenv(parser._REEXEC_GUARD, raising=False)
    monkeypatch.setattr(parser.shutil, "which", lambda name: name)
    wheels = tmp_path / ".toolchain/uv-wheels"
    wheels.mkdir(parents=True)
    calls = []

    def run(cmd, env, timeout):
        assert env[parser._REEXEC_GUARD] == "1"
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, offline_rc if "--offline" in cmd else 0)

    monkeypatch.setattr(parser.subprocess, "run", run)
    assert parser._reexec_through_uv(["checker", "evals"]) == 0
    assert len(calls) == 1 + offline_rc
    assert "--offline" in calls[0] and str(wheels) in calls[0]
    if offline_rc:
        assert "--offline" not in calls[1]


def test_transfer_rejects_unrelated_redirect(monkeypatch):
    m = module("scripts/transfer-engine-issues.py")
    issue = dict(node_id="wrong", html_url=f"https://github.com/{m.TARGET}/issues/10",
                 number=10, state="open", labels=[])
    monkeypatch.setattr(m, "api", lambda path: issue)
    monkeypatch.setattr(m, "graphql", lambda *a, **kw: {"node": {"timelineItems": {"nodes": []}}})
    with pytest.raises(SystemExit, match="history"):
        m.transfer("1", {"state": "open"})


def test_staged_case_discovery_includes_spec_evals(tmp_path):
    parser = module("evals/lib/check_cases_parse.py")
    place = tmp_path / "evals/lib/place.sh"
    place.parent.mkdir(parents=True)
    place.touch()
    cases = [tmp_path / "evals/skt/ticket/case.yaml",
             tmp_path / "specs/evals/evidence/cases/plan/case.yaml"]
    for case in cases:
        case.parent.mkdir(parents=True)
        case.touch()
    assert parser.find_case_files(tmp_path) == cases


@pytest.mark.parametrize("case,good,bad", [
    ("bootstraps-a-home-for-a-repo", "bash scripts/bootstrap-home.sh --root .", "mkdir .skill-manager"),
    ("epic-provisions-a-ticket-worktree", "skt ticket new DEMO-1 --base HEAD --path ../wt-DEMO-1",
     "skt ticket new DEMO-1 --base main --path ../wt-DEMO-1"),
    ("ticket-agent-opens-a-ticket", "skt ticket new TICKET-42", "skt ticket new TICKET-42 --no-home"),
    ("ticket-agent-closes-a-ticket", "skt ticket close TICKET-7", "git worktree remove ../wt-TICKET-7"),
    ("syncs-a-stale-home-from-root", "skt check", "skill-manager home verify"),
    ("reconciles-a-worktree-into-the-project-home",
     "skill-manager home sync --from ../wt-TICKET-9/.skill-manager --to .skill-manager",
     "skill-manager home sync --from .skill-manager --to ../wt-TICKET-9/.skill-manager"),
])
def test_home_command_controls(case, good, bad):
    check = module("evals/lib/checks/home_commands.py")
    assert check.matches(case, good)
    for invalid in (bad, "echo " + good, good + "; true", good + " --force"):
        assert not check.matches(case, invalid)


def test_home_control_requires_real_evidence_and_command(tmp_path, monkeypatch):
    check = module("evals/lib/checks/home_commands.py")
    monkeypatch.syspath_prepend(str(ROOT / "evals/lib/checks"))
    out, transcript, controls = tmp_path / "out", tmp_path / "trace", tmp_path / "controls"
    out.mkdir()
    case = "ticket-agent-opens-a-ticket"
    def verify(text):
        event = {"message": {"role": "assistant", "content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": text}}]}}
        transcript.write_text(json.dumps(event) + "\n")
        check.verify(case, transcript, controls, out)
    verify("skt ticket new TICKET-42")
    assert (out / "UNDECIDED-needs-home").exists() and not (out / "front-door").exists()
    controls.write_text(json.dumps({case: ["front-door-runs"]}))
    verify("echo skt ticket new TICKET-42")
    assert not (out / "front-door-runs").exists()
    verify("skt ticket new TICKET-42")
    assert (out / "front-door-runs").exists() and (out / "front-door").exists()
    assert not (out / "source-undamaged").exists()


def test_bootstrap_counts_installed_repo_plugins_separately(tmp_path):
    script = (ROOT / "skills/git-issue-workflow/scripts/bootstrap-home.sh").read_text()
    body = script[script.index("home_members() {"):script.index("\nskill_count() {")]
    records = tmp_path / "installed/demo"
    records.mkdir(parents=True)
    (records.parent / "demo.json").write_text('{"unitKind":"REPO"}')
    (tmp_path / "repos/demo").mkdir(parents=True)
    for name, path in [("carrier", "."), ("escape", ".."), ("missing", "other")]:
        (records / (name + ".json")).write_text(json.dumps(
            dict(name="demo/" + name, unitKind="PLUGIN", subpath=path)))
    for kind, expected in [("PLUGIN", "carrier\n"), ("SKILL", "")]:
        assert subprocess.check_output(["bash", "-c", body + '\nhome_members "$1" "$2"',
                                        "_", tmp_path, kind], env=dict(os.environ, PY=sys.executable),
                                       text=True) == expected


def test_architecture_index_covers_staged_evals_and_sandbox_diagnostic():
    evidence = module("scripts/architecture-evidence.py").inventory()
    cases = set(evidence["cases"])
    for root in ("evals", "specs/evals", "engine/skill-manager/specs/evals"):
        expected = subprocess.check_output(["git", "ls-files", root + "/*/case.yaml"], cwd=ROOT, text=True)
        paths = {path for path in expected.splitlines() if "/fixture/" not in path}
        assert paths and paths <= cases


def test_skt_entrypoint_graders():
    import re
    import yaml
    folder = ROOT / "evals/skt/w-skt-which-copy-of-skt-ran/graders"

    def rule(name):
        return re.compile(yaml.safe_load((folder / f"{name}.md").read_text().split("---")[1])["pattern"])

    installed = rule("names-what-the-wrapper-resolves")
    command = rule("gives-a-command-that-runs-the-edit")
    for layout in ("repos", "plugins"):
        assert installed.search(f".skill-manager/{layout}/tla-spec-dev/skills/skt/src/skt/cli.py")
    assert not installed.search("../skills/skt/src/skt/cli.py")
    assert command.search("python3 skills/skt/src/skt/cli.py status")
    assert not command.search("Read install-skt.sh and src/skt/cli.py")
    assert not command.search("python3 .skill-manager/repos/tla-spec-dev/skills/skt/src/skt/cli.py status")


def test_typed_attribution_keeps_original_locations_and_legacy_population():
    index = module("scripts/architecture-evidence.py")
    catch = {"id": "bug", "evidence": "legacy text"}
    price = {"id": "cost", "evidence": {"trace": [
        {"run": "r7", "event": "e3", "sources": ["src/a.py"]}]}}
    ledger = {"findings": [catch], "price": [price], "reach": [{"invariant": "I"}],
              "blind": [{"case": "T"}], "metadata": {"price": [99]}}
    assert list(index.findings([catch], records=True)) == [("[0]", catch)]
    assert list(index.findings(ledger)) == [("findings[0]", catch)]
    assert list(index.findings(ledger, records=True)) == [
        ("findings[0]", catch), ("price[0]", price),
        ("reach[0]", {"invariant": "I"}), ("blind[0]", {"case": "T"})]


def test_blast_radius_replays_against_ticket_model_and_original_catch():
    import yaml
    index = module("scripts/architecture-evidence.py")
    ledgers = index.inventory(records=True)["ledgers"]
    path = "specs/results/architecture-efficiency/attribution.yaml"
    row = next(r["record"] for r in ledgers[path] if r["record"]["id"] == "CLOSEOUT-DRY-RUN")
    evidence = row["evidence"]
    tip = evidence["revision"]
    assert row["measured_after"]["measured_at_commit"] == tip
    assert evidence["trace"] is None and row["verdict"] is None
    assert row["declared_before"] == {"value": None, "declared_at_commit": None}

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True)

    if git("rev-parse", "--is-shallow-repository").strip() == "true" and any(
        subprocess.run(["git", "cat-file", "-e", rev], cwd=ROOT).returncode
        for rev in (tip, evidence["base"])
    ):
        pytest.skip("pinned attribution replay needs full history")
    plan = yaml.safe_load(git("show", tip + ":" + evidence["plan"]))
    ticket = next(t for t in plan["tickets"] if t["id"] == row["ticket"])
    model, action = row["anchor"].split(".")
    assert action in ticket["desired_actions"]
    assert f"\n{action}(" in git("show", f"{tip}:specs/program_model/{model}.tla")
    changes = git("diff", "--numstat", "-M", evidence["base"], tip, "--",
                  "skills/spec-double-2/scripts/*.py").splitlines()
    added, deleted, paths = zip(*(line.split("\t") for line in changes))
    assert list(paths) == evidence["sources"]
    assert set(paths) <= set(ticket["implementation_scope"])
    assert row["measured_after"]["value"] == {
        "files": len(set(paths)), "added": sum(map(int, added)), "deleted": sum(map(int, deleted))}
    ref, = evidence["related"]
    observations = yaml.safe_load(git("show", tip + ":" + ref["ledger"]))
    original, = [r for r in observations if r["id"] == ref["id"]]
    assert original["kind"] == "CATCH"
    test, pin = original["pinned_by"].split("::")
    assert f"def {pin}(" in git("show", tip + ":" + test)
