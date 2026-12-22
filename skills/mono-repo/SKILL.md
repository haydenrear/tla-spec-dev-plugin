---
name: mono-repo
description: >-
  How to work in a skill-manager mono-repo: one git repository holding built
  source and several units, installed as one checkout. Use when `skt status`
  prints a `mono-repos` section, when a repository holds
  `skill-manager-repo.toml`, or when deciding whether to make one. Covers the
  manifest, qualified names, finding sources, builds and workflows through
  `skt moon`, the cache description, publishing as one commit, and tuning the
  environment. Trigger on "mono-repo", "skill-manager-repo.toml", "skt moon",
  "repo show", "add a workflow", "why did this rebuild", "share the build
  cache", "configure Moon", "set up Moon", "cheap builds", "ignored files block release".
---

If ignored or untracked files block release, leave them in place. Ask the owner
where to preserve them before moving anything or retrying release.

# mono-repo

**Already configured?** Use `skt repo <name>` for targets, then run just
`skt moon run <project>:<task>`. Avoid forced rebuilds and workspace-wide
runs for a single change. Each home logs its own runs. Matching task hashes
let homes reuse an output. Check source currency separately with `skt check`.
Moon sees declared inputs, which can be identical in two stale checkouts.
For a new ticket use `skt ticket new <T>` with the default writable home
if you will build. The cheap profile links caches for read-only work.

**Configuring Moon?** Preserve the existing repo and task definitions.
Pin the supported version in `skill-manager-repo.toml`.

```toml
[build]
runner = "moon"
version = "2.6.8"
```

Register each project directory in `.moon/workspace.yml`. For example,

```yaml
projects:
  cli: cli
experiments:
  casOutputsCache: true
cache:
  unstable_sharedWorktreeCache: true
```

Declare precise inputs and restorable outputs in each project's `moon.yml`.
Provision only if the runner is missing. A project and ticket can share
builds even when the root has never run the target.

A **mono-repo** is one git repository that holds built source and several
units (skills, plugins, doc-repos, harnesses). Installing it gives a home
**one checkout**. Each member unit is loaded from inside that checkout;
nothing is copied, and a member never versions, pins, syncs or leaves apart
from the repository. Think of it as one level above a plugin: a plugin
qualifies its skills, a mono-repo qualifies its units, under the same rules.

It is also your working environment. The builds, the workflows and the cache
settings are files in the repository, and you are expected to tune them.

**This skill holds no facts about any particular repository.** Those are in
two places, both free to read:

| what | where |
| --- | --- |
| a few lines per repository | the `mono-repos` section of `skt status` (printed at session start) |
| everything about one | `skt repo <name>` (`--json` for the whole document) |

Both read a file skill-manager rewrites every time it moves the checkout:
`<home>/cache/mono-repos/<repo>.json`. Read it directly if you want. It is the
`skill-manager repo show <repo> --json` document: checkout path and commit,
source roots, members, build targets, cache modes, and the repository's own
`[agent]` advice. If a line says the derived data is stale, run the command it
names (`skill-manager repo derive <repo>`); `repo show` is always live.

## When to make one

Make a mono-repo when units and the code they are about change together: a
CLI and the skill that teaches it, a plugin and the service it drives. One
edit across them is then one commit and one review. Keep a unit in its own
repository when it is used by projects that do not want the rest.

To make one, add `skill-manager-repo.toml` to the repository root, commit, and
`skill-manager install <git source>`. `examples/hello-mono-repo` in the
skill-manager repository is a complete one.

## The manifest: `skill-manager-repo.toml`

```toml
[repo]
name = "acme"                      # first half of every qualified name
version = "0.1.0"                  # the repository has ONE version
members = ["skills/*", "plugins/*", "tools/one-unit"]

[[source]]                         # built source: where the code lives
path = "cli"
language = "python"

[build]                            # the build runner, pinned
runner = "moon"
version = "2.6.8"

[agent]                            # what a session is told (see "Tune")
summary = "One line."
status_lines = ["build: skt moon run cli:build"]
```

`members` is the membership. Each entry is a path or a **one-level glob**
(`dir/*`); a matched directory is a member when it holds a unit manifest.
**Nothing searches the tree**: a `SKILL.md` under `fixtures/` or `examples/`
is not a member unless an entry lists it. To add a unit, create its directory
under a listed glob (or list its path), commit, and `skill-manager sync
<repo>`.

