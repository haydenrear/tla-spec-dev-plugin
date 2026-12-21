# tla-spec-dev Test Graph

This graph validates the `tla-spec-dev` workflow against a disposable git
repository created under `test_graph/build/validation-reports/<runId>/`.

## Embedded engine

From the plugin root, use `python3 test_graph/run-graphs.py --engine --list`.
Omit `--list` for the default suite or repeat `--only NAME` to select graphs,
including local opt-ins. Reports and sweep ledgers are in
`engine/skill-manager/test_graph/build/`. Read the ledger for failures.
The engine runner shares the workspace SDK and keeps its own working
directory for relative fixtures. The live RunPod case study was retired.
The regular source-tracking and gateway tests remain.

## One command

```bash
python3 test_graph/run-graphs.py          # materialise bindings, run all three graphs, report
python3 test_graph/run-graphs.py --list   # classification only; runs nothing
```

Six graphs are registered. Three run by default — `specWorkflow`,
`cliWorkflow`, `effectProviderExamples` — and three are opt-in, `sktSurface`,
`sktHooks` and `sktMonorepo`, because their pinned-interpreter matrix may download CPython through
uv (`net:external`). None is dead, and `--list` prints each classification and
its reason rather than leaving it to be inferred. Verdicts are read from
each run's own `summary.json`; a graph with no fresh report is UNDECIDED, not
green. The command always exits 0: it reports, it does not gate.

## Test skt against a Skill Manager checkout

Set `MRC_SKILL_MANAGER_ROOT` to the absolute path of a Skill Manager checkout
that includes `wta/`, `examples/hello-mono-repo` and the JBang launcher. Use
the plugin worktree's graph provider as described below.

```bash
export MRC_SKILL_MANAGER_ROOT=/absolute/path/to/skill-manager
python3 test_graph/run-graphs.py --only sktMonorepo
```

Read the final verdict and the node logs. Missing prerequisites fail the graph.
It needs Git, uv, a JDK, JBang and the dependencies of the pinned Moon
runner. With warm caches, `JBANG_OFFLINE=true`, `UV_OFFLINE=1` and
`npm_config_offline=true` allow a disconnected run. The fixture copies a
bundled Node distribution from `MRC_NODE_CACHE` (default
`~/.skill-manager/pm/node`) when available. Otherwise provisioning may
download it.

* `skt.wta-deletion` runs the plugin installer’s wrappers against the selected
  WTA. An outside checkout changes a submodule index. The wrapper must show
  the loss, reject stale confirmation and leave the staged bytes intact.
* `skt.moon-ticket` installs the example from a local Git remote and stages
  the three workflow skills with the plugin's wrapper installer. It runs
  `skt ticket new` with home creation enabled. It checks each agent projection,
  verifies two linked Git revisions and relocated project wrappers,
  provisions the runner per home, compares Moon hashes and build counts,
  exercises the smoke workflow, then checks dirty refusal and clean retirement.
  The temporary Moon workspace also runs the plugin's mono-repo eval grader
  controls and restores their report in the ticket. These are deterministic
  controls. Full installation also verifies cold pytest aliases and read-only
  cache links against the source home. Live agent scores come from `evals/run.sh`.

The graph creates a new temporary project and output store on every run.
No existing worktree or installed unit is a deletion target.

### Full plugin installation

Set `MRC_FULL_PLUGIN=1` on the same `sktMonorepo` command to exercise a
Git install of this plugin's **committed HEAD** and its transitive dependencies.
This mode disables live agent bindings, checks installer failures and the
installed Git revision, and runs `home sync` before clean retirement.
Use a clean checkout when comparing the installed plugin with the graph's
working-tree grader controls. This mode requires the plugin's native tools on
PATH and may resolve external dependencies. Allow extra time for the installers.

For disconnected runs, `MRC_DEPLOY_CDC` and `MRC_TRACING_SKILL` point to
local clones of the corresponding GitHub dependencies. The latter must also
contain the tracing commit pinned by deploy-cdc. Set `MRC_UV_CACHE` to the
bundled `pm/uv` directory and `MRC_WHEELS` to a wheel directory that includes
the transitive runtime and build requirements. Set `TLA2TOOLS_URL` to a
trusted local `file://` URL for the TLC jar. The Git URL rewrites and uv
configuration are scoped to the temporary user. With deploy-cdc `f027378`
and its tracing dependency `618d331`, SDK 1.46.1 lacks the imported
`LoggingHandler`. Use a scratch `PIP_CONSTRAINT` file containing
`opentelemetry-sdk==1.45.3` to reproduce the compatible run. Keep this
constraint visible when reporting results.

## Running a graph directly

```bash
# NOT `~/.skill-manager`: the test-graph unit lives in the home THIS checkout is
# bound to (a project or worktree `.skill-manager`), and only that copy matches
# the units this checkout was resolved against. See
# references/runtime_requirements.md, "Which Skill Manager home those tools come from".
"$SKILL_MANAGER_HOME"/plugins/tla-spec-dev/skills/test-graph/scripts/discover.py specWorkflow
"$SKILL_MANAGER_HOME"/plugins/tla-spec-dev/skills/test-graph/scripts/run.py specWorkflow
```

