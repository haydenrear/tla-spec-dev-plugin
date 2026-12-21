#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python_bin=$(uv python find ">=3.11")
if ! git diff --quiet HEAD -- || [[ -n "$(git ls-files --others --exclude-standard)" ]]; then
  echo "Commit release inputs before packaging the plugin and CLI" >&2
  exit 1
fi
version=$("$python_bin" scripts/release-version.py)
tag="v$version"
if [[ -n "${GITHUB_REF_TYPE:-}" && "$GITHUB_REF_TYPE" == tag && "$GITHUB_REF_NAME" != "$tag" ]]; then
  echo "Expected tag $tag for this checkout" >&2
  exit 1
fi
engine="$PWD/engine/skill-manager"
out="${1:-$PWD/release}"
mkdir -p "$out"
out=$(cd "$out" && pwd)
moon="${MOON_BIN:-moon}"
test "$("$moon" --version | awk '{print $NF}')" = "2.6.8"
"$moon" run engine-cli:build
export SKILL_MANAGER_RELEASE_JAR="$engine/dist/skill-manager.jar"
bash "$engine/.github/scripts/stage-release-tarball.sh" "$version" "$out"
bash "$engine/.github/scripts/release-tarball-smoke.sh" "$out/skill-manager-$version.tar.gz"
# Historical ticket snapshots remain in Git. Ship the live specs, attribution
# and evals without duplicating old reports and fixture credentials.
git archive --format=tar.gz --prefix="tla-spec-dev-$version/" -o "$out/tla-spec-dev-$version.tar.gz" HEAD -- . \
    ':(exclude)specs/.history' ':(exclude)engine/skill-manager/specs/.history'
"$python_bin" - "$out/tla-spec-dev-$version.tar.gz" <<'PYTHON'
import sys, tarfile
with tarfile.open(sys.argv[1]) as archive:
    members = {path.partition("/")[2] for path in archive.getnames()}
for name in ("skill-manager-repo.toml", "specs/results/monorepo-cache-attribution.yaml",
             "engine/skill-manager/src/main/java/dev/skillmanager/store/HomeCloner.java",
             "evals/run.sh"):
    if name not in members:
        sys.exit(f"Missing release input {name}")
if any(path.startswith(("specs/.history/", "engine/skill-manager/specs/.history/")) for path in members):
    sys.exit("Historical snapshots in release")
PYTHON
(cd "$out" && shasum -a 256 "tla-spec-dev-$version.tar.gz" > "tla-spec-dev-$version.tar.gz.sha256")
