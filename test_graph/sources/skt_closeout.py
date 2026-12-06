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
    return result


if __name__ == "__main__":
    main()