## Names

- `<repo>/<unit>` is a member: `acme/release-notes`.
- `<repo>/<plugin>:<skill>` is a skill inside a member plugin.
- A **bare** name works when exactly one installed unit has it. When several
  do, the command is refused and lists them: use the qualified name.

**The flat-name rule.** Some places have flat names (an agent's skills
directory, the plugin marketplace). When two installed units share a bare
name, the one installed first keeps it and is projected to agents; the other
is installed, addressable by its qualified name, and not projected. `skt
status` names such members ("no flat name"), and the derived data marks each
member `holds_flat_name`.

`sync`, `upgrade`, `uninstall` of a **member** are refused, naming the
repository: act on the repository.

## Where the sources are

Do not search. Ask:

```
skt repo <name>                 # checkout, source roots, members, read-first paths
skt repo <name> --json          # the same, as the derived document
skill-manager repo show <name>  # live, when you doubt the file
```

- `checkout.path` is the working tree; `checkout.writable` is false when this
  home only links its parent's checkout.
- `source_roots[]` are the `[[source]]` paths, absolute.
- `members[]` have `path`, `kind`, and for a plugin its `skills[]`.
- `agent.entry_points[]` are the files the repository says to read first, and
  `agent.notes` a markdown file with more.

Which checkout you have depends on the home (`holding`):

| holding | what this home has | edits |
| --- | --- | --- |
| `project` | the project IS the mono-repo; the checkout is the project tree | yours |
| `primary` | the one primary clone, in the root home | yours |
| `worktree` | a git worktree of the primary, in a child home (the default) | yours, on a branch named for the home |
| `clone` | a private full clone | yours |
| `link` | nothing; it reads its parent's checkout | **read-only** |

A `link` home that needs to edit gets a checkout of its own with the two
commands its refusal prints: `skill-manager cache set repos shared --home
<home>`, then `skill-manager cache apply --home <home>`. The home then holds a
`worktree`; nothing is deleted.

## Builds and workflows: `skt moon`

