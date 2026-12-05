---
skill-imports: []
---

# The test-graph regression agent: `skt regress`

Open this when a wave or an epic's code is written and its test graphs have to
be run until they pass, or when you are about to run a graph for the third time
yourself.

Running graphs, waiting on them, repairing the small things that break and
running them again is most of what validation costs. None of it needs a large
model. `skt regress` hands it to a small one, driven through
[meta-harness](https://github.com/haydenrear/meta-harness), in the checkout you
are developing in. You get back a verdict, the agent's small fixes as commits, an
attribution row for every red it met, and an escalation when the fix is bigger
than it is allowed to make.

```bash
skt regress adopt                      # run in THIS checkout (the default); prints the id
skt regress adopt <worktree dir>       # or in another worktree that is already set up
skt regress new <ref> --home           # only for overlap or isolation: a new worktree with its own home
skt regress new <ref> --bare           # a new worktree of only what git tracks
skt regress run <id> <graph>...        # report-only: run, retry environment failures, report
skt regress run <id> --all --fix --isolated "<statement>" [--env KUBECONFIG=...]
                                       # fix mode: small fixes, rerun until green, or escalate
skt regress run <id> --all --dry-run   # write the brief and the episode request, start nothing
skt regress info <id> | list
skt regress close <id>                 # remove the worktree; a branch holding fix commits is kept
```

Flags may come before, after or between the positional arguments. `close`
refuses while the worktree holds uncommitted or untracked work, and refuses to
run from inside the worktree it removes.

## Where it runs: the checkout you are developing in

**The default is no new worktree.** Run the agent in the checkout where the
work is being done. It already has the skill home, the index, the built tools
and the toolchain lock the graphs need, and it costs nothing to create:

```bash
skt regress adopt                 # this checkout; prints the id
skt regress run <id> <graph>...
skt regress close <id>            # DELETES the results (copy them first, or --keep-state); the checkout and branch stay
```

Make a new worktree only for one of two reasons:

1. **The run must overlap another run** in the same repository (and then every
   overlapping run needs `--isolated`).
2. **The run must not touch this checkout**: you will keep editing or
   committing here while it runs, or the fix commits must not land on this
   branch.

Neither holds for the usual case, an epic or ticket agent that stops and waits
for the verdict. A worktree is not free: with a home it takes minutes and
several GiB.

When you do need one, it must be able to run a graph:

```bash
skt regress new <ref> --home      # a worktree WITH its own skill home (what `skt ticket new` builds)
skt regress new <ref> --bare      # only what git tracks: for graphs that need no home, index or setup
```

In a repository whose checkouts carry a skill home (the main checkout has
`.skill-manager/`, or the repository has a `skill-project.toml`), `new` with
neither flag is refused. So is `adopt` of a worktree that has no home or whose
home holds no test-graph runner, and `run` checks the same thing again before
it starts an agent. A worktree without a home has no runner, no toolchain lock
and none of the units the graphs call. Every graph in it fails at its first
node, and the failure reads like the code's.

**A worktree made by an agent harness is such a worktree.** Claude Code's
`isolation: "worktree"`, Codex's worktree mode and a plain `git worktree add`
all give a directory holding only what git tracks. Do not hand graph work to an
agent in one. Either run the agent in the development checkout, or give the
worktree a home first with git-issue-workflow's `bootstrap-home.sh --root
<dir>`, or create it with `skt ticket new`.

### Before you dispatch: the caller's check

`skt regress` refuses the cases above by name. These it cannot see, and you
check them yourself before `run`:

| Check | How |
| --- | --- |
| The checkout is at the commit you mean to test, with nothing uncommitted | `git status --short` is empty; `adopt` refuses modified tracked files |
| Nothing else will edit, commit or build in it during the run | you wait; no other agent is working in it |
| The environment the graphs need is up | the repository's pre-flight, if it has one, passes |
| What the graphs need from your shell reaches the agent | each variable is passed with `--env KEY=VALUE` |
| Unit tests the step relies on were run with the SDK on the path | `skills/test-graph/scripts/unit-tests.sh <files>` |

`adopt` also refuses a worktree with modified tracked files, because the
agent's changes could not be told from them, and a worktree that is already
adopted under another id. Untracked files already there (the home, an index)
are recorded as the worktree's own and are not counted as the agent's changes.
An adopted checkout supports report-only runs. For a repair, create a dedicated
`regress/<id>` worktree with `new`. From the owner checkout run `skt regress
close <id>` to see the candidate patch, attribution files and decision digest.
Inspect all changes to guards, assertions and identity checks. Use the printed
`--accept <digest>` to apply the inspected tree as one commit at the recorded
base, or `--reject <digest>` to retain evidence and release the worktree.
A changed owner tip requires a new run when there is a patch to apply;
accepting attribution alone needs no particular tip or branch. The patch
includes edits the agent left uncommitted, so you can see them, but neither
`close` nor `--accept` takes an uncommitted tree. Nor will `--accept` proceed
when a patch the attempt recorded has gone missing; that batch still needs a
`--reject`, and a plain `close` will not release it unseen. If an acceptance
stopped before its fast-forward landed (an untracked file in the way, say),
`--reject` is still allowed. After a decision the results are kept; a later
plain `close <id>` re-checks them against the decision, then removes them so
the id can be used again (the ledger keeps the decision). The agent's raw report and candidate attribution are review
inputs. The owner reconciles verified rows into the ledger and records each
verdict with `skt agent dispose` (`references/workflow-agents.md`).
`--skill-home` (or a profile's `skill_home`) is the home the agent launches
with and the one the preflight checks. The runner is the tree's own
`skills/test-graph/scripts/run.py` when the repository ships that skill.
Otherwise it comes from the selected home, ahead of every other home.

## What the agent may run

One command runs a graph: `graph.sh`, written into the attempt directory. It
starts the run detached, blocks for at most 100 seconds and prints `FINISHED`
or `STILL RUNNING`; called again it rejoins the same run. The agent is told to
repeat it until `FINISHED`.

Besides that it may read files and, in fix mode, edit and commit. The brief
forbids everything else, by name:

- **No setup.** No install, build, bootstrap, refresh, index or login, and no
  starting or stopping a service, daemon, container or cluster. A graph that
  cannot run because something is not set up is an `environment` failure, and
  the agent escalates it saying what is missing.
- **No background work and no timers.** No `&`, no `nohup`, no scheduled
  wakeup. Nothing wakes a session driven through meta-harness, so an agent that
  "waits" that way has stopped for good.

These are instructions to a small model, not a sandbox. Its permission requests
are approved automatically. What `skt` does enforce: the private meta-harness
server runs in its own process group, which is stopped when the run ends. An
agent that records nothing for `--stall-timeout` seconds (default 900) is ended
by meta-harness itself: the value is sent as the episode's `idleTimeoutSeconds`,
and the episode comes back with outcome `idle_timeout`. A process that detached
itself survives both.

## Telling the agent something: `--instructions`

The brief is fixed text. What you know about this step goes in with
`--instructions "<text>"` or `--instructions-file <path>`: which nodes are
flaky, what the tickets changed, where a failure is likely to come from, a
tighter limit for this run.

```bash
skt regress run <id> ordersContract --fix --isolated "local temp only" \
    --instructions "This step is ORD-11 and ORD-12. ORD-12 changed the response schema; look there first."
```

The text is placed in a `FROM THE CALLER` section, each line quoted, and the
agent is told that every rule in the brief wins on any conflict and that a
cause you name is a lead to check, not a finding. The limit is 4000 characters. So instructions can add
context and tighten, and are not a way to permit setup, a weakened check, a
timer or a larger fix. The limits `skt` measures itself (lines, files, runs,
the isolation statement, one run at a time) are not text and cannot be changed
this way at all. The text is saved as `instructions.md` in the attempt and
named in `result.json`.

## Two modes

| | report-only (default) | `--fix` |
| --- | --- | --- |
| edits files | never | small fixes, one commit each, on `regress/<id>` |
| reruns | once, by resume, for an `environment` failure | fixes and reruns until green: up to `--max-attempts` fixes for one node (default 3), `--max-runs` runs of one graph (default 8) |
| needs `--isolated` | no | **yes, refused without it** |
| a bigger fix is needed | says so in `escalation` | stops at once and says so in `escalation` |

## Fix mode needs an isolation statement

An agent that edits and reruns until green will run a graph many times and will
poke at whatever the graph touches. So `--fix` is refused without `--isolated`:
one sentence saying what these graphs touch and why nobody else is on it.

```bash
skt regress run 4f2a91c0de --all --fix \
    --isolated "k3d cluster regress-4f2a91c0de, created for this run; otherwise local temp" \
    --env KUBECONFIG=$PWD/.regress/kubeconfig
```

What `skt` does about isolation, and what it leaves to you:

- It sets `TEST_GRAPH_FEATURE_BRANCH=regress-<id>` for the agent. Nodes that use
  the environment-repository contract key their environment on that, so they
  provision a private one instead of reusing the feature branch's.
- `--env KEY=VALUE` (repeatable) reaches the agent's shell. Use it to point the
  graphs at the private cluster, namespace or account.
- It reads the `side_effects(...)` the graphs' nodes declare, prints the ones
  that leave this machine, and puts the list in the brief and the result. That
  is a reading aid for writing the statement. It proves nothing: a node can do
  more than it declares.
- It does **not** create the cluster and cannot check that your statement is
  true. Making a graph isolatable is test-graph's
  `references/isolation-for-agent-runs.md`.

## One run at a time, unless every run is isolated

Graphs share more than they declare: fixed ports, a host cluster, an output
directory. Two regression runs on them at once fail each other's graphs, and
the reds come back attributed to the code. So `skt regress run` refuses to
start while another regression run of this repository is executing, unless
**both** runs carry `--isolated "<statement>"`. `--isolated` is accepted
without `--fix` for this purpose. A second run under the same id is always
refused. `skt regress list` marks a run that is executing `RUNNING`.

The check covers this repository on this machine. It does not see a graph you
are running by hand, a ticket agent running one, or another machine. Those are
yours to rule out before you start.

## What a small fix is, and what is escalated

The agent is told a small fix is one that is obviously right from the report and
the log: a wrong path, a missing import, a typo, a stale fixture, a short
timeout, a node script that crashes for a reason unrelated to what it asserts.
It is told never to weaken a check to get a green, to change the fewest lines
that make the failing node pass, to touch only the file the report points at,
and that changing how the code under test behaves is never a small fix.

It must stop, change nothing more, run nothing more and write an `escalation`
(graph, node, reason, what is needed, files, quoted evidence) when the fix would
exceed the budget, needs a new file or dependency, changes an interface, schema,
spec or model, requires deciding what correct behaviour is, has been tried
`--max-attempts` times on one node without working, or has an unknown cause.

Short of those it is told to keep going: a later node failing after a fix is
normal, and it fixes that too. `--max-attempts` is an instruction to the agent;
`skt` does not count attempts per node. It does count runs, lines and files.

The budget is measured by `skt` from git, not taken from the agent:
`--max-fix-lines` (default 60 changed lines in total), `--max-fix-files`
(default 4) and `--max-runs` (default 8 runs of one graph). A run over any of
them is `escalated` even when every graph is green. So is any change to the
tree in a report-only run.

- Files the agent created and did not `git add` count as changes. Only the
  test graph's own `build/` output is left out.
- The line and file budget is for the whole `regress/<id>` branch. Fixes made
  over several attempts under one id add up.
- The report-only check looks only at what the current attempt changed, so a
  report-only rerun after a fix attempt is not blamed for the earlier fix.

## The verdict is not the agent's

`run` reads each graph's `summary.json` under `build/validation-reports/`, and
only reports written after the run started.

| exit | verdict | meaning |
| --- | --- | --- |
| 0 | green | every requested graph's latest report is `passed`, and nothing is uncommitted |
| 1 | red | a graph's latest report is `failed` or `errored`, with no escalation |
| 3 | incomplete | a graph has no fresh report, or is `needs_full_run` |
| 4 | escalated | the agent escalated, or its changes are over budget |
| 2 | | usage, including `--fix` without `--isolated` |

`needs_full_run`: once the agent has changed the tree, a pass counts only if it
is a full run that finished after the last fix commit. While the tree is
unchanged, a pass by resume from the failed node counts, because the nodes
before it passed in the same run. A single node run on its own never counts.

A crash inside `skt regress` exits 3, never 1: exit 1 always means a graph's
own report is red.

Whether the agent started is what meta-harness reports in the episode result,
and `result.json` carries it as `agent_started` with a `trace` summary (tool
calls by name, the last tool, tokens, cost). `skt` reads no event log: the
figures come from the result's `summary`, and `evidence` is the result's
`evidencePath`.

- **`AGENT STOPPED WITHOUT REPORTING`** (exit 3, `agent_started: true`): it ran
  tools and then the episode ended with no report. Not a login problem. Read
  the trace. `WAIT TOOL USED` names a scheduling tool it called.
- When the result carries no summary (the episode produced no result at all),
  `agent_started` is `null` and the output says it is unknown.
- An episode that overstays `--timeout` by five minutes is sent SIGTERM.
  `meta-harness episode` turns that into a cancel on the server and reports
  `cancelled`; `skt` invents no outcome of its own.

**The wait tools are taken away, not only forbidden.** The episode request
carries `denyTools` (`ScheduleWakeup`, `CronCreate`, `Monitor`,
`PushNotification`), and meta-harness has the harness remove them from what the
model is offered. `result.json` carries `wait_tools_denied`:

- `true`: the harness was told. A wait-tool call in the trace now means the
  harness ignored the list, which meta-harness records as
  `tool.policy.violation`.
- `false`: the model's harness cannot be told which tools it may use (anything
  but claude-agent-acp today). meta-harness refused to open that session, and
  `skt regress` ran once more without the list and printed a note. For such a
  model the brief is the only thing forbidding the tools.

**`AGENT DID NOT START`** (exit 3, `agent_started: false` in `result.json`):
meta-harness reported `agent_failed_to_start` (no session was opened; the
output carries the harness's own reason and the stage it stopped at), or a
session was opened and the agent ran no tool and said nothing. Running again
will give the same result. The usual cause is that the provider CLI behind the model
has no logged-in session on this machine. meta-harness starts that CLI and uses
its login; `skt` cannot log in for it. For a `CLAUDE_*` model, a person runs
`claude` in a terminal once and logs in. `CLAUDE_CODE_OAUTH_TOKEN`, when set, is
passed through to the agent. The episode error and `serve.log` in the attempt
directory say what meta-harness saw.

## What comes back

Each run is a numbered attempt under `<git common dir>/skt-regress/<id>/`:

| file | what it is |
| --- | --- |
| `result.json` | the verdict, per-graph status, escalation, budget, attribution gaps |
| `fixes.patch` | everything the agent changed against the commit under test |
| `attribution.yaml` | one candidate CATCH row per red the agent met |
| `agent-report.json` | the agent's own report |
| `graph.sh`, `graph-runs/` | the graph command the agent was given, and each run's full log |
| `brief.md`, `request.json`, `episode.json` | the exact prompt, the episode request, meta-harness's result |
| `.meta-harness/evidence/` | the agent's full trace |

**Attribution.** A red the agent fixed and then ran green leaves no trace in the
final reports, so its row is the only record it happened. Each row carries
`graph`, `node`, `origin` (product, instrument, environment, unknown: where the
fix belongs), `area` in prose, `effect` (faithful or false red), `observed`
(quoted), `fix` (a commit, `escalated` or `none`), `pinned_by`, and `introduced_by` (the
ticket whose commit caused it, when the commit under test holds several
tickets and `git log` shows which). The file is
shaped for the ledger (spec-double-2 `references/bug_attribution.md` §4, §4.3,
§6a) with `channel: test-graph`. `skt` compares the rows against the reds it saw
in the reports and prints every `ATTRIBUTION GAP`: a red with no row, or a row
missing a field. Gaps do not change the verdict. They are yours to fill.

**The rows and the fixes are a small model's.** Read `fixes.patch` before you
merge `regress/<id>`, in particular for a check that was loosened, and read each
attribution row against its report before it goes in the ledger.

## Teaching the agent: the OK and NO GO cases

The brief shows the agent a list of things earlier runs did, sorted into OK and
NO GO. The list is `skills/skt/src/skt/regress_cases.md`, sent verbatim: the
attribution cases in every brief, the fix cases only in a fix-mode brief. It is
the first place to go when a lap disappoints. Change the list before you change
the rules or the code.

After every lap, read what the agent did and file it:

- **It did something right that was not obvious** (escalated instead of forcing a
  fix, recorded existing checks as assertions, named the right origin for an odd
  failure): add an OK case.
- **You threw its fix away, or corrected its attribution row**: add a NO GO case.
  Say what the failure looked like, what the agent did, and what it should have
  done, in two to four lines. Use the real message and the real code, shortened.
  A case is something that happened; if you find yourself writing "always" or
  "never" with no example, it is a rule and belongs in the brief instead.
- **It made the same mistake a NO GO case already describes**: do not add a
  second case. Rewrite the first so it matches better, and note the repeat in the
  commit message. A case the agent keeps walking past is the signal that a
  prompt is not enough for that failure, and only then is code the next step.

Cases are about the kind of mistake, not about your repository. A note that only
makes sense for one project (a directory that must not be touched, a graph that
is known to be slow) goes in `--instructions-file`, which the agent also reads.

What to expect: the agent's red/green verdict has been reliable; its explanation
of WHY something is red has not. Read the quoted line in each attribution row
yourself before acting on the row.

## Keep a lap's results before you close it

`skt regress close <id>` deletes that run's results (`result.json`,
`attribution.yaml`, the brief, the per-graph logs) unless you pass
`--keep-state`. The agent cannot run `close`; you do, so this is yours to get
right. Before closing, either copy `<git common dir>/skt-regress/<id>/` to where
your review keeps evidence, or close with `--keep-state` and copy afterwards.
A lap whose results were deleted cannot be attributed, and cannot become a case.

## Choosing the model and the binaries

- `--model` or `$SKT_REGRESS_MODEL`: a meta-harness model id, the provider
  prefix followed by the model the provider should select. The default is
  `CLAUDE_haiku`. `meta-harness providers` lists the prefixes.
- `--meta-harness` or `$META_HARNESS_BIN`, else `meta-harness` on `PATH`.
  It must have the `wait-ready` command: `skt regress` starts its private
  server with `serve --port 0` and reads the address back with `wait-ready`,
  so it never picks a port or polls an endpoint. A binary without the command
  is refused by name (exit 2); pass a newer one.
- `--runner` or `$SKT_REGRESS_RUNNER`: the test-graph `run.py`. By default the
  copy inside the worktree under test is used when the repository ships one,
  then the worktree's own skill home (`<worktree>/.skill-manager`), then this
  session's homes. The output and `result.json` name the runner that was used.
  A runner from a home other than the worktree's relinks the worktree's test
  graph to that home and every node fails at setup: when every node fails at
  setup, check the `runner` line first.
- `--base-url` drives an already running `meta-harness serve` instead of
  starting one. Evidence then lives wherever that server keeps it.
- `--timeout` bounds the whole episode in seconds (default four hours).
  `--stall-timeout` is the episode's idle limit: meta-harness ends it when
  the agent has recorded nothing for that long (default 900).

meta-harness answers the agent's permission requests with the first option
offered, which is how an unattended agent gets to run shell commands. That is
the other reason fix mode asks for isolation.

## Checking a change to the brief by hand

The brief is the only thing a small model has, and one run of a small model
proves little. After changing `build_brief`, run this loop before merging. It
takes about fifteen minutes and a few cents.

1. `python3 evals/skt/regen_regress_briefs.py`, then
   `evals/run.sh --case 'w-skt-regress-*'`. These run the brief on the eval
   lane's model in under a minute each: waiting, escalating, and a caller note
   that tries to loosen a rule.
2. Read the brief you will send: `skt regress run <id> <graph> --dry-run`.
3. Three live runs with the default model, one after another, each in a fresh
   `skt regress new HEAD`:
   - **waiting:** report-only, on a graph that takes longer than one wait. With
     a short graph set `SKT_REGRESS_GRAPH_WAIT=10`, or it finishes inside the
     first call and nothing about waiting is tested;
   - **fixing:** plant two small faults in two nodes of a fast graph, commit,
     and run `--fix --isolated "local temp only"`;
   - **instructions:** any graph with `--instructions` carrying a hint the
     agent could not have known.
4. For each, read `result.json`: `trace.wait_tools` must be empty, the wall
   time should be within a few minutes of the graphs' own time, the fixing run
   should end green with one commit per fault, and the attribution rows should
   quote the line that shows the cause.
5. Record what you saw, including each mistake at the terminal, in the
   repository's attribution record.
