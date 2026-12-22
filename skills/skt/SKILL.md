---
name: skt
description: >-
  The `skt` CLI: orientation and change management for skill-manager homes. Use
  at SESSION START for what is loaded, which home tier this session writes,
  whether you are in an epic or a ticket, and what is stale. Run `skt check`
  to compare a project home with upstream before dispatch. Trigger on "what
  skills are loaded", "am I in a ticket/epic", "update this skill", "new
  version", "sync skills", "publish my skill edit", "please sync with root to
  publish changes globally", "start/finish a ticket", "clean up/retire/sweep
  worktrees", "reclaim disk space from worktrees", "how big is this home", "private bytes",
  "how much disk would removal free", "branch a project home", "skt moon", "WTA",
  "release a ticket", "moved worktree", "confirm a sweep", session startup.
---

# skt

One CLI for the questions every session has and nobody used to answer:
*what is loaded, where am I standing, is anything stale, and how does my
skill edit survive this worktree?*

> **Orienting yourself? Run `skt status` and stop reading.** It answers all
> four of the questions a session starts with — which home tier you are in,
> what is above it, the exact command that carries an edit out of this home,
> and which homes you must never write — in about 360 tokens. **Everything
> below this line is reference, and reading it to orient yourself costs
> roughly forty times more than running the command.**
>
> That number is measured, not asserted. Fresh agents inheriting nothing were
> asked those four questions against a real home: they answered the tier from
> `skt status` and then went hunting for the other three, spending 10,879
> tokens at the worktree tier and 21,186 at the root tier — reading a
> 13,000-token reference page and, at root, skt's own Python source. The
> command already knew every answer. It just did not say the last three out
> loud, and this page did not tell anyone to stop.

```bash
skt status            # startup report: units, plugins, home tier, epic/ticket state, cache shape, CLI version
skt check             # new-version-available, unit errors, stale artifacts, a stale OR too-old skill-manager
skt sync <unit>       # project/worktree home: back to the skill-project.toml pin; --trunk pulls the latest pushed source
skt ticket new <T>    # ticket worktree + its own Skill Manager home, one command
skt ticket new <T> --base HEAD --path <declared-path>  # preserve both when assigned
skt ticket new <T> --cache-profile cheap   # the home LINKS its caches to the project home: nothing rebuilt, nothing built through a link
skt ticket close <T>  # teardown through the close-out gate (--into <home> names the gate's destination)
                      # a project plugin's lifecycle/worktree-pre-remove check/release runs here; its refusal is exit 4
skt ticket list       # every ticket worktree here, and what blocks retiring it
skt ticket sweep      # retire many at once — dry run unless you pass --yes
skt publish [<unit>]  # a home-edited skill -> up one tier -> its own git repo
skt build [<id>]      # rebuild a derived artifact whose inputs you changed
skt moon run <project>:<task>   # a mono-repo's build target or workflow, through the moon version it pins (see below)
skt repo [<name>]     # the mono-repos this home holds, or one in full: checkout, sources, members, targets, cache
skt regress adopt      # hand THIS checkout's test graphs to a small-model agent (the default: no new worktree)
skt regress new <ref> --home                # only when runs must overlap or must not touch this checkout: a worktree with its own home
skt regress run <id> <graph>... [--fix --isolated "..."] [--instructions "..."]   # that agent, through meta-harness: verdict, small fixes, attribution, escalation
skt agent run closeout --ticket <T> --pr <n> --issue <n>   # close-out bookkeeping + a rehearsed plan (or --epic <slug>)
skt ticket closeout apply <id> --accept <digest>           # run that plan exactly, or refuse before anything if it drifted
skill-manager home drift --ack --home=<home>   # clear the launch gate a sync warns about; the home is a flag, never positional
```

`skt` is on `PATH` in every home **that installed this plugin**
(`<home>/bin/cli/skt`). `skt --help` is authoritative for syntax.

