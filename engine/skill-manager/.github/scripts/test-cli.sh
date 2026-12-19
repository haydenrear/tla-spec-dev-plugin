#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export SKILL_MANAGER_INSTALL_DIR="$PWD"
exec jbang RunTests.java
