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
