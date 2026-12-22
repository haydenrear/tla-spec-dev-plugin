# /// script
# requires-python = ">=3.11"
# dependencies = ["testgraphsdk", "pytest>=8", "pyyaml>=6"]
# [tool.uv.sources]
# testgraphsdk = { path = "../sdk/python", editable = true }
# ///
"""Verify a real ticket and the pinned runner against the selected engine checkout."""
from pathlib import Path
import sys

from testgraphsdk import NodeResult, NodeSpec, node, procs

SPEC = (NodeSpec("skt.moon-ticket").kind("assertion").tags("skt", "moon", "ticket")
        .timeout("900s").side_effects("fs:tmp", "net:external"))


@node(SPEC)
def main(ctx):
    script = Path(__file__).resolve().parents[1] / "support/skt_moon_workflow.py"
    record = procs.run(ctx, "ticket-moon", [sys.executable, str(script)])
    result = NodeResult.pass_(ctx.node_id)
    result.process(record)
    result.assertion("real ticket inherits repo and restores the project's Moon output", record.exit_code == 0)
    return result


if __name__ == "__main__":
    main()