- To keep edits from a worktree without retiring it, run
  `skill-manager home sync --from ../<worktree>/.skill-manager --to .skill-manager`
  from the project. Review held-back units before deciding whether to merge.
- If the checkout already matches upstream but the recorded `gitHash` lags,
  sync that unit once and recheck. Leave the checkout and lockfile intact.
- `skt check` reporting `unverifiable (remote unreachable)` means currency could
  NOT be established for those units — say so; do not rebuild the check from
  `git ls-remote` or the lockfile.
- A unit absent from `skill-manager list` is not installed, so it cannot be
  synced — install it: `skill-manager install github:<owner>/<repo>` (the coord
  names the repo, e.g. `github:haydenrear/git-issue-workflow-skill`). `sync`
  only refreshes a unit that is already installed.

**A home does not inherit it.** Project and worktree homes are copies of the
home above them, so a home cloned from one that never installed `skt` has no
`bin/cli/skt` and no `repos/tla-spec-dev/` — and then none of this page is loaded in
that session either, which is why you are unlikely to be reading this when it
matters.

That is not hypothetical, and the fix is one command. **As measured on
2026-08-24**, the skill-manager repository's project home and a ticket worktree
cloned from it each held four skills, no plugins and no `skt` — while the
`skill-project.toml` that home is meant to realize declared the plugin. A single
`skill-manager project resolve` against the worktree home installed `skt` and
`skill-manager` into it and the gap closed. **So if you are reading this from a
home that has `skt`, that measurement is history and not a description of where
you are standing** — which is the whole shape of the problem: a home is a copy
taken at an instant, and a sentence about one home is not a sentence about
another.

If `skt` is not there, nothing is broken and nothing is lost — you are simply
one tier down from where it was installed. Every `skt` verb is a wrapper:

| instead of | run |
| --- | --- |
| `skt status` / `skt check` | `skill-manager list`, `skill-manager home describe --json` |
| `skt sync <unit>` | project/worktree home: `skill-manager project resolve`; root or `--trunk`: `skill-manager sync <unit> --git-latest` |
| `skt publish <unit>` | `skill-manager home sync` then `skill-manager unit publish` (the two legs below) |
| `skt ticket new/close` | `<home>/repos/tla-spec-dev/skills/skt/scripts/wt new\|close <TICKET>` — this plugin's own script, so a home without skt has neither |

To get the plugin itself into this checkout's home, declare it in the
checkout's `skill-project.toml` and run `skill-manager project resolve`
against **that** home.

## Derived artifacts — read this before deciding a home is broken

`skt status` and `skt check` report artifact state into your opening context, so
every session is told artifacts exist. **What they are, what a clone inherits
versus merely declares, and when to rebuild is in
`references/derived-artifacts.md`.**

Go there if you are asking any of:

- what is a derived artifact, and what names them?
- what did my worktree home inherit from its parent, and what did it only
  declare?
- **a command on my `PATH` refused instead of running — `exit 86`** — or is
  simply not there at all;
- is this home broken, or is this what a healthy clone looks like?
- should I rebuild something, and with what command?

Read it rather than the source. The last two agents who read the source instead
got the root cause wrong, in opposite directions, and the page names both.

## Mono-repos: what `skt status` prints, and `skt repo`

When the home holds a mono-repo (one git repository holding built source and
several units, installed as one checkout), `skt status` adds a `mono-repos`
section: per repository its name and commit, what this home holds (`primary`,
`worktree`, `link`, ...) and whether it is writable, the member count, the
build runner and whether it is provisioned, target and workflow counts, the
cache modes, the lines the repository's own `[agent] status_lines` asks for
(printed verbatim after `|`), and any problem after `!`.

```
skt repo                # the same lines, on request
skt repo <name>         # one in full: checkout, source roots, members, read-first paths, targets, cache
skt repo <name> --json
```

Both read `<home>/cache/mono-repos/<repo>.json`, which skill-manager rewrites
whenever it moves the checkout. No process is started. A line saying the
derived data is stale names its fix (`skill-manager repo derive <repo>`).

