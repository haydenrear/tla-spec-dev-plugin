#!/usr/bin/env bash
# PostToolUse hook: surface the last check RESULT — never perform one.
#
# Contract: `skt check --cached` is cache-only in EVERY cache state. A
# fresh cache exits 0/10 as usual; `cache_state` missing/expired exits 0
# with no top-level notifications (stale content is labeled, never
# injected as current), so a cold or expired home costs one state-file
# read per tool call and can never stall a session on git or network.
# The cache is populated elsewhere — the SessionStart hook's bounded
# live refresh, or an operator's explicit `skt check` — which is why
# hooks.json gives this hook 5 seconds: ample for a path that spawns
# no git, and still a hard stop for any regression that reintroduces
# one (2s proved a false-positive tripwire under heavy machine I/O). Exit 10 from skt means notifications exist; they are surfaced
# via hookSpecificOutput
# additionalContext (harnesses that predate that field ignore it — the
# SessionStart injection remains the primary disclosure). NEVER exits
# non-zero, and logs to the hook.log contract only when a notification
# actually fires (one line per session start + one per notification —
# not one per tool call).
set -u

# Drain stdin so a large tool payload can never block or EPIPE the writer --
# but bounded. A caller that leaves stdin open and never closes it (a test
# node, a harness that hands down its own stdin) must not hang the hook: a
# plain `cat` waited on it forever, and the cat outlived a killed hook. The
# harness closes stdin after the payload, so cat normally ends at once; an
# open stdin gets one second. The drain runs on a duplicate of fd 0 because a
# background job in a non-interactive shell otherwise reads /dev/null.
#
# The head of the payload is kept: it carries the session id the dedup below
# keys on. `read` is a builtin, so nothing is left holding the pipe.
INPUT=""
if [ ! -t 0 ]; then
  IFS= read -r -t 1 -n 4096 -d '' INPUT 2>/dev/null || true
  exec 3<&0
  cat <&3 >/dev/null 2>&1 &
  drain=$!
  exec 3<&-
  waited=0
  while kill -0 "$drain" 2>/dev/null && [ "$waited" -lt 50 ]; do
    sleep 0.02
    waited=$((waited + 1))
  done
  kill "$drain" 2>/dev/null || true
  wait "$drain" 2>/dev/null || true
fi

pick_python() {
  if [ -n "${SKT_PYTHON:-}" ]; then printf '%s' "$SKT_PYTHON"; return 0; fi
  for candidate in python3.14 python3.13 python3.12 python3.11 python3 python; do
    resolved="$(command -v "$candidate" 2>/dev/null)" || continue
    if "$resolved" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      printf '%s' "$resolved"; return 0
    fi
  done
  return 1
}

# The home that owns the working directory: the nearest ancestor
# `.skill-manager` holding its own `bin/cli/skt` (MRC-4, skill-manager#467).
owning_home_from() {
  dir="$1"
  while [ -n "$dir" ]; do
    if [ -x "$dir/.skill-manager/bin/cli/skt" ]; then
      printf '%s' "$dir/.skill-manager"; return 0
    fi
    [ "$dir" != "/" ] || return 1
    parent="$(dirname "$dir")"
    [ "$parent" != "$dir" ] || return 1
    dir="$parent"
  done
  return 1
}

OWNING_HOME="$(owning_home_from "$PWD")" \
  || OWNING_HOME="$(owning_home_from "${CLAUDE_PROJECT_DIR:-}")" \
  || OWNING_HOME=""

