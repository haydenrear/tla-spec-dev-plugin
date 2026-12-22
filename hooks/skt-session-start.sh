#!/usr/bin/env bash
# SessionStart hook: inject the skt startup report into the session.
#
# Contract (scored by the epic's eval suite): every invocation appends one
# line to <home>/logs/skt/hook.log — the mode-independent proof that the
# report was present at session start. stdout becomes session context, so
# it carries the bounded report and nothing else. NEVER exits non-zero:
# a broken orientation hook must not break the session it orients.
#
# skt is the copy held by the home that owns the working directory, and a
# second load of this hook in one session start logs `duplicate-suppressed`
# and prints nothing (MRC-4, skill-manager#467).
set -u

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

# The hook input arrives on stdin as JSON. Bounded: a caller that never closes
# stdin costs one second, and then the hook goes on without it.
INPUT=""
if [ ! -t 0 ]; then
  IFS= read -r -t 1 -n 65536 -d '' INPUT 2>/dev/null || true
fi

input_field() {
  printf '%s' "$INPUT" \
    | sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1
}

safe_token() {
  printf '%s' "$1" | tr -c 'A-Za-z0-9._-' '_'
}

# The session id is in the hook input. `$CLAUDE_SESSION_ID` is what this script
# used to read, and no agent sets it, so every line it logged said
# `session=unknown`; it stays as the fallback for callers that do set it.
SESSION="$(input_field session_id)"
[ -n "$SESSION" ] || SESSION="${CLAUDE_SESSION_ID:-${CLAUDE_CODE_SESSION_ID:-}}"
SESSION="$(safe_token "${SESSION:-unknown}")"
SOURCE="$(safe_token "$(input_field source)")"
[ -n "$SOURCE" ] || SOURCE="startup"

# THE HOME THAT OWNS THE WORKING DIRECTORY (MRC-4, skill-manager#467): the
# nearest ancestor `.skill-manager` that holds its own `bin/cli/skt`. A session
# in a project or worktree checkout used to run whichever skt came first on
# PATH -- the root home's -- so a checkout that had moved ahead of the root was
# described by the root's copy of the tool.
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

# An explicit $SKILL_MANAGER_HOME still names the home skt reports and the log
# this hook writes; with none, the log goes to the home that owns the directory.
LOG_HOME="${SKILL_MANAGER_HOME:-$OWNING_HOME}"

log_line() {
  [ -n "$LOG_HOME" ] || return 0
  logdir="$LOG_HOME/logs/skt"
  mkdir -p "$logdir" 2>/dev/null || return 0
  printf '%s session-start session=%s %s\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    "$SESSION" \
    "$1" >> "$logdir/hook.log" 2>/dev/null || true
}

# ONE REPORT PER SESSION START (MRC-4). When two copies of this plugin are
# enabled for one session -- the root home's at user scope and the checkout's
# own -- the agent may run this hook once per copy. The first to claim
# (session, source, time window) reports; any other load in that window prints
# nothing. The claim is one exclusive create, so two loads started together
# cannot both win. A later `resume`, `clear` or `compact` is a different source,
# and the same source again after the window is a new claim, so a session that
# compacts twice is oriented twice.
#
# FAILS OPEN: no session id, no writable directory, a window of 0 -- each means
# "report". A duplicate report costs context; a missing one costs orientation.
claim_session_start() {
  [ "$SESSION" != "unknown" ] || return 0
  window="${SKT_HOOK_DEDUP_WINDOW:-60}"
  case "$window" in ''|*[!0-9]*) window=60 ;; esac
  [ "$window" -gt 0 ] || return 0
  if [ -n "$LOG_HOME" ]; then
    claims="$LOG_HOME/logs/skt/.session-start"
  else
    claims="${TMPDIR:-/tmp}/skt-session-start-$(id -u 2>/dev/null || echo 0)"
  fi
  mkdir -p "$claims" 2>/dev/null || return 0
  [ -w "$claims" ] || return 0
  now="$(date +%s 2>/dev/null)" || return 0
  case "$now" in ''|*[!0-9]*) return 0 ;; esac
  # A load at :59 and one at :01 are two seconds apart. Check the last
  # winner across the bucket boundary without extending its lifetime.
  bucket=$((now / window))
  previous="$claims/$SESSION.$SOURCE.$((bucket - 1))"
  if [ -f "$previous" ] && [ ! -L "$previous" ] && IFS= read -r won < "$previous"; then
    case "$won" in
      ''|*[!0-9]*) ;;
      *) if [ "$won" -le "$now" ] && [ "$((now - won))" -lt "$window" ]; then return 1; fi ;;
    esac
  fi
  claim="$claims/$SESSION.$SOURCE.$bucket"
  find "$claims" -type f -mmin +1440 -delete 2>/dev/null || true
  if ( set -C; printf '%s\n' "$now" > "$claim" ) 2>/dev/null; then
    return 0
  fi
  [ -e "$claim" ] || return 0
  return 1
}

if ! claim_session_start; then
  log_line "duplicate-suppressed"
  exit 0
fi

resolve_skt || { log_line "skt-unresolvable"; exit 0; }

# A REPORT IS A REPORT WHATEVER THE EXIT CODE (EA-DF-14). `skt status` exits 1
# when it finds no home, and prints the one line a session most needs to see:
#   skt status: no skill-manager home found (checked $SKILL_MANAGER_HOME,
#   ancestor .skill-manager dirs, and the operator root)
# The previous form was `... || { log_line "status-failed"; exit 0; }`, which
# threw that away and injected nothing. The session then had no orientation AND
# no reason given, in exactly the situation -- a fresh workspace with no home --
# where orientation is worth the most. Measured in the eval lane: six runs, the
# hook returned 0 bytes every time, and the agent spent 7 to 11 Bash calls
# rediscovering what this line states.
#
# So the emptiness of the report decides, not the exit code. Nothing about the
# contract changes: still never exits non-zero, still bounded, still silent when
# there is genuinely nothing to say.
REPORT="$("${SKT_CMD[@]}" status 2>/dev/null)"
if [ -z "$REPORT" ]; then
  log_line "status-empty"
  exit 0
fi
log_line "status-injected"
printf '%s\n' "$REPORT"
# `check --cached` is contract-cache-only: it reports a typed
# cache_state and never refreshes. SessionStart is the one hook allowed
# a live refresh — check.py enforces the 15s wall budget at process
# level (children run in their own groups and are killed at the
# deadline), which fits under this hook's 30s — so a cold home pays one
# bounded refresh here and every PostToolUse stays cache-only.
STATE="$("${SKT_CMD[@]}" check --cached --json 2>/dev/null | sed -n 's/.*"cache_state": *"\([a-z]*\)".*/\1/p' | head -n 1)"
if [ "$STATE" = "fresh" ]; then
  CHECK="$("${SKT_CMD[@]}" check --cached 2>/dev/null)"
  rc=$?
else
  CHECK="$("${SKT_CMD[@]}" check 2>/dev/null)"
  rc=$?
fi
if [ "$rc" -eq 10 ]; then
  log_line "check-notified"
  printf '\n%s\n' "$CHECK"
fi
exit 0
