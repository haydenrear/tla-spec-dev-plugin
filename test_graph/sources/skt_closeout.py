# /// script
# requires-python = ">=3.10"
# dependencies = ["testgraphsdk"]
# [tool.uv.sources]
# testgraphsdk = { path = "../sdk/python", editable = true }
# ///
"""#301: a close-out plan is rehearsed, applied exactly, and refused when it drifted."""
import json
import subprocess
import sys
from pathlib import Path

from testgraphsdk import NodeResult, NodeSpec, node

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "support"))
from skt_fixture import child_env, git, init_repo

UPSTREAM = "skt.wrapper-installed"
SPEC = (NodeSpec("skt.closeout").kind("assertion").depends_on(UPSTREAM)
        .tags("skt", "agent", "closeout").timeout("180s").side_effects("fs:tmp"))


def fixture(root: Path) -> Path:
    remote = root / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True, capture_output=True)
    repo = init_repo(root / "repo", branch="feature/g")
    (repo / "README.md").write_text("fixture\n")
    git("add", "README.md", cwd=repo)
    git("commit", "-qm", "base", cwd=repo)
    git("remote", "add", "origin", str(remote), cwd=repo)
    git("push", "-q", "origin", "feature/g", cwd=repo)
    return repo


@node(SPEC)
def main(ctx):
    wrappers = json.loads(ctx.get(UPSTREAM, "wrappers") or "{}")
    if not wrappers:
        return NodeResult.fail(ctx.node_id, "wrapper install published no executables")
    result = NodeResult.pass_(ctx.node_id)
    for version, wrapper in wrappers.items():
        root = ctx.report_dir / "fixtures" / f"closeout-{version}"
        repo = fixture(root)
        run = lambda *args: subprocess.run([wrapper, *args], cwd=repo, env=child_env(),
                                           capture_output=True, text=True)
        listing = run("agent", "list")
        result.assertion(f"{version} lists the closeout role", "closeout" in listing.stdout.split())
        dry = run("agent", "run", "closeout", "--ticket", "g", "--dry-run")
        result.assertion(f"{version} closeout dry-run starts nothing", dry.returncode == 0)
        if dry.returncode == 0:
            line = next((l for l in dry.stdout.splitlines() if l.startswith("request ")), "request -")
            request = json.loads(Path(line.split()[1]).read_text())
            result.assertion(f"{version} denies the wait tools", "ScheduleWakeup" in request.get("denyTools", []))

        # The bookkeeping an agent would leave, then a plan that commits and pushes it.
        (repo / "specs" / "results").mkdir(parents=True)
        (repo / "specs" / "results" / "attribution.yaml").write_text("- id: G-1\n")
        new = run("closeout", "new", "--ticket", "g")
        closeout_id = new.stdout.split()[0] if new.returncode == 0 else ""
        draft_path = repo / ".git" / "skt-closeout" / closeout_id / "draft.json"
        draft = json.loads(draft_path.read_text())
        draft.update(commit_message="close-out g")
        draft_path.write_text(json.dumps(draft))
        planned = run("closeout", "plan", closeout_id)
        plan = json.loads((draft_path.parent / "plan.json").read_text())
        result.assertion(f"{version} rehearses a ready plan", planned.returncode == 0 and plan["status"] == "ready")
        result.assertion(f"{version} rehearsal records what the commit holds",
                         plan["rehearsal"]["steps"]["commit"].get("committed") == ["specs/results/attribution.yaml"])
        result.assertion(f"{version} rehearsal left the checkout alone",
                         git("status", "--porcelain", cwd=repo).stdout.strip() == "?? specs/")
        applied = run("closeout", "apply", closeout_id, "--accept", plan["digest"])
        head = git("rev-parse", "HEAD", cwd=repo).stdout.strip()
        remote = git("rev-parse", "refs/heads/feature/g", cwd=root / "origin.git").stdout.strip()
        result.assertion(f"{version} apply committed and pushed", applied.returncode == 0 and head == remote)

        # Drift: a commit after the plan. Apply must refuse with nothing run.
        (repo / "specs" / "results" / "attribution.yaml").write_text("- id: G-2\n")
        second = run("closeout", "new", "--ticket", "g").stdout.split()[0]
        path = repo / ".git" / "skt-closeout" / second / "draft.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), commit_message="close-out g2")))
        run("closeout", "plan", second)
        digest = json.loads((path.parent / "plan.json").read_text())["digest"]
        (repo / "late.txt").write_text("late\n")
        git("add", "late.txt", cwd=repo)
        git("commit", "-qm", "late", cwd=repo)
        late = git("rev-parse", "HEAD", cwd=repo).stdout.strip()
        refused = run("closeout", "apply", second, "--accept", digest)
        result.assertion(f"{version} refuses a drifted plan before any step",
                         refused.returncode == 4 and git("rev-parse", "HEAD", cwd=repo).stdout.strip() == late)
        review_cases(result, version, repo, run)
    return result


