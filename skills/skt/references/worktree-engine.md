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
| 0 | announced: nothing deleted; the set and its `--yes --plan <digest>` confirm line are on stderr | wta |
| 20 | refused: nothing changed; read `cases[0].remedy` | wta |
| 21 | error: rolled back; the case says what failed | wta |
| 21 | wta gave no outcome: a client case `SKM-WTA-*` (below) | skt |
| 2 | `skt wta explain` was given an id that is not a case; `SKT_STATUS_WTA_BUDGET` or `SKT_WTA_TIMEOUT` is not a finite number > 0 | skt |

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
| `SKM-WTA-UNKNOWN-CASE` | it named a case id this home's catalog lacks (the case is shown with wta's own remedy, labelled `wta's remedy:`, then skt's re-pin remedy); an ok answer with one exits 21, a refused or error one keeps its 20/21 |

**Meaning, not only shape (MRC-50, R2D-C1/C2/C6).** skt checks what
skill-manager's `WtaResult.decode` checks, so the two clients agree:

- every case the home's catalog knows carries the catalog's `class` (and
  `severity`, when given) -- an ok answer calling a refusal a warning is
  `SKM-WTA-DISAGREES`;
- the outcome is the one its cases make: any refusal -- `refused`; else any
  error -- `error`; else `ok` (or `announced`). An ok answer carrying an error
  case or a refusal is `SKM-WTA-DISAGREES`, never exit 0;
- a case the catalog lacks may make the outcome stronger, never weaker, and an
  ok answer with one is never exit 0 (`SKM-WTA-UNKNOWN-CASE`, 21);
