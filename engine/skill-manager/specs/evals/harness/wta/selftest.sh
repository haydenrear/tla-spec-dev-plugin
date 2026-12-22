#!/bin/sh
# Exercise fixture contracts and tamper controls only. No model calls.
set -eu
cd "${1:?pass the epic tla-spec-dev plugin checkout}"
exec "${PYTHON:-skills/skt/.venv/bin/python}" -m pytest --noconftest -q \
  tests/test_wave27_eval_hooks.py tests/test_mono_repo_eval_cases.py