def _new(run, repo, **fields):
    closeout_id = run("closeout", "new", "--ticket", "g").stdout.split()[0]
    path = repo / ".git" / "skt-closeout" / closeout_id / "draft.json"
    path.write_text(json.dumps(dict(json.loads(path.read_text()), push=False, **fields)))
    return closeout_id, path.parent


def _planned(run, closeout_id, attempt):
    done = run("closeout", "plan", closeout_id)
    return done.returncode, json.loads((attempt / "plan.json").read_text())


def review_cases(result, version, repo, run):
    """The four ways #302's review showed a READY plan could lie, through the installed CLI."""
    # A pre-commit hook the real commit would run: the rehearsal runs it too.
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'hook says no' >&2\nexit 1\n")
    hook.chmod(0o755)
    closeout_id, attempt = _new(run, repo, commit_message="close-out g3")
    code, plan = _planned(run, closeout_id, attempt)
    result.assertion(f"{version} a refusing pre-commit hook blocks the plan",
                     code == 4 and "hook says no" in plan["rehearsal"]["steps"]["commit"]["output"])
    hook.unlink()

    # A code edit after the close-out began: blocked, and still blocked on a re-plan.
    closeout_id, attempt = _new(run, repo, commit_message="close-out g4")
    (repo / "app.py").write_text("fixed = True\n")
    first, plan = _planned(run, closeout_id, attempt)
    again, plan2 = _planned(run, closeout_id, attempt)
    result.assertion(f"{version} a code edit blocks the plan, and a re-plan keeps it blocked",
                     first == 4 and again == 4 and plan2["out_of_scope"] == ["app.py"])
    (repo / "app.py").unlink()

    # A ticket status flipped after the close-out began: the close guard's input.
    plan_file = repo / "specs" / "desired_program_model" / "ticket_plan.yaml"
    plan_file.parent.mkdir(parents=True, exist_ok=True)
    plan_file.write_text("version: 1\ntickets:\n  - id: G-1\n    status: next\n")
    closeout_id, attempt = _new(run, repo)
    plan_file.write_text("version: 1\ntickets:\n  - id: G-1\n    status: done\n")
    code, plan = _planned(run, closeout_id, attempt)
    result.assertion(f"{version} a ticket status flip blocks the plan",
                     code == 4 and plan.get("status_flips") == ["G-1: next -> done"])
    plan_file.unlink()

    # Nothing to commit in the rehearsal is still a recorded, checked commit set.
    git("add", "-A", cwd=repo)
    git("commit", "-qm", "settle", cwd=repo)
    closeout_id, attempt = _new(run, repo, commit_message="close-out g5")
    code, plan = _planned(run, closeout_id, attempt)
    result.assertion(f"{version} an empty rehearsed commit is recorded as []",
                     code == 0 and plan["rehearsal"]["steps"]["commit"].get("committed") == [])


if __name__ == "__main__":
    main()