Builds go through [moon](https://moonrepo.dev), pinned by `[build]`. Projects
and tasks are moon's own files: `.moon/workspace.yml` lists projects, and each
project has a `moon.yml` with its tasks. A **target** is `<project>:<task>`.

```
skt moon run cli:build           # run a target (from anywhere inside the checkout)
skt moon run ~:build             # the task of the project you are standing in
skt moon run workflows:smoke     # a workflow: a task of the project named `workflows`
skt moon query tasks             # every target, as moon lists them
skt moon --repo acme run cli:build   # from outside the checkout
```

`skt moon` passes everything to the pinned moon and adds the pin, the cache
environment and the run log. Never call a bare `moon`: it may be another
version and it skips the shared store. If `skt moon` says the runner is not
provisioned, run the command it prints (`skill-manager repo provision
<repo>`), once per home.

**A workflow is a moon task.** There is no other registry. "I should have a
workflow for that" means: add a task to `workflows/moon.yml`, run it with
`skt moon run workflows:<name>`.

**Freshness is the runner's answer.** moon hashes a task's declared `inputs`;
if it has seen the hash it restores the `outputs` from its store and does not
run the command. There is no "is this stale" query: run the target, which
costs milliseconds when nothing moved. A target's state is `never-run`,
`passed` or `failed`, never "current".

**The run log.** Every run through `skt moon` appends one JSON line to
`<home>/logs/repo-build/<repo>.jsonl`: the commit, the arguments, and per
target the runner's hash, `cache: hit|miss` and the duration. To answer "why
did this rebuild", compare the `hash` of two lines: a different hash means an
input changed; the same hash with `miss` means the store did not hold it.

## The three cache questions

1. **What does this home say it wants?** `skill-manager cache describe`. The
   description is layered (creation, home, project, mono-repo, unit, default)
   and prints which layer decided each class. For a mono-repo the two that
   matter are `repos` (how a child home holds the checkout: `shared` = git
   worktree, `link`, `private`, `none`) and the directory `moon-store` (the
   runner's output store: `shared` means every checkout of the repository
   restores what any of them built).
2. **Is the home shaped that way?** `skill-manager cache apply --dry-run`,
   then without `--dry-run`. `skt status` says when the description and the
   applied shape differ.
3. **What does it cost?** Run `skill-manager cache report --home <home> --json`.
   Use `home_totals.private_bytes` and `home_totals.would_free_bytes` for private
   and reclaimable space. If the instrument cannot measure them, say so.
   Apparent file sizes cannot answer either question.

**Profiles for worktrees.** `skt ticket new <id> --cache-profile cheap` makes
a worktree home whose cache classes link to the project home's: it costs
almost nothing and builds nothing. `full` (the default) makes every class the
new home's own, and **also builds nothing at creation**: the home holds the
units and the package managers, and each tool's entry point is a cold shim
that exits 86 and prints the `skill-manager build <id>` line which builds it.
Run `skt build --stale` (or the printed line) when the tool is needed; running
the tool does not build it. Change one class later with `skill-manager cache
set <class> <mode>`, then `cache apply`.

## Sync, publish, close-out

```
skill-manager sync <repo>                       # fetch, move the ONE checkout, restate members
skill-manager repo publish <repo> --ticket <id> --dry-run   # the exact paths of the one commit
skill-manager repo publish <repo> --ticket <id>             # commit, push, open the PR
```

- **Sync moves the repository whole.** Members added upstream appear, members
  removed upstream are unprojected, in the same step.
- **Publish is one commit.** It stages by path: the manifest, each
  `[[source]]` path and each member path. A changed file anywhere else is
  left uncommitted and listed; add it with `--path <rel>`. Always look at
  `--dry-run` first.
- **Between homes it is git.** A child home's worktree starts detached; your
  first commit goes on a branch named for the home. `skill-manager home sync
  --from <child> --to <parent>` merges that branch into the parent's checkout.
- **Close-out custody.** `skill-manager home close-out` refuses while the
  checkout holds uncommitted edits or commits its parent lacks. *Pushed is not
  merged*: the remedy is the `home sync` above.
- **Ignored files blocking release.** Stop and ask the owner what to keep.
  A merged ticket can still contain the only copy of these files. If asked
  to save them, verify a backup outside the entire ticket worktree and home
  before retrying release. Moving them out of the checkout into the ticket
  still leaves them in the deletion path. Never infer permission to discard.
- **Before deleting a project home**, review each managed repository with
  `skill-manager repo release <name> --home <home> --dry-run`. Confirm only
  the reviewed plan for that name. For tickets, use `skt ticket close`.
  See the [migration and Moon smoke test](../skill-manager/references/migrate-to-moon.md).

## Tune the environment

The repository is yours to shape. Each of these is an edit to a tracked file,
published like any other change.

| you want | do |
| --- | --- |
| a new build step | add a task to `<project>/moon.yml` with `command`, `inputs`, `outputs`; run `skt moon run <project>:<task>` |
| a step to stop re-running needlessly | narrow its `inputs` to the files it really reads; make sure everything it writes is in `outputs` |
| a step to re-run when it should | add the missing file or env var to `inputs` |
| a repeatable procedure | a task in `workflows/moon.yml` (give it `deps` on the builds it needs) |
| a new buildable directory | add it to `projects` in `.moon/workspace.yml`, give it a `moon.yml`, and a `[[source]]` entry in the manifest |
| a generated directory kept out of worktree copies | `[[cache.dir]] name = "x" path = "x/build"` in the manifest |
| worktrees to share built outputs | leave `moon-store` at `shared` (the default); `skill-manager repo provision <repo> --fix` writes the two workspace settings a bare `moon` needs |
| cheaper ticket worktrees | `[cache] use = "cheap"` in `skill-project.toml`, or `--cache-profile cheap` per ticket |
| the next session to know something | `[agent] status_lines` (at most 5 lines of 160 characters, printed verbatim by `skt status`), `entry_points`, or a `notes` markdown file |

A minimal task:

```yaml
# cli/moon.yml
tasks:
  build:
    command: 'sh build.sh'
    inputs: ['src/**/*', 'build.sh']
    outputs: ['build']
```

Then run the target twice: the second run must be a cache hit. If it is not,
an output is being written inside the `inputs`.

## What is not here

- **No sub-repositories**: members are directories of the one repository.
- **No per-repository generated skill.** This skill is the how-to; the derived
  data file is the facts.
- **No extra hooks.** A mono-repo adds lines to the report the existing
  session-start hook already prints, and nothing else.
- **No per-member version, pin or sync**, and no `repo run` or workflow table.

Reference: `docs/mono-repo.md` and `docs/cache-description.md` in the
skill-manager repository hold every field and exit code.
