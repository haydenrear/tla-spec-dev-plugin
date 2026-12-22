#!/usr/bin/env bash
# Compare a clean linked checkout to the original build, including its Moon verdict.
set -euo pipefail
cd "$(dirname "$0")/.."
python_bin=$(uv python find ">=3.11")
moon="${MOON_BIN:-moon}"
jar=engine/skill-manager/dist/skill-manager.jar
export MOON_TELEMETRY=false
git diff --quiet HEAD -- engine/skill-manager .moon || {
  echo "Commit the engine and Moon inputs before comparing worktrees" >&2
  exit 1
}
"$moon" run engine-cli:build
scratch=$(mktemp -d)
tree="$scratch/ticket"
git worktree add --quiet --detach "$tree" HEAD
cleanup() {
  git worktree remove "$tree" && rmdir "$scratch"
}
trap cleanup EXIT
test ! -e "$tree/$jar"
(cd "$tree" && "$moon" run engine-cli:build)
cmp "$jar" "$tree/$jar"
"$python_bin" - "$tree/.moon/cache/runReport.json" <<'PY'
import json
import sys
from pathlib import Path
actions = json.loads(Path(sys.argv[1]).read_text())["actions"]
tasks = [a for a in actions if a.get("node", {}).get("params", {}).get("target") == "engine-cli:build"
         and a["node"].get("action") == "run-task"]
if len(tasks) != 1 or tasks[0]["status"] != "cached":
    sys.exit(f"Expected one cached engine-cli:build, got {tasks!r}")
PY
java -jar "$tree/$jar" --version | grep -Fx "skill-manager $("$python_bin" scripts/release-version.py)"
