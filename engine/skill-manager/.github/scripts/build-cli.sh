#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p dist
work=$(mktemp -d dist/build.XXXXXX)
trap 'rm -f "$work/skill-manager.jar"; rmdir "$work"' EXIT
jbang export fatjar --force -O "$work/skill-manager.jar" SkillManager.java
java -jar "$work/skill-manager.jar" --version | grep -Fx "skill-manager $(cat version.txt)"
mv "$work/skill-manager.jar" dist/skill-manager.jar
