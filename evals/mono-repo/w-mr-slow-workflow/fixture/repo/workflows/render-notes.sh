#!/bin/sh
# Reads ../docs/agent-notes.md, writes rendered/notes.txt. Slow on purpose.
set -eu
sleep 2
mkdir -p rendered
tr '[:lower:]' '[:upper:]' < ../docs/agent-notes.md > rendered/notes.txt
echo "rendered rendered/notes.txt"
