# /// script
# requires-python = ">=3.10"
# dependencies = ["testgraphsdk"]
# [tool.uv.sources]
# testgraphsdk = { path = "../sdk/python", editable = true }
# ///
"""Exercise the workflow-role CLI from each installed wrapper."""
import json
import subprocess
import sys
from pathlib import Path

from testgraphsdk import NodeResult, NodeSpec, node

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "support"))
from skt_fixture import child_env, git, init_repo

UPSTREAM = "skt.wrapper-installed"
SPEC = (NodeSpec("skt.workflow-agents").kind("assertion").depends_on(UPSTREAM)
        .tags("skt", "agent").timeout("180s").side_effects("fs:tmp"))


@node(SPEC)
def main(ctx):
    wrappers = json.loads(ctx.get(UPSTREAM, "wrappers") or "{}")
    if not wrappers:
        return NodeResult.fail(ctx.node_id, "wrapper install published no executables")
    fixture = init_repo(ctx.report_dir / "fixtures" / "workflow-agents")
    (fixture / "skt-agents.toml").write_text('[roles]\nreview="local"\n[profiles.local]\nmodel="LOCAL_review"\n')
    git("add", "skt-agents.toml", cwd=fixture)
    git("commit", "-qm", "select review profile", cwd=fixture)
    result = NodeResult.pass_(ctx.node_id)
    for version, wrapper in wrappers.items():
        proc = subprocess.run([wrapper, "agent", "run", "review", "--base", "HEAD^", "--head", "HEAD",
                               "--dry-run"], cwd=fixture, env=child_env(), capture_output=True, text=True)
        result.assertion(f"{version} review dry-run succeeds", proc.returncode == 0)
        if proc.returncode:
            continue
        attempt = Path(proc.stdout.strip())
        request = json.loads((attempt / "request.json").read_text())
        result.assertion(f"{version} resolved the consumer profile", request["model"] == "LOCAL_review")
        result.assertion(f"{version} pinned the added configuration in the diff",
                         '+model="LOCAL_review"' in request["messages"][0]["content"])
        result.assertion(f"{version} spawned no episode", not (attempt / "episode.json").exists())
        result.assertion(f"{version} gives the reviewer read-only search tools",
                         request.get("allowTools") == ["Read", "Grep", "Glob"])
        result.assertion(f"{version} review defaults to its own timeout", request["timeoutSeconds"] == 1800)
        run = lambda *args: subprocess.run([wrapper, "agent", *args], cwd=fixture, env=child_env(),
                                           capture_output=True, text=True)
        usage = run("run", "regress", "--help")
        result.assertion(f"{version} regress help names the wrapper's usage",
                         usage.returncode == 0 and usage.stdout.startswith("usage: skt agent run regress"))
        # The ledger: an attempt as an episode records it, then the owner's verdicts.
        ledger = fixture / ".git" / "skt-agent" / "ledger.jsonl"
        ledger.unlink(missing_ok=True)
        empty = run("findings")
        result.assertion(f"{version} findings on an empty ledger says so",
                         empty.returncode == 0 and "no workflow-agent attempts" in empty.stdout)
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(json.dumps({"event": "attempt", "role": "review", "attempt": "attempt-g1",
                                      "verdict": "findings", "model": "LOCAL_review", "tokens": 10,
                                      "agent_errors": ["unusable review reply: x"],
                                      "rows": [{"id": "REVIEW-g1-1"}, {"id": "REVIEW-g1-2"}]}) + "\n")
        verdicts = [run("dispose", "REVIEW-g1-1", "confirmed"), run("dispose", "REVIEW-g1-2", "refuted"),
                    run("miss", "review", "attempt-g1", "--channel", "test-graph", "--note", "n")]
        result.assertion(f"{version} records dispositions and a miss", all(v.returncode == 0 for v in verdicts))
        unknown = run("dispose", "REVIEW-none-1", "confirmed")
        result.assertion(f"{version} refuses a row it never recorded", unknown.returncode == 2)
        totals = json.loads(run("findings", "--json").stdout or "{}").get("totals") or [{}]
        t = totals[0]
        result.assertion(f"{version} counts saves, mistakes and misses",
                         (t.get("saves"), t.get("mistakes"), t.get("misses"), t.get("pending")) == (1, 2, 1, 0))
    return result


if __name__ == "__main__":
    main()