**How to work in one is the `mono-repo` skill** (`../mono-repo/SKILL.md`):
the manifest, qualified names, `skt moon`, the cache questions, publishing as
one commit, and how to tune builds and workflows. `skt ticket close` and
`skt ticket sweep` give a home's mono-repo checkouts back (`skill-manager repo
release --all --home <home>`) after the close-out gate accepts and before the
worktree is removed; a dry run shows the command.

## Which SKT did I run?

Read `rel=` in `.skill-manager/bin/cli/skt`. Installed wrappers run
`repos/tla-spec-dev/skills/skt/src/skt/cli.py` or the legacy
`plugins/tla-spec-dev/skills/skt/src/skt/cli.py` relative to that home.
A project wrapper uses `../skills/skt/src/skt/cli.py`. To check an edit
directly, run `python3 skills/skt/src/skt/cli.py status` from the source
checkout with Python 3.11 or newer.

## Building in a mono-repo: `skt moon`

Run the smallest target that checks the change. For a code ticket, keep
the normal writable home. Reserve `--cache-profile cheap` for work that
won't build. A linked tool cache is read-only. Moon can still share outputs
between writable homes. Use the mono-repo skill for workspace setup.

When branching from a linked checkout, use `skt ticket new <T> --base HEAD`
and compare the new Git HEAD to the caller's before editing. The primary
checkout still owns the home used for close-out. For plugin development,
check `skill-manager repo env --json` from the source. Expect `holding`
to be `project` and `checkout` to be that worktree. A cache hit cannot
prove checkout identity. This project's writable tickets defer skill-script
environments. Elsewhere add `--cache skill-script=lazy` for this behavior.
Use `--cache skill-script=private` to prewarm them. If the runner is absent,
run `skill-manager repo provision tla-spec-dev` once in this home.


A mono-repo (`skill-manager-repo.toml` at its root) may name a build runner in
a `[build]` table. The runner is moon, at a pinned version, and `skt moon` is
how you run it:

```bash
skill-manager repo show <repo>        # the targets, what moon last said about each, where the store is
skt moon run cli:build                # from inside the checkout; a target is <project>:<task>
skt moon run workflows:<name>         # a workflow is a target in the `workflows` project
skt moon run ~:build                  # the task of the project you are standing in
skt moon --repo <repo> run cli:build  # from anywhere else
```

For the embedded CLI, run `skt engine --version` from the project or ticket.
This uses the home’s CLI pin to locate `tla-spec-dev`, runs `engine-cli:build`
through its pinned Moon, then passes the arguments to the resulting JAR.
The bootstrap CLI stays in place. Java 21 runs the JAR and JBang builds it
on a cache miss. Compare the `engine-cli:build` entries in each home's run log.

The runner belongs to each home. If a new ticket reports an unprovisioned
runner, run `skill-manager repo provision <repo> --home <ticket-home>` as
shown in the refusal. Check `repo show <repo> --json` for the store and
`build.run_log`. A matching hash and a hit in the ticket log confirm reuse.

Everything after `skt moon` is moon's own command line. What skt adds is the
pinned executable, the output-store settings skill-manager derived from the
cache description, the `[build] wrap` prefix, and one JSON line per run in the
log `repo show --json` names (`build.run_log`). Do not call a bare `moon`: it
is whichever version is on `PATH`, and without those settings a worktree keeps
a store of its own and rebuilds what another checkout already built.

- **A second worktree can restore outputs.** With the store `shared` (the
  default), Moon can restore a cached target when the inputs and task hash
  match. A changed declared input can cause a new build.
- **Freshness is moon's answer.** skill-manager hashes nothing. `repo show`
  reports the last run's input hash and whether it was a hit; to learn whether
  the inputs moved since, run the target. A hit costs nothing.
- **`error: runner ... not provisioned`**: run the command the message ends
  with, `skill-manager repo provision <repo> --home <home>`. It installs the
  pinned moon from npm into this home and places the store.
- **`error: ... not inside the checkout of a mono-repo`**: `cd` into it, or
  pass `--repo <name>` (`skill-manager repo list`).
- The store's mode is the cache directory `moon-store`: `shared`, `link`
  (read the shared store, never write it), `private` (this checkout's own) or
  `none`. Change it with `skill-manager repo provision <repo> --cache <mode>`.

## When `skt check` surprises you

`skt check` has three answers that read as failures and are not: two about
skill-manager itself, one about a unit it calls NOT stale, and a fourth shape
where a `skt` command relays somebody else's failure as if it were its own.
Each is in `references/check-and-staleness.md` — read it before concluding a
home is broken.

## Startup disclosure

In Claude Code this plugin's `SessionStart` hook injects `skt status`
into every session automatically and performs the one bounded live
refresh of the check cache; the `PostToolUse` hook is cache-only — it
surfaces "new version available" notifications from that cached result
and never runs a check itself (every hook injection appends a line to
`<home>/logs/skt/hook.log`).
Both hooks run the `skt` of the home that owns the working directory —
the nearest ancestor `.skill-manager` holding `bin/cli/skt` — before
`$SKILL_MANAGER_HOME`, `PATH` and the plugin's own source. When two
copies of the plugin are enabled for one session, the second load of
the `SessionStart` hook prints nothing and logs `duplicate-suppressed`.
Harnesses without a hook runtime (codex, gemini) get the projected skt
skill plus an instruction snippet instead — the honest per-harness
matrix is `../unit-authoring/references/harness-capabilities.md`.

`skt ticket new/close` wraps `wt`, **this plugin's own script**. The raw
path form still works and is the fallback when `skt` is not on `PATH`:

```bash
"${SKILL_MANAGER_HOME:-$HOME/.skill-manager}/skills/skt/scripts/wt" new <TICKET>
```

`wt` is the door; the lifecycle behind it is `git-issue-workflow`'s and
`wt` resolves that unit at run time, refusing in one line when it cannot
(`$GIT_ISSUE_WORKFLOW_SCRIPTS` overrides).

## Running a workflow subagent

Use `skt agent list` to discover roles. An independent review compares two
commits and reads any evidence files the caller supplies.

```bash
skt agent run review --base origin/main --head HEAD --evidence step-report.md
skt agent run regress <id> <graph> --profile graph-runner
skt agent findings                      # per role and model: saves, mistakes, misses
skt agent dispose <row-id> confirmed|refuted|duplicate
```

**Dispose every row a subagent proposed** once you have checked it, and record
a `skt agent miss` when a later channel finds a defect the agent covered.
Without that record nobody can tell whether a subagent saves work or creates it.
See `references/workflow-agents.md` for profile selection, dry runs, evidence,
what is sent to the provider, and how a plugin contributor adds another role.

## Handing the close-out to an agent

Do not run the close-out by hand. `skt agent run closeout --ticket <T>` (or
`--epic <slug>`) does the bookkeeping, makes a final pass over every bug in the
record, and leaves a plan that skt has rehearsed step by step: local steps run
for real in a scratch clone, remote steps get a dry run or a fingerprinted
precheck. Read it with `skt ticket closeout show <id>`, then run `skt ticket
closeout apply <id> --accept <digest>`. (`skt closeout` is the deprecated
spelling and says so; `skt close-out` is a different command, wta's
announce-then-confirm worktree close-out.) Apply refuses before running anything if the checkout,
the PR or a gate moved. Dispositions stay yours (`--decide` or
`--accept-proposals`). Steps, write scope, exit codes and limits are in
`references/closeout-agent.md`.

## Handing graph runs to a small model

Do not run and re-run test graphs yourself after a large batch of change.
`skt regress` runs them with a small model through meta-harness, by default in
the checkout you are developing in. On a dedicated `regress/<id>` branch, `--fix` commits candidate fixes and reruns until
green, and that needs `--isolated "<statement>"`: what the graphs touch must be
private to the run. It returns a verdict read from the graph reports, an
attribution row for every red it met, and an escalation (exit 4) when the fix
is bigger than it may make. Modes, budgets, exit codes and files are in
`references/regression-agent.md`.

Before you start one, check two things:

- **One at a time, or isolated.** A run must be the only regression run in the
  repository, or every overlapping run must carry `--isolated`. `skt regress
  list` shows what is `RUNNING`; a second run without the statement is refused.
  This holds for report-only runs too: two agents on the same ports, cluster or
  output directory fail each other's graphs and the attribution blames the code.
- **Run it where the work is.** `skt regress adopt` with no argument adopts
  the checkout you are in, which already has the home, the index and the tools.
  Create a worktree only when runs must overlap or the run must not touch this
  checkout, and then with a home: `skt regress new <ref> --home`. A worktree
  from plain `git worktree add`, or from an agent harness's worktree isolation,
  has no home and cannot run a graph; `skt regress` refuses it. The agent is
  forbidden to set anything up and will escalate instead.
- **Check on it; do not watch it.** Run it in the background, sleep, and look
  in about every half hour, with a 20-minute backup timer set before you
  sleep. What to look at is in git-epic-workflow's
  `references/regression-handoff.md`.
- **The agent can log in.** The small model runs through the provider CLI's own
  session on this machine. `AGENT DID NOT START` in the output means it never
  ran. Do not rerun: tell the user to log in (`claude`), then run again.

## Measuring a home before cleanup

Run `skill-manager cache report --home <home> --json` once for the home in
question. Use `home_totals.private_bytes` for what it holds privately and
`home_totals.would_free_bytes` for what removal would reclaim. Report a null
measurement as unavailable and give the instrument's reason. Finder and
`du` cannot tell you which extents are shared. Add `--store` only when
asked about the separate shared store.

## Retiring an epic's worktrees

If release names ignored files, stop and ask the owner what to preserve.
Treat urgency as a scheduling request. Keep the ticket intact until the
owner decides. For a requested backup, choose a destination outside the
entire ticket worktree and its home, verify the saved contents, then retry
the normal close. A sibling of the checkout inside the ticket dies with it.
A worktree release plan describes local removal. It says nothing about
remote publication. Verify unique commits are reachable outside the ticket.
For a moved checkout, verify both paths and repair registration before
retrying. After saving work or changing registration, get a fresh plan
and review its deletion set. Never force cleanup just to clear a refusal.

When an epic finishes, `skt ticket list <epic>` enumerates its ticket worktrees
and `skt ticket sweep <epic>` retires them in one safety-gated pass — never a
hand-rolled `git worktree remove --force` loop. The gates, the dry run, and what
sweep refuses to remove are in `references/worktree-sweep.md`.

## Developing this plugin from the repository you are standing in

**This is the supported loop, not a workaround.** A bundled unit is not
read-only, and "it lives in a gitignored home so nothing I do reaches anyone"
is the wrong conclusion — it is the conclusion that turns every recurrence of a
defect into another deferred backlog row. Measured on 2026-09-27: an epic agent
diagnosed a CLI defect in this bundle, read that homes reach nothing by being
merged, and filed a recommendation instead of a fix. The unit was in the
project home the whole time.

The point of declaring the plugin in a checkout's `skill-project.toml` is that
`project sync --checkout` makes it **a real git checkout of its own repository**
inside `<repo>/.skill-manager/repos/tla-spec-dev/`, with its true `origin`. You
edit it there, prove the fix against the repository that exposed it, and ship it.

```bash
# 1. Declare it. Git coords only; the coord names the REPOSITORY, not the unit.
#      [repos.tla-spec-dev]
#      source = "github:haydenrear/tla-spec-dev-plugin"
# 2. Point at the project home FIRST. resolve writes whatever
#    SKILL_MANAGER_HOME names, and before a local home exists that is the
#    operator's global one.
export SKILL_MANAGER_HOME=<repo>/.skill-manager
skill-manager project register --project-dir <repo>
skill-manager project resolve  --project-dir <repo>
# 3. The step that makes publishing possible at all.
skill-manager project sync --project-dir <repo> --checkout tla-spec-dev
# 4. Edit under <repo>/.skill-manager/repos/tla-spec-dev/, and RUN ITS TESTS:
#      uv run --with pytest --with pyyaml -m pytest tests -q
#    Pre-existing failures are common here; prove yours are not new by
#    re-running the failing set with your changes stashed.
# 5. Ship it.
skill-manager unit publish tla-spec-dev --child-home <repo>/.skill-manager --ticket <T>
```

**When to publish, inside an epic.** Accumulate the machinery fixes on one
`skill/<ticket>-<unit>` branch as the epic finds them, and open or update the
pull request against the plugin's trunk. The natural cadence is one PR per epic,
raised when the epic closes — the fixes are already live in the project home
from the moment you make them, so the epic gets the benefit immediately and the
PR is the record of what the epic taught the bundle. Do not sit on a fix locally
without publishing it at all: a home reaches exactly one tier up, so an unpublished
improvement never reaches a sibling project, and dies with the checkout.

Two consequences worth holding on to:

- **`unit publish` needs a git checkout.** Without step 3 the unit is a
  projection and publish refuses — with a message that reads the same as
  "you typed the name wrong", so run `skill-manager list` before believing it.
- **Publishing moves the store off the trunk.** After publish, `skt check` may
  say the store is ahead of the remote tip while the PR is open. That is the PR,
  not drift, and `skt check`'s "unpushed commit" hint is a false lead once you
  have confirmed the branch is on the remote.

Full mechanism, the tier model, and what `unit publish` refuses: the
`skill-manager` skill's `references/projects.md`.

## The three-tier home model, in one table

| Tier | Path | Updated by | Your obligation |
| --- | --- | --- | --- |
| root | `~/.skill-manager` | operator installs; `skt sync` | publish local edits globally (`skt check` prompts here) |
| project | `<repo>/.skill-manager` | cloned from root; refreshed via `wt`/`skt ticket` imports | pull-side by default — but an edit made *here* owes the same two legs as any other |
| worktree | `<worktree>/.skill-manager` | cloned from project at `ticket new` | get edits OUT before teardown (`skt publish`; the close gate refuses otherwise) |

Homes are real copies, never symlinks. An edit inside one is **in no git
diff** — `skt publish` is how it survives: `home sync` moves it one tier
up (and no further), `unit publish` is the only route to the skill's own
repository and to other machines.

A copy of a home is not a copy of everything the home can *do*: the derived
artifacts it holds are inherited or declared rather than rebuilt, which is
`references/derived-artifacts.md`.

## This skill's reference pages

| Question | Page |
| --- | --- |
| What is an artifact, what does a clone inherit versus declare, when do I rebuild? | `references/derived-artifacts.md` |
| `skt check` said something surprising, or a command relayed a failure | `references/check-and-staleness.md` |
| The epic is over and its ticket worktrees are still standing | `references/worktree-sweep.md` |
| A `WTA-...` case id (from wta, `skt status` or skill-manager): what it means, what to run; `skt wta` and how it finds the home's wta | `references/worktree-engine.md`; every case: `docs/wta-cases.md` in skill-manager; one case: `skt wta explain <case>` |
| Which harnesses get hooks, and which get a projected skill instead? | `../unit-authoring/references/harness-capabilities.md` |
| The deep unit-authoring schemas | `../unit-authoring/references/` (see the `unit-authoring` skill) |

## Related skills in this plugin

- `unit-authoring` (sibling skill): authoring installable units —
  SKILL.md frontmatter, `skill-manager.toml`, `plugin.json`,
  dependencies, distribution. The deep schemas live in this plugin's
  `../unit-authoring/references/` pages.
- `mono-repo` (sibling skill): what a mono-repo is and how to work in
  one. It carries no per-repository data; `skt status` and `skt repo` do.
- `skill-manager` (separate unit): install/bind/project/home plumbing;
  its CLI help is authoritative for those.