- `result` has the shape its verb gives: an ok `list` carries a `worktrees`
  list (a list answer with none examined nothing); an `announced` answer
  carries its plan digest (`result.plan`), a deletion set (`result.delete`) and
  the warning, and its `information` is an object (MRC-49's keys, PR #557).

**A deadline (R2D-C3).** `skt wta <verb>` gives wta no stdin, starts it in its
own process group and waits at most 600 s (`SKT_WTA_TIMEOUT=<seconds>`, a
finite number > 0, else exit 2). At the deadline the whole group is killed:
`SKM-WTA-TIMEOUT`, 21. Once wta itself has exited, skt waits at most 2 s more
for its output pipes: a process wta started outside its group that still holds
stdout is `SKM-WTA-TIMEOUT` too, not a hang.

## Announce, then confirm: `skt close-out` and every destructive verb

wta deletes nothing it has not announced (design
`results/epic-monorepo-cache/design/announce-then-delete.md` §2.1, §7, in
skill-manager). A destructive verb (`close-out`, `release`, `remove`) run
without `--yes --plan <digest>` deletes nothing and answers outcome
`announced`, **exit 0**. skt prints wta's document unchanged on stdout and,
on stderr, a human block that ends with the exact command that confirms:

```
$ skt close-out --worktree /work/wts/t-12
{"wta":1,"verb":"close-out","outcome":"announced","exit_code":0,...}
wta close-out announced: nothing was deleted. Confirming deletes exactly this set:
  worktree  /work/wts/t-12
  branch    refs/heads/home/h1/t-12 at 0123456789abcdef...  [/work/project/.git]
WARNING: This will permanently delete everything listed below. Nothing is kept and nothing can be restored. ...
For information only, not a guarantee: git's own `status --short` and `log --oneline @{u}..` for each worktree, ...
  /work/wts/t-12
    git status --short:
      ?? notes.txt
    git log --oneline @{u}..:
      abc1234 wip
To delete exactly this set, run:
  skt close-out --worktree /work/wts/t-12 --yes --plan 7d3c0ffee0123456
```

The set has five kinds, each one row: `worktree` (a missing or locked one
says so), `branch` (with the tip it will be deleted at, and its store),
`store`, `record` (a home's record in a shared store) and `directory` (the
home itself, for `close-out --home`). `kept` rows name a branch wta will not
delete and why; `note` rows carry the planner's notes.

- **Nothing prompts, nothing waits.** skt returns at once; the agent that owns
  the deletion reads the set, saves what it wants kept (commit and push, or copy
  it out), and only then confirms with the last line. The digest is the key: it
  proves the announcement was read.
- **Who confirms.** A ticket worktree's close-out is not its ticket agent's to
  confirm. An epic ticket agent (or a close-out agent) only **rehearses** it,
  plan only: `skt ticket closeout plan <id>`, which runs this announcement
  without `--yes` and prints the listing and its digest, never a confirm line
  (R2G-C7). It never runs the `--yes --plan` line, `skt ticket closeout apply`
  or `skill-manager home close-out` itself. Only the epic agent applies, at
  retire, through `skt ticket closeout apply`; after a refusal or error there,
  apply asks for a new plan and prints no confirm (R2G-C5). `apply` refuses to
  run from inside the worktree it closes out (R2H-C7). An ordinary (non-epic)
  ticket has no epic agent: its owner applies, from the main working tree
  (R2H-C8, `references/closeout-agent.md`).
- `skt close-out (--worktree <path> | --home <home>) [--yes --plan <digest>]`
  is `skt wta close-out` with its own name in the confirm line. It drives only
  a wta of announce-then-confirm (its catalog has `WTA-PLAN-REQUIRED`): an
  older wta's close-out deletes on the first run, so skt refuses it
  (`SKM-WTA-UNAVAILABLE`, 21). Not `skt ticket closeout` (formerly `skt
  closeout`, now a deprecated alias), which closes a ticket's PR — and whose
  ticket plan ends with this very worktree close-out (MRC-55): `plan` records
  the announcement, `apply` (the epic agent's only) confirms its digest
  (`references/closeout-agent.md`). An epic ticket's agent rehearses that plan;
  it does not confirm `skt close-out` on its own worktree.
- **`skt wta close-out|release|remove` is guarded the same way** (MRC-52,
  R2E-C6): on a wta whose catalog lacks `WTA-PLAN-REQUIRED` skt does not start
  it at all, and answers `SKM-WTA-UNAVAILABLE` (21). So "a destructive verb
  without `--yes --plan` deletes nothing" holds whichever wta the home pins.
  Since MRC-54 (R2F-C4) the guard is in `run_json` too, the call every other
  skt path uses (status included), not only in the two front doors.
- **The confirm line drops announce-only flags** (R2E-C1): an announcement
  asked for with `--check` is confirmed by the same command without `--check`,
  which wta refuses beside `--yes`.
- **A flag is read as wta's parser reads it** (MRC-54, R2F-C2/C3): wta has
  accepted any unambiguous prefix of a long option, so `--ye --pl D` is a
  confirm and `--chec` is `--check`. skt resolves each token against the verb's
  own options -- so `--chec` on `remove` stays, since there it is `--checkout`
  -- both when it decides whether a run confirmed and when it builds the confirm
  line. Since MRC-53 wta refuses abbreviations (`allow_abbrev=False`): a prefix
  is `WTA-USAGE-INVALID` (20), which skt reports as wta's refusal, with no
  confirm line. skt never sends or expands a prefix itself: the resolution only
  reads an answer a pinned pre-MRC-53 wta already gave.
- **A warning case on an announcement is printed** (R2E-C5), e.g.
  `wta close-out reported WTA-PRUNE-SIBLING-KEPT <path> -- ...`, not only kept
  in the JSON.
- `--yes` without `--plan` is wta's `WTA-PLAN-REQUIRED`; a set that changed
  between the two runs (a new worktree, a branch that moved) is
  `WTA-PLAN-CHANGED`, which deletes nothing and carries the new announcement --
  skt renders it with the new confirm line. Both map like any case.
- git's status lines are **information, labelled as not a guarantee**: wta
  does not judge whether work is saved anywhere.
- After `--yes --plan`, two more cases can come back (MRC-49):
  - `WTA-STEP-FAILED` (error, 21) means a step of the confirmed deletion
    failed. It is a failure like any error case. Run the verb again without
    `--yes` to see what is left.
  - `WTA-BRANCH-KEPT` (warning) means a branch moved after the announcement,
    so wta kept it instead of deleting it. The deletion still completed: the
    exit stays 0, and skt prints
    `wta close-out reported WTA-BRANCH-KEPT <ref> ...` on stderr. It is
    reported, not failed.

### Read strictly (MRC-52)

skt renders an announcement only if it can render all of it. Each of these is
`SKM-WTA-DISAGREES` (21), never an empty or clean rendering (step-2e review
R2E-C2, C3, C4, C7):

- `result.delete` names a kind other than the five above, or lacks one of them,
  or holds one that is not a list -- JSON `null` included (R2F-C5) -- (an
  unknown kind is a deletion skt cannot show, so it cannot be confirmed);
- a `result.inside` item of a kind that carries git's state (`repository`,
  `gitlink`, a `worktree` whose registration is not `gone`) has no `status`, a
  `repository` or `store` has no `refs`, or a list field (`found_by`,
  `home_ids`, `homes`, `users`) or object field (`refs`, `unreadable_refs`) holds
  any other type (`refs: []` included); absent or null is "none" (R2H-C6). MRC-58's
  fields are read as strictly: `only_here_count` a count, `only_here` and
  `only_here_from` lists of text, never more shas than the count, on an item, a
  deleted worktree, a branch or a `store_states` entry (which must carry them);
  `store_states` a list. Absent means an older engine. The Java client reads the
  same document the same way;
- `result.information` is missing, or an entry has no `status` or `unpushed`,
  or one that is not text (it would have read as "(clean)");
- `announced` from a verb that cannot announce (`list`, `add`, `prune`,
  `move-detect`, `manifest`);
- `ok` from `close-out`, `release` or `remove` run without `--yes` (and not
  `--help`): that run must announce, so an `ok` means wta acted or contradicts
  the protocol. In `skt status` such a close-out is a case, and the information
  line says `not known`, never "nothing a close-out would delete".

A worktree whose `state` is `foreign` (MRC-51: the directory at its path is no
longer that worktree) is shown as such: its directory is kept and only the
registration goes. Any other unfamiliar state is shown as wta gave it. A `kept`
row for a directory (MRC-51) names its kind and path, e.g.
`kept      directory /h/skills/a — no longer this worktree`; a kept
branch shows its ref and tip as before. After `--yes --plan`, `WTA-WT-KEPT`
(warning, exit 0) says a worktree's directory was kept because it was no longer
that worktree; skt prints it like `WTA-BRANCH-KEPT`.

**What is inside a deleted directory is listed, then deleted on confirm**
(MRC-56, step-2g owner Q1; `WTA-HOME-NESTED` is retired). The announcement's
`result.inside` itemises every home and git entry inside each directory the
verb removes: `home` (found by layout, descriptor, marker or a record),
`worktree` (its store, registration and owner), `repository` / `store` (refs,
and the worktrees OUTSIDE that use it) and `gitlink`, each with git's state.
skt reads it strictly (an unknown kind, a missing path or a JSON null is
`SKM-WTA-DISAGREES`, never "nothing inside"; an engine before MRC-56 sends no
key, and then nothing is listed) and prints it under the set, marking with
`!!` what an agent must not miss:

```
  inside    /w/t-12 -- deleted with it, each of these:
       home       /w/t-12/.skill-manager  [found by layout]
    !! repository /w/t-12/.skill-manager/plugins/p  [no home recorded]  main at e4d9aef270c9; 1 ref(s)
         !! 1 UNCOMMITTED change(s)
         !! 1 UNPUSHED commit(s) (vs origin/main)
    !! store      /w/t-12/build/s.git  [no home recorded]  2 ref(s)
         !! USED BY 1 worktree(s) OUTSIDE: deleting it breaks them
         outside user: /w/outside (home ?, side at eba3d668fe8d, present)
```

wta's `deleted with <dir>: …` notes say the same for older clients; skt shows
them once, as the listing. `skt status` counts each listed item among what a
close-out would delete (`inside:<kind>` rows). The digest covers the listing:
a change inside between announce and confirm is `WTA-PLAN-CHANGED`, within
git's view. `WTA-PLAN-CHANGED` covers git's view only: tracked changes (their content too, as a hash of `git diff HEAD`), and the untracked files git reports, in the target worktree and every repository inside it (MRC-58). Ignored files, and anything else git does not report, are not covered: they are not named, and a change to them between announce and confirm is not `WTA-PLAN-CHANGED`. A repository, store or branch with commits that exist only here is marked `!! N commit(s) exist only
here (wta's listing)`. The comparison uses local tracking refs for configured remotes and can be stale. JSON lists up to 100 commit IDs (MRC-58's `only_here_count`, `only_here`,
`only_here_from`; the digest covers the full set). So is each deleted worktree,
whose own state (`tip`, `changes`, `staged`, `untracked`, `unpushed`, `status`, `diff`, `index`)
is printed under the set, and each deleted store in `result.store_states`, with
every outside worktree that loses it (`!! USED BY <path> …: it loses its
store`). The receipt includes the index hash and staged change count for outside users when available.
A `SUBMODULE` warning names the Git directory, staged count and index hash
for a submodule whose index would disappear with its parent. Save those
staged edits before reviewing a fresh plan, even when every commit is backed up.
From a wta before MRC-58, which sends no count, skt asks git itself
(`rev-list <tip> --not --remotes` over the listed refs) and says "skt's check".
skt never says "clean" or "nothing unpushed" from HEAD alone (R2H-C1). `skt status` never cuts a row that carries `!!` and never says
"nothing uncommitted and nothing unpushed" beside one (R2H-C3). The only
refusal left is `WTA-DIR-UNREADABLE` (exit 20): a path wta cannot read cannot
be listed, so nothing is deleted and no confirm line is printed.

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

wta judges no work (MRC-49: announce-then-delete). So status gives **no "at
risk" verdict and never says "none at risk"**. It asks wta to announce, which
deletes nothing, and shows three things:

- **what a close-out would delete** (`worktrees.deletes` in `--json`, MRC-54,
  R2F-C1): every entry of every announced set -- worktrees (missing ones too),
  branches, stores, records and directories, the home's own directory
  included -- counted by kind, the first few listed with the call that
  announced them. Status says "nothing a close-out would delete" only when every
  close-out it ran announced and every set was empty.
- **git's own lines, as information, not a guarantee** (`worktrees.information`
  in `--json`). For each worktree wta announced, this is `git status --short`
  and `git log --oneline @{u}..`, printed and never judged.
