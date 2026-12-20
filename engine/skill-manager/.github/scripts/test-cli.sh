#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
# RunTests exercises an unnamed CLI as well as the real WTA. Setting the
# launcher directory here would supply a CLI pin to the unnamed fixture.
unset SKILL_MANAGER_INSTALL_DIR
# Compare against the scaffolder shipped with this plugin, including on clean CI runners.
if [[ -f ../../skills/test-graph/scripts/_common.py ]]; then
  export TEST_GRAPH_SCRIPTS="$(cd ../../skills/test-graph/scripts && pwd)"
fi
export SKILL_MANAGER_WTA="$(uv run --project wta --frozen --group dev python -c 'import shutil; print(shutil.which("wta") or "")')"
test -x "$SKILL_MANAGER_WTA"
exec jbang RunTests.java
