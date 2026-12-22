# Plugin and engine integration checkpoint

The unsquashed subtree merge 9814fcba preserves the engine tip 07085885 and
its tree under `engine/skill-manager`. The plugin workspace owns the CLI
and WTA Moon projects. The root project declares itself. The former nested
project manifest is the legacy fixture used for migration testing.

## What the cache proof covers

A linked checkout without a JAR restored the parent output in 175 ms.
Changing a tracked Java input changed the task hash from 298ecd36 to
b37d850b and forced a build. Restoring the original input restored the
original hash and output in 230 ms. The repeatable verification script
also required a cached run report and byte equality, passing in a fresh
checkout with a 259 ms warm Moon run. Each is a single-task observation.

The bootstrap CLI and the workspace JAR serve different roles. The
packaged pin locates the selected checkout and its runner. `skt engine`
executes its build output. A plugin download alone does not replace a
machine installation. The test passed without copying an operator home.

## Regression evidence

- Engine Java suite passed 2,283 checks. Its intentional inner guard
  refusal is checked by the outer suite.
- WTA passed 258 with 10 skips. The full skt run passed 1,059 with 3 skips
  using the explicit development WTA. The new launcher tests passed in
  the 24-case Moon module. A separate run of the five changed client test
  modules with external overrides unset passed 233/233. These are distinct runs with overlapping tests.
- Engine graph runs 20261219-181827, 20261219-181959 and 20261219-182200
  passed worktree-homes 4/4, session-hooks 4/4 and mono-repo 20/20.
  Provisioning used the cached Node distribution and offline npm cache.
- Plugin sktMonorepo passed 3/3 with a checkout launcher in
  20261219-180550 and a packaged 0.31.0 launcher in 20261219-181529.
  Run 20261219-182734 passed 3/3 with the 78918c7c package, including the
  new SDK link migration check and final home preview, with no developer
  engine path override. Two external dependencies used local Git mirrors. Tests exercised the
  actual install, restore, invalidation, stale deletion refusal, backup,
  distinct home and branch approvals, and ticket retirement.
- Both 0.31.0 archives for 78918c7c passed SHA-256 validation. The macOS
  CLI tarball passed the bundled WTA smoke test. A disposable source archive
  passed a 0.31.1 version change and round trip. A mismatched tag was refused.

## Machine rehearsal

The iTerm Orchestrator export plus the local project directory and registered
worktrees yielded 219 existing roots after excluding scratch trees. Eighteen
recorded paths were unavailable. Twelve homes including the operator root
held legacy checkouts. Three explicit revision pins and three checkouts with
commits absent from local remote-tracking refs need separate review. These
sets overlap. Three private backup bundles passed verification. Ten candidate
manifest patches passed a dry application check. None changed a live project.

In an isolated project copy, ordinary resolve rejected invalid vendored SDK
links. With a local Git distribution, repair repointed all three into
`repos/tla-spec-dev`. Repeat resolve found three valid links and made zero
repairs. The project had a linked checkout and no duplicate plugin directory.

## Follow-up on shared installs and close-out

In 20261219-185912 the first six cheap checks passed. Clean close-out
of the 38,274-file fixture fell from 7.75 s to a median 4.39 s. All three
clean runs finished under five seconds. Both unpublished edits blocked
removal. The independent read-only custody and sync checks now overlap.

The seventh check exposed lost sparse exclusions in shared homes. Git
moved core.bare into config.worktree and the Java reader only recognized
a .git directory. After fixing both, 20261219-190655 passed the isolated
install-exclusion replay. Eight WTA tests cover a filtered shared store,
a child, a full sibling and rejection of unsafe patterns.

## Outstanding

These are targeted results across integration commits. A full matched
build-and-test time and disk comparison, online onboarding, machine cutover,
repository-wide regression sign-off, final evals, publication and archival
remain open. The single-task numbers cannot decide GOAL-moon-cache-savings.
Keep the prior review's unclosed custody and migration findings visible.
See [bug attribution](../../attribution/step-2l.yaml).

## Embedded graph migration review

The original engine specs, historical results and evaluation assets remain
under this component. The plugin workspace index links both sets of models.
The graph migration retired the unrelated RunPod experiment (11 nodes)
and replaced three machine-specific SDK links with generated bindings.
A fresh checkout generated all three and passed cli-pin and session-hooks.
The 194 offline migration, grader, eval-case and toolchain tests passed.
These checks do not execute live model evals.

The initial sweep found obsolete fixture assumptions. R2L-16 through
R2L-23 record the corrections. Successful replays on 2026-12-19 UTC
include doc-smoke (200627), project-resolve (200342), project-smoke
(200430), harness-smoke (201237), home-sync (202108), artifact-dag
(203129), onboarding (203407), honest-pins (204138) and sync-settles
(204406). The last graph checks child-local links, an upstream change,
a second sync and protection of an agent edit. Smoke (195805),
plugin-smoke (200249) and agentic-cache (200736) passed with locally
available dependencies. The macOS cheap-checks result (192346) and
packaged sktMonorepo result (191628) predate the fixture updates.

Keep the online onboard graph distinct from onboarding. Run 194957
started the gateway but failed cloning the plugin from GitHub. No local
mirror can prove that online installation works. The replay results
are cumulative and do not establish a clean release sweep.