- **every case wta names** that the catalog does not rate harmless, each with
  its id, its subject and the remedy wta prints. Examples are a locked or
  missing worktree, an unreadable ref or record, and a client case.

```
worktrees  a close-out would delete 4 item(s), as announced (nothing was deleted): 2 worktrees, 1 branch, 1 directory
  worktree  /work/wts/t-12  [wta close-out --worktree /work/wts/t-12]
  ...
worktrees  information only, not a guarantee (git's own status; wta judges nothing): 2 worktree(s)
  /work/wts/t-12
    git status --short:
       M SKILL.md
    git log --oneline @{u}..: (none)
worktrees  2 case(s) named (wta) — explain any with: skt wta explain <case>
  WTA-WT-LOCKED /work/wts/locked — locked: on usb
    remedy: Read the reason; if it no longer applies, `git -C /work/project/.git worktree unlock /work/wts/locked`, then re-run.
  WTA-WT-MISSING /work/wts/moved — no directory at the recorded path (HEAD t/moved); moved or deleted
    remedy: Decide. If it moved, find and repair it (`wta move-detect --store /work/project/.git --search /work/wts --repair`). ...
```

skt asks wta and does not re-implement a check. These are the calls, none of
which deletes, fetches or locks:

- `wta close-out --home <home>` announces the session's home.
- When the home is `<repo>/.skill-manager`, `wta list --store <project>` reads
  the project repository's worktrees (missing, locked, unreadable refs and
  records). Then `wta close-out --worktree <path>` announces each one except
  the main checkout.

