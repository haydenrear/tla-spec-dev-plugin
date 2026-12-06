"""#301: `close ticket --dry-run` is the real close, run in a scratch copy.

The property the close-out agent's plan depends on: on the same tree, the dry
run and the real close exit the same way, and the dry run names exactly the
files the real close then writes, while leaving the tree untouched.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from conftest import write_ticket_ledger_input

ROOT = Path(__file__).resolve().parents[1]
SKILL_ROOT = ROOT / "skills" / "spec-double-2"
sys.path.insert(0, str(SKILL_ROOT))

from scripts.close_dry_run import child_arguments  # noqa: E402

TICKET = "T-1"
GUARD_LINE = "  /\\ a \\notin owners\n"


def _cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in {"SKILL_GATES", "TLA_SPEC_DEV_GATES"}}
    return subprocess.run(
        [sys.executable, str(SKILL_ROOT / "scripts" / "tla_spec_dev.py"), "--spec-root", "specs", *args],
        cwd=cwd, capture_output=True, text=True, check=False, env=env,
    )


def _ok(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    result = _cli(cwd, *args)
    assert result.returncode == 0, result.stdout + result.stderr
    return result


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   cwd=cwd, check=True, capture_output=True)


def _tree(root: Path) -> dict[str, str]:
    out = {}
    for path in root.rglob("*"):
        if ".git" in path.relative_to(root).parts or "__pycache__" in path.parts or not path.is_file():
            continue
        out[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def _project(tmp_path: Path, *, done: bool = True) -> Path:
    _ok(tmp_path, "scaffold", "project", "--name", "Rehearse", "--full")
    _ok(tmp_path, "scaffold", "workflow", TICKET, "close dry run")
    (tmp_path / ".gitignore").write_text("build/\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "scaffold")
    _ok(tmp_path, "open", "ticket", TICKET)
    ticket_dir = tmp_path / "specs" / "tickets" / TICKET
    write_ticket_ledger_input(ticket_dir)
    desired = ticket_dir / "desired" / "Internal.tla"
    desired.write_text(desired.read_text(encoding="utf-8").replace(GUARD_LINE, "  /\\ a \\notin owners \\* new\n", 1),
                       encoding="utf-8")
    if done:
        plan = tmp_path / "specs" / "desired_program_model" / "ticket_plan.yaml"
        plan.write_text(plan.read_text(encoding="utf-8").replace("status: next", "status: done", 1), encoding="utf-8")
    return ticket_dir


def test_dry_run_names_exactly_what_the_close_writes_and_changes_nothing(tmp_path: Path) -> None:
    _project(tmp_path)
    before = _tree(tmp_path)

    rehearsal = _cli(tmp_path, "close", "ticket", TICKET, "--summary", "s", "--dry-run",
                     "--dry-run-report", str(tmp_path.parent / "report.json"))

    assert rehearsal.returncode == 0, rehearsal.stdout + rehearsal.stderr
    assert _tree(tmp_path) == before, "the dry run changed the tree"
    assert "DRY RUN: the close would succeed" in rehearsal.stdout
    report = json.loads((tmp_path.parent / "report.json").read_text(encoding="utf-8"))
    assert report["exit"] == 0
    assert str(tmp_path.resolve()) in rehearsal.stdout   # paths are the reader's, not the scratch copy's

    _ok(tmp_path, "close", "ticket", TICKET, "--summary", "s")
    after = _tree(tmp_path)
    created = sorted(set(after) - set(before))
    deleted = sorted(set(before) - set(after))
    modified = sorted(p for p in set(before) & set(after) if before[p] != after[p])
    # Timestamps inside the receipt differ; the set of paths may not.
    assert report["writes"]["create"] == created
    assert report["writes"]["delete"] == deleted
    assert set(report["writes"]["modify"]) == set(modified)


def test_dry_run_refuses_exactly_when_the_close_refuses(tmp_path: Path) -> None:
    _project(tmp_path, done=False)   # plan status is not closed/done
    before = _tree(tmp_path)

    rehearsal = _cli(tmp_path, "close", "ticket", TICKET, "--dry-run")
    assert _tree(tmp_path) == before
    real = _cli(tmp_path, "close", "ticket", TICKET)

    assert rehearsal.returncode != 0
    assert rehearsal.returncode == real.returncode
    assert "would REFUSE" in rehearsal.stdout


def test_an_ignored_result_file_reaches_the_scratch_copy(tmp_path: Path) -> None:
    _project(tmp_path)
    report = tmp_path / "build" / "validation-reports" / "summary.json"   # ignored by .gitignore
    report.parent.mkdir(parents=True)
    report.write_text('{"status": "passed"}\n', encoding="utf-8")

    rehearsal = _cli(tmp_path, "close", "ticket", TICKET, "--result", "build/validation-reports/summary.json",
                     "--dry-run", "--dry-run-report", str(tmp_path.parent / "r.json"))

    assert rehearsal.returncode == 0, rehearsal.stdout + rehearsal.stderr
    writes = json.loads((tmp_path.parent / "r.json").read_text(encoding="utf-8"))["writes"]["create"]
    assert any(path.endswith("summary.json") and path.startswith("specs/.history/") for path in writes), writes


def test_child_arguments_drop_the_flag_and_move_paths(tmp_path: Path) -> None:
    top, clone = tmp_path / "repo", tmp_path / "clone"
    (top / "build").mkdir(parents=True)
    (top / "build" / "r.txt").write_text("x", encoding="utf-8")
    clone.mkdir()
    argv = ["--repo-root", str(top), "--spec-root", str(top / "specs"), "close", "ticket", "T-1", "--dry-run",
            "--dry-run-report=out.json", "--result", "build/r.txt", f"--closure={top / 'c.yaml'}", "--result", "/elsewhere"]

    out = child_arguments(argv, top, top, clone, clone)

    assert out == ["--spec-root", str(clone / "specs"), "close", "ticket", "T-1", "--result", "build/r.txt",
                   "--closure", str(clone / "c.yaml"), "--result", "/elsewhere"]
    assert (clone / "build" / "r.txt").read_text(encoding="utf-8") == "x"
