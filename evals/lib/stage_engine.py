"""Bind the CLI from the plugin's Git archive to an isolated eval PATH."""
import json
import os
from pathlib import Path
import re
import sys


def stage(cache, commit, record):
    engine = cache / "skill-manager"
    if not re.fullmatch("[0-9a-f]{40}", commit) or not os.access(engine / "skill-manager", os.X_OK):
        raise SystemExit("Missing archived CLI or invalid view commit")
    (engine / ".si14-commit").write_text(commit + "\n")
    wrapper = cache / "bin/skill-manager"
    wrapper.parent.mkdir()
    wrapper.write_text(
        '#!/bin/sh\nset -eu\nexport SKILL_MANAGER_EVAL_COMMIT=' + commit +
        '\nexec "$(dirname "$0")/../skill-manager/skill-manager" "$@"\n'
    )
    wrapper.chmod(0o755)
    unit = dict(unit="skill-manager", origin="engine/skill-manager", pinned_commit=commit,
                verified_head=commit, path=str(engine), ref_source="plugin archive")
    record.write_text(json.dumps(dict(schema="si14.toolchain-run-record.v1",
                                      units=[unit], cache=str(cache), drift=[]), indent=2) + "\n")


if __name__ == "__main__":
    stage(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