No call passes `--yes`, so nothing is deleted. `--offline` and `--fast` are a
usage error since MRC-49 (DEF-MRC49-003), and status passes none of them
(`--check` announces only, the default without `--yes`). A wta whose catalog lacks `WTA-PLAN-REQUIRED` predates
announce-then-confirm. Its close-out without `--check` would act, so status
does not run it, and says
`worktrees  not checked (this home's wta predates announce-then-confirm ...)`.

**The filter (MRC-46).** There is no allow-list of ids. A case is shown when:

- its outcome is not ok (**every** case of a refused or error answer counts);
- its area is `WT`, `REPO`, `REF` or `REC` (`WTA-<area>-...`); or
- this home's catalog does not have it (`SKM-WTA-UNKNOWN-CASE`).

The only cases dropped are those the catalog itself rates harmless: a
`warning` or `adopted` case of severity `confusing` or `refuses-valid-use`, in
an ok answer. Shown cases go to one of two lists:

- **case(s) named** (`worktrees.items`): every shown catalog case not in the
  next list;
- **wta could not answer** (`worktrees.error_cases`):
  - an `error`-class case (such as `WTA-STEP-FAILED`);
  - a refusal rated `refuses-valid-use`/`confusing` (`WTA-USAGE-INVALID`,
    `WTA-NOT-INSTALLED`, ...), which means the check did not run;
  - an unknown id;
  - every client case (`SKM-WTA-TIMEOUT`, `-CRASHED`, `-NOT-JSON`,
    `-DISAGREES`, `-UNAVAILABLE`).

The text prints six entries per list with their remedies, and names the ids of
the rest. `skt status --json` carries every one.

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
and the project's list run concurrently, and the per-worktree announcements
after them with what is left; a call that runs out of time is killed with everything it
started, and the report says the budget ran out. `SKT_STATUS_WTA=off` skips
the wta calls and says so: `worktrees  not checked (SKT_STATUS_WTA=off)`
(`worktrees.not_checked` in `--json`). `skt status --json` carries
every item under `worktrees.items` and every error case under
`worktrees.error_cases`, each as `{case, subject, detail, remedy, source}`
(a client case also carries `title` and `exit_code`; an unknown id
`client_case: SKM-WTA-UNKNOWN-CASE`). `worktrees.error` joins the client
cases' details, for older readers. Schema 7 (MRC-50) removed
`worktrees.advisories` and `worktrees.fast` along with MRC-47's
`--check --fast` and its `WTA-CACHE-NOT-JUDGED` advisory, and dropped the
journal line (MRC-49 retired the journal).