The graphs use the test-graph skill **installed in the home** (contained in the
`tla-spec-dev` plugin), not the in-repo `skills/test-graph` source.
`provider-bindings.json` declares only the `skill-root` candidate, so the runner
you invoke decides which SDK the `build-logic`/`sdk`/`standard-nodes` links
point at. Do not run `python3 skills/test-graph/scripts/run.py` here: that binds
the graphs back to the working-tree copy. An edit to `skills/test-graph` reaches
the graphs once it is merged and pulled into the home with
`skt sync tla-spec-dev`.

**Do not run `cd test_graph && ./gradlew <graph>` in a fresh worktree.**
`settings.gradle.kts` includes the build `build-logic`, which is a *managed
provider binding*: a generated symlink, gitignored, with `provider-bindings.json`
as the committed record (they were untracked in 175f5c7c because as tracked
symlinks their blobs held one developer's absolute home path). A fresh checkout
has no `build-logic`, so bare Gradle fails at configuration time in ~2s with
"Included build '.../build-logic' does not exist". The skill runner materialises
the bindings first — `run_gradle()` calls `prepare_provider_bindings_or_warn` —
and so does `run-graphs.py`, explicitly and out loud. Measured both ways in a
fresh checkout at 07b9a97d: bare Gradle BUILD FAILED in 2s; the same checkout
through the runner ran `specWorkflow` to a green report in 1m42s.

The `specWorkflow` graph performs the workflow end to end:

1. `spec.workflow.repo` creates a temporary git repository with
   no spec model yet and publishes the installed `tla-spec-dev` path.
2. `spec.workflow.start` runs `tla-spec-dev --spec-root specs scaffold project`,
   `tla-spec-dev --spec-root specs scaffold workflow`, and
   `tla-spec-dev --spec-root specs open ticket`.
3. `spec.workflow.complete` updates ticket-local `desired/` first, mirrors it
   into `current/`, adds spec adapter/test files, adds Test Graph artifacts, and
   marks the ticket done.
4. `spec.workflow.spec_units` runs
   `tla-spec-dev --spec-root specs run spec-unit-tests` against the
   ticket-local `current/` spec tests.
5. `spec.workflow.close` runs `tla-spec-dev --spec-root specs close ticket`,
   asserts ticket
   `current/ == desired/` closed correctly, verifies project `specs/current`
   and Test Graph artifacts were merged, and commits the close in the temp repo.
6. `spec.workflow.failure_cleanup_probe` creates a separate temporary Test Graph
   project, runs an intentionally failing graph after repository allocation, and
   asserts that the cleanup finalizer still removed that failed graph's fixture
   repo.
7. `spec.workflow.cleanup` removes the disposable git repository from the build
   directory.

The graph is intentionally external to the unit tests: it proves the CLI
work when invoked from a real git-backed repository, including history movement,
promotion, adapter/test merging, and cleanup after both passing and failing
downstream graph paths.

## Before changing a node: the architecture review

A node is an oracle; change it with the care given to product code. The
checklist and a worked review of *these* nodes — which ones are dangerous, who
owns what, and the recommended changes, each tied to an observed failure — are
in `skills/test-graph/references/graph-architecture-review.md` ("Worked review").
The two nodes it ranks highest are `spec.workflow.failure_cleanup_probe` (below)
and `spec.workflow.cleanup`, whose delete path is not yet guarded against an
absent `repoPath` (`specs/results/deferred/ESD-03.yaml`, `ESD-03-DF-01`).

## The nested probe build must own every process it starts

`spec.workflow.failure_cleanup_probe` is the only node that runs a *nested*
Gradle build, so it is the only node that has to think about the executor's
process-ownership contract: when a node launcher exits while any descendant is
still alive, the executor reaps the tree and reports the node as errored with
`node launcher exited with live descendants: <pids>`.

The default Kotlin Gradle plugin compile strategy breaks that contract here.
The probe recopies the project on every run (`copy_probe_project` ignores
`build/`), so the nested build always compiles `build-logic` from scratch, and
the default `daemon` strategy forks
`KotlinCompileDaemon --daemon-autoshutdownIdleSeconds=7200`. That daemon is a
shared, deliberately persistent, user-scoped service — but it is forked as a
descendant of this node's launcher, so it outlives the node and the contract
correctly flags it. The daemon is also shared with the *outer* build, so the
executor's reap of it is not harmless.

The probe therefore pins `kotlin.compiler.execution.strategy=in-process` on
both channels — the `-P` project property (which propagates into the
`build-logic` included build) and the `-D` system property in `GRADLE_OPTS`.
The nested Kotlin compile then happens inside the process tree the node owns
and can reap. Do not drop either flag; the graph goes red at this node without
them.

The node also asserts `nested probe build left no live descendants` directly,
after a bounded drain for processes that are genuinely shutting down (Gradle's
single-use daemon closes its sockets before its exit is observable). That is a
strictly narrower window than the executor's own check, and it exists so a
future regression is reported with the offending command lines in
`node-logs/spec.workflow.failure_cleanup_probe.lingering-descendants.log`
instead of as bare PIDs in a build failure. The executor's check remains the
authority.