# Sets SKT_CMD, an array, so a home under a path with a space in it still runs.
resolve_skt() {
  if [ -n "$OWNING_HOME" ]; then
    SKT_CMD=("$OWNING_HOME/bin/cli/skt"); return 0
  fi
  if [ -n "${SKILL_MANAGER_HOME:-}" ] && [ -x "$SKILL_MANAGER_HOME/bin/cli/skt" ]; then
    SKT_CMD=("$SKILL_MANAGER_HOME/bin/cli/skt"); return 0
  fi
  if command -v skt >/dev/null 2>&1; then
    SKT_CMD=(skt); return 0
  fi
  if [ -n "${CLAUDE_PLUGIN_ROOT:-}" ] && [ -f "$CLAUDE_PLUGIN_ROOT/skills/skt/src/skt/cli.py" ]; then
    py="$(pick_python)" || return 1
    SKT_CMD=("$py" "$CLAUDE_PLUGIN_ROOT/skills/skt/src/skt/cli.py"); return 0
  fi
  return 1
}

# The session id is in the hook input; `$CLAUDE_SESSION_ID`, which no agent
# sets, is the fallback. Reading only the variable keyed every session's dedup
# on the one word `unknown`.
SESSION="$(printf '%s' "$INPUT" \
  | sed -n 's/.*"session_id"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1)"
[ -n "$SESSION" ] || SESSION="${CLAUDE_SESSION_ID:-${CLAUDE_CODE_SESSION_ID:-}}"
SESSION="$(printf '%s' "${SESSION:-unknown}" | tr -c 'A-Za-z0-9._-' '_')"

resolve_skt || exit 0

NOTES="$("${SKT_CMD[@]}" check --cached --json 2>/dev/null)"
rc=$?
[ "$rc" -eq 10 ] || exit 0

# Dedup: `check --cached` keeps returning 10 from the cache for the whole
# TTL window, but the contract is one notification per check RESULT, not
# one per tool call. Key on (session, checked_at). UNCONDITIONAL: the
# home path comes from the report itself, so a session launched without
# SKILL_MANAGER_HOME in its environment (bare `claude` at the operator
# root) gets the same once-per-result behavior — the env-gated version
# of this block re-injected the notification block on EVERY tool call
# in exactly those sessions. When even the report has no home, a
# tmpdir marker still enforces the contract.
HOME_DIR="${SKILL_MANAGER_HOME:-}"
if [ -z "$HOME_DIR" ]; then
  HOME_DIR="$(printf '%s' "$NOTES" | sed -n 's/.*"home": *"\([^"]*\)".*/\1/p' | head -1)"
fi
CHECKED_AT="$(printf '%s' "$NOTES" | sed -n 's/.*"checked_at": *\([0-9.]*\).*/\1/p' | head -1)"
if [ -n "$HOME_DIR" ]; then
  MARKER="$HOME_DIR/logs/skt/.notified-$SESSION"
else
  MARKER="${TMPDIR:-/tmp}/skt-notified-$SESSION"
fi
# The claim is one exclusive create per (session, checked_at), so two copies of
# this hook run for the same tool call cannot both inject (MRC-4). If the
# directory cannot be made the hook injects: a repeat costs context, a silent
# hook costs the notification.
CLAIM="$MARKER@$CHECKED_AT"
if mkdir -p "$(dirname "$MARKER")" 2>/dev/null; then
  if ! ( set -C; : > "$CLAIM" ) 2>/dev/null && [ -e "$CLAIM" ]; then
    exit 0
  fi
  for stale in "$MARKER" "$MARKER"@*; do
    [ "$stale" = "$CLAIM" ] || rm -f "$stale" 2>/dev/null || true
  done
fi
NOTES="$("${SKT_CMD[@]}" check --cached 2>/dev/null)"

if [ -n "$HOME_DIR" ]; then
  logdir="$HOME_DIR/logs/skt"
  mkdir -p "$logdir" 2>/dev/null && printf '%s post-tool session=%s check-notified\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$SESSION" \
    >> "$logdir/hook.log" 2>/dev/null || true
fi

ESCAPED=$(printf '%s' "$NOTES" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))' 2>/dev/null) || exit 0
printf '{"hookSpecificOutput":{"hookEventName":"PostToolUse","additionalContext":%s}}\n' "$ESCAPED"
exit 0
