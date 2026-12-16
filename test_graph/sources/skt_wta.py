# /// script
# requires-python = ">=3.11"
# dependencies = ["testgraphsdk"]
# [tool.uv.sources]
# testgraphsdk = { path = "../sdk/python", editable = true }
# ///
"""Run the installed client matrix against the WTA under review."""
import json
import os
from pathlib import Path
import sys

from testgraphsdk import NodeResult, NodeSpec, node, procs

UPSTREAM = "skt.wrapper-installed"
SPEC = (NodeSpec("skt.wta-deletion").kind("assertion").depends_on(UPSTREAM)
        .tags("skt", "wta").timeout("300s").side_effects("fs:tmp"))


@node(SPEC)
def main(ctx):
    wrappers = json.loads(ctx.get(UPSTREAM, "wrappers") or "{}")
    if not wrappers or not os.environ.get("MRC_SKILL_MANAGER_ROOT"):
        return NodeResult.fail(ctx.node_id, "Need installed wrappers and MRC_SKILL_MANAGER_ROOT")
    script = Path(__file__).resolve().parents[1] / "support/skt_wta_workflow.py"
    result = NodeResult.pass_(ctx.node_id)
    for version, wrapper in wrappers.items():
        record = procs.run(ctx, f"wta-{version}", [sys.executable, str(script), wrapper])
        result.process(record)
        result.assertion(f"{version} submodule warning and stale plan refusal", record.exit_code == 0)
    return result


if __name__ == "__main__":
    main()
