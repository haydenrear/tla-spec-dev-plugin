# The worktree engine: `skt wta`

`wta` is the one piece of code that adds, removes, moves, prunes, adopts and
releases a git checkout or worktree in a skill-manager home. It is the uv
project at `wta/` in the skill-manager repository, shipped with skill-manager
and pinned to its version. skt carries no copy of it, of its checks or of its
catalog: `skt wta` runs the wta that belongs to the session's home.

## Every case, with its meaning and remedy

- **The catalog page:** `docs/wta-cases.md` in the skill-manager repository,
  generated from `wta/catalog/cases.yaml`. Every wta outcome is success or one
  of those cases.
- **One case, from the terminal:** `skt wta explain <case>`. It prints id,
  title, class (and exit code), severity, invariant, trigger, effect, remedy
  and operations, read from the catalog of the home's own wta
  (`wta/src/wta/cases.py`, generated from `cases.yaml`). `--json` for a
  machine-readable entry. The id is case-insensitive and the `WTA-` prefix is
  optional (`skt wta explain wt-locked`).

```
$ skt wta explain WTA-WT-LOCKED
id         WTA-WT-LOCKED
title      the worktree is locked
class      refusal (exit 20)
severity   data-loss
invariant  NoSilentLoss
trigger    `<store>/.git/worktrees/<name>/locked` exists (`git worktree lock`, ...)
effect     Refuse to remove, move or prune it; the lock reason is printed. ...
remedy     Read the reason; if it no longer applies, `git -C <store> worktree unlock <path>`, then re-run.
operations remove, move, prune, release, close-out
catalog    docs/wta-cases.md in skill-manager (generated from wta/catalog/cases.yaml)
```

## Running the engine: `skt wta <verb> ...`

Every argument after `wta` goes to wta unchanged and wta's stderr is passed
through as it is written. Its stdout is **read and checked exactly as `skt
status` checks it** (MRC-48, R2C-C1): a complete document for the verb run is
printed unchanged and **its exit code is skt's** -- a refusal keeps 20 and its
case. Anything else -- not JSON, partial JSON, a crash, a document that is
incomplete, answers another verb or disagrees with its own exit -- is a client
case on stderr with skt's remedy, exit 21:

| exit | meaning | from |
| --- | --- | --- |
| 0 | ok (warnings and adoptions included) | wta |
| 20 | refused: nothing changed; read `cases[0].remedy` | wta |
| 21 | error: rolled back; the case says what failed | wta |
| 21 | wta gave no outcome: a client case `SKM-WTA-*` (below) | skt |
| 2 | `skt wta explain` was given an id that is not a case; `SKT_STATUS_WTA_BUDGET` is not a finite number > 0 | skt |

**Client cases.** When wta gives no outcome at all, skt names one of six
client cases, each class error, exit 21, printed with its remedy. They are the
same ids and exit code skill-manager's Java client uses (`WtaClientFailure`),
and the catalog's `client:` section carries them (MRC-45, DEF-MRC43-002):

| id | when |
| --- | --- |
| `SKM-WTA-UNAVAILABLE` | no wta located for the home, or it would not start (was exit 22) |
| `SKM-WTA-TIMEOUT` | it did not answer in time (for `skt status`: the shared budget ran out) |
| `SKM-WTA-CRASHED` | it exited non-zero with no JSON document |
| `SKM-WTA-NOT-JSON` | it exited 0 but stdout is not exactly one JSON document (trailing data included) |
| `SKM-WTA-DISAGREES` | the document is not complete or contradicts itself: `wta` is not the integer 1; `verb` is not the verb run; `outcome` is not ok/refused/error; `exit_code` is not an integer, not the one the outcome fixes, or not the process's; `cases` is not a list of objects each with `id` and `class`; `result` is not an object; a key appears twice; or a non-ok outcome names no case |
| `SKM-WTA-UNKNOWN-CASE` | it named a case id this home's catalog lacks (the case is shown with wta's own remedy) |

`skt wta explain SKM-WTA-<...>` explains a client case. Each client case's
remedy is skt's: the catalog's per-client `skt` remedy where the home's wta
carries one (`remedy: {java, skt}`, MRC-47), else skt's own text -- never the
Java client's, which names `SKILL_MANAGER_WTA` (skt reads `SKT_WTA`, R2C-C6).
wta's stdout and stderr are decoded with `errors="replace"`, so a non-UTF-8 byte
never loses a valid document (R2C-C3).

2 is skt's own usage error and does not collide with wta's 20/21 or with
skt's `WtError` codes (3 BootstrapFailed, 4 CloseRefused, 7 StaleBase).

Verbs (`skt wta <verb> --help` prints wta's usage as JSON): `list`, `add`,
`remove`, `release`, `prune`, `move-detect`, `close-out`, `manifest`. Every
outcome is one JSON document:

```
{"wta": 1, "verb", "outcome": "ok"|"refused"|"error", "exit_code",
 "cases": [{"id", "class", "severity", "title", "subject", "detail", "remedy"}],
 "result": {...}}
```

## How skt finds wta for a home

First hit wins. `skt wta --where` prints which one and why.

1. **`$SKT_WTA`** — a wta project directory (holding `pyproject.toml` and
   `src/wta/cli.py`). For operators and tests. Set but wrong is a failure
   (`SKM-WTA-UNAVAILABLE`, exit 21), never silently passed over for the next rung.
2. **The home's pinned CLI.** `<home>/bin/cli/skill-manager` is the generated
   shim that pins one skill-manager build (`cli="${SKILL_MANAGER_CLI:-<path>}"`).
   A checkout holds `wta/` beside its `skill-manager` launcher; a release
   (the tarball, brew's `libexec`) holds it at `<stage>/share/wta` beside
   `<stage>/bin/skill-manager` -- the same `$SKILL_MANAGER_INSTALL_DIR/wta`
   skill-manager's own Java client runs. Either way the home gets the wta of
   exactly the skill-manager version it runs. `$SKILL_MANAGER_CLI` overrides
   the pin, as the shim itself honours it; a symlinked launcher is followed
   to its checkout or stage.

There is **no PATH fallback**, on purpose: a wta from another skill-manager
version would judge this home against a different catalog.

When nothing is found, skt says which home, every rung it checked, and the
fix (`export SKT_WTA=<skill-manager>/wta`, or re-pin the home with
`skill-manager home shims --home <home>`), as `SKM-WTA-UNAVAILABLE`, exit 21.

wta declares no runtime dependencies, so skt runs it from its source tree on
skt's own interpreter (`python -m wta` with `src/` on `PYTHONPATH`): no venv
is created inside the skill-manager checkout. If wta ever declares
dependencies, skt runs it with `uv run --project <wta>` instead.

## What `skt status` shows

A `worktrees` block: **everything wta names in the session's home that is not
harmless**, each with its case id, what it is about, and the remedy wta
prints:

```
worktrees  3 at risk (wta) — explain any with: skt wta explain <case>
  WTA-WORK-UNPUSHED-BRANCH refs/heads/main — 1 commit(s) held nowhere else, first 1f3616caf8d6
    remedy: Push each named branch (`git -C <checkout> push <remote> <branch>`), or merge it ...
  WTA-WT-LOCKED /work/wts/locked — locked: on usb
    remedy: Read the reason; if it no longer applies, `git -C /work/project/.git worktree unlock /work/wts/locked`, then re-run.
  WTA-WT-MISSING /work/wts/moved — no directory at the recorded path (HEAD t/moved); moved or deleted
    remedy: Decide. If it moved, find and repair it (`wta move-detect --store /work/project/.git --search /work/wts --repair`). ...
```

**The filter (MRC-46).** There is no allow-list of "risky" ids -- that one
dropped every case it did not name, so an unpushed clone or a call that never
ran read "none at risk" (step-2b review R2B-C1/C2). A case is shown when:

- its outcome is not ok -- **every** case of a refused or error answer; or
- its area is `WORK`, `WT`, `REPO`, `REF` or `REC` (`WTA-<area>-...`); or
- this home's catalog does not have it (`SKM-WTA-UNKNOWN-CASE`).

The only cases dropped are those the catalog itself rates harmless: a
`warning` or `adopted` case of severity `confusing` or `refuses-valid-use`, in
an ok answer (the engine completed and nothing is at risk).

Shown cases go to one of two lists:

- **at risk** (`worktrees.items`) -- every shown catalog case not below;
- **wta could not answer** (`worktrees.error_cases`) -- an `error`-class
  case, a refusal rated `refuses-valid-use`/`confusing` (`WTA-USAGE-INVALID`,
  `WTA-NOT-INSTALLED`, ...: the check did not run), an unknown id, and every
  client case (`SKM-WTA-TIMEOUT`, `-CRASHED`, `-NOT-JSON`, `-DISAGREES`,
  `-UNAVAILABLE`).

`worktrees  none at risk (wta)` only when every call answered and nothing was
shown. The text prints six entries per list with their remedies and names the
ids of the rest; `skt status --json` carries every one.

skt asks wta; it does not re-implement a check:

- `wta close-out --check --fast --offline --home <home>` — every checkout and
  file inside the home. `--offline` (MRC-45) runs no `ls-remote` and no fetch: a
  commit local data cannot prove published is at risk, and nothing is
  written into any store (R2B-C3). `--fast` (MRC-47) also skips judging the
  shared cache and says so with `WTA-CACHE-NOT-JUDGED`, shown as an
  `advisory:` line under the block, not as a risk. It is passed only when the
  home's catalog has that case; an older wta gets the full offline check.
- `wta list --store <project>` when the home is `<repo>/.skill-manager` —
  the project repository's worktrees (missing, locked, unreadable refs and
  records) and a pending journal (`WTA-OP-INTERRUPTED`). For a detached one,
  `wta close-out --check --offline --home <worktree>`, every case it shows
  (detached commits, a stash, untracked files...).

**Status is read-only.** It never runs `move-detect`: that verb takes wta's
store lock and writes `wta.lock`, and a session start must not make another
session's `wta remove` refuse `WTA-STORE-BUSY`. A missing registration is
shown as `WTA-WT-MISSING`; whether it moved is the agent's question, answered
by the remedy (`skt wta move-detect ...`).

**One budget.** Every wta call of one status shares one deadline: 8 s by
default, `SKT_STATUS_WTA_BUDGET=<seconds>` to change it -- a finite number
greater than 0; anything else (`inf`, `nan`, `0`) is a usage error naming the
variable and `skt status` exits 2 (R2C-C4). A timeout kills wta's whole
process group and stops waiting at once, even for a child that left the group
holding a pipe (R2C-C7). The home's close-out
and the project's list run concurrently, the detached checks after them with
what is left; a call that runs out of time is killed with everything it
started, and the report says the budget ran out. `SKT_STATUS_WTA=off` skips
the whole block (`worktrees: null` in `--json`). `skt status --json` carries
every item under `worktrees.items` and every error case under
`worktrees.error_cases`, each as `{case, subject, detail, remedy, source}`
(a client case also carries `title` and `exit_code`; an unknown id
`client_case: SKM-WTA-UNKNOWN-CASE`). `worktrees.error` joins the client
cases' details, for older readers; `worktrees.advisories` carries the advisory
cases. A pending journal `wta list` cannot read is shown as unreadable, with
the reason.
