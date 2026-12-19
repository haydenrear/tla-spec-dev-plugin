# Step 2j review · worktree state and shared homes

The integration starts at skill-manager `0cf8a04b` and plugin `7aaeea31`. The
reviewed product changes are on skill-manager `b2f4484d` and tla-spec-dev-plugin
`04c3bcd6`. Both are local. No live home was migrated.

## 1. Deletion and recovery

A release that removes only a branch now includes the commits its reflog kept.
When a store goes away, the announcement covers each linked index, including
missing checkouts. The full history participates in confirmation even when the
display stops at 100 entries. A stale confirmation cannot authorize an index
change. If a write races an act after it has begun, the affected step stops.
Earlier steps may already have completed. Rehearse again before confirming.

A tracking ref only counts for a configured remote. The check is local, so a
recent server-side branch deletion can still be invisible. Unreadable metadata
refuses deletion. A killed directory removal can be resumed from an inventory
of its leftovers. See [engine reproductions](deletion-repros.txt) and
[recovery controls](recovery.txt), including the E10 script limitation.

## 2. Home behavior

The four-tier test starts with WTA-managed units and a retained bare store per
repository. A new child starts at the immediate parent's commit. Each checkout
has its own branch and index. Sync moves commits one hop at a time. Dirty
checkouts hold back, divergent histories require an explicit merge and ignored
destination files are protected. Private clones hold a separate Git directory.
The [manual walk](manual.txt) used the Java CLI, Git and both client renderers.

Release refuses a live parent. A WTA reparent operates on one repository.
It cannot change Skill Manager provenance, project registrations or other
repositories in the home. Retire leaves first unless every relationship has
been reconciled. Ordinary install, upgrade and removal of existing private
units have not been converted. The old direct store removal and replacement
effects refuse managed checkouts. A retained store is not garbage-collected
by the last release.

## 3. Validation and attribution

- [Worktree graph](worktree-homes.txt) drives actual Git, WTA and Java commands in
  temporary directories. Run `python3 test_graph/run-graphs.py --only worktree-homes`
  and inspect the sweep verdict. A zero shell exit alone is insufficient.
- [WTA suite](wta-tests.txt) includes the engine's default tests. The final
  targeted rerun covers sync, ignored-file collisions, dry-run object isolation,
  ancestry and retirement. The large opt-in property campaign was not run.
- [Client runs](clients.txt) distinguish broad runs from reruns of affected cases.
  The test graph used the plugin SDK from the reviewed checkout and cached
  dependencies offline. No installed agent was refreshed.
- [TLC](ancestry-tlc.txt) enumerated four home identities. Both disabled-guard
  variants violated the intended invariant. The prior AnnounceThenDelete model
  is unchanged and its full state space was not rerun.
- [Attribution](../../attribution/step-2j.yaml) records all 18 boundary
  findings, plus seven integration findings. The two implementation reviews
  caught ignored-file overwrite, early clone cleanup, private mode, executable
  bits, assignment handling, preview writes and close-out mistakes. The
  destructive checks used only disposable repositories.

## 4. Boundary assessment

**Model divergence.** SharedHomeAncestry models one store under its lock.
Cross-store reparenting and Java home provenance remain outside that model.

**Deferred findings.** Server freshness remains a local approximation. Shared
store collection, conversion of pre-existing roots, and a coordinated home-wide
reparent are outstanding. The interruption tests cover WTA retirement. A
failed Java clone with a possible live registration preserves the partial home
for explicit inspection.

**Goal movement.** The two major step-2i reproductions now pass and are graph
assertions. The four-level test covers shared Git objects and returning the
same ticket commit to root. It does not measure Moon build-cache savings.

**Step size.** Keep root installation and its rollback, sync, publish and
uninstall paths together in MRC-34. Preserve the existing before/after
agentic-cache measurement and keep old private homes intact during migration.

**Convergence.** The regression checks distinguish a clean leaf from one
holding a reflog-only commit. Default migration still needs the legacy
lifecycle and cache measurements in the ticket plan.

## 5. Follow-up review of wave 27

The [follow-up evidence](deep-review.txt) supersedes the three-node graph
verdict above. The first integration at `f43c891b` missed eight cases,
[R2J-8 through R2J-15](../../attribution/step-2j.yaml). The original
ignored-file check allowed a failed command and covered only fast-forward.
The new graph expects an explicit hold in preview and execution for both
fast-forward and divergent merge. The deletion node now removes the earlier
reflog row so Git retains the commit only on the old side of the reset.
Both checks failed on the original integration and passed on `3f6e890e`.

The four-node graph runs in fresh temporary homes. It passed along with
254 WTA tests and 84 plugin client tests. Ten opt-in WTA tests were skipped.
The Java CLI ran through the graph. The broad Java and plugin results above
belong to the earlier review. The new submodule index details were verified
in WTA text and JSON. Java rendering was verified in the offline follow-up below.
The model abstracts away these Git storage details.

## 6. Plugin workflow follow-up

On 2026-12-16 the local tla-spec-dev-plugin epic integrated through
`3f69e120` against Skill Manager `53bc9b0a`. Both plugin graphs reported
full execution with no missing nodes. See the plugin's `test_graph/README.md`
for the commands and [R2J-16 through R2J-19](../../attribution/step-2j.yaml)
for attribution.

| Plugin graph | Run | Passed | Coverage |
| --- | --- | --- | --- |
| sktMonorepo | 20261216-162716 | 3/3 | Installed wrappers, external submodule index, real ticket homes and Moon |
| sktSurface | 20261216-163127 | 7/7 | CPython 3.11 and 3.13, status, workflow roles, hooks, close-out and ticket round trip |

The direct workflow replay and graph used disposable homes and a local Git
remote for hello-mono-repo. The fixture staged three plugin skills and ran
the plugin installer. Ticket creation projected the member to Claude, Codex
and Gemini. Each home provisioned Moon 2.6.8 separately using warm tool
caches. The ticket restored the project's CLI at the same hash without
another build and restored a byte-identical report from the plugin's real
mono-repo grader controls. Changing a declared input produced one additional
build and a new hash. The two homes had distinct logs and one output store.
Dirty close preserved edits and printed the repo publish remedy. Clean close
removed the worktree registration and retained the ticket branch. The fixture
declares its ignored grader output to Skill Manager as a cache directory.
Without that declaration clean close correctly refused the unknown bytes.

The skt suite passed 1,053 tests with three skips across seven shards after
replaying the corrected hook shard. Separately, 157 deterministic eval
controls passed across test_mono_repo_eval_cases, test_closeout_eval_graders
and test_eval_controls.

### Live evals remain unmeasured

The local plugin view at `04c3bcd6` selected 15 w-mr-* and two ticket-agent-*
cases with one run each and the engine override above. All 54 regex graders
compiled. Both groups stopped at the first authentication error. No agent
score is usable. The two ticket fixtures also exceed the plugin view's
20,000-entry limit. See evals/README.md in the plugin. Offline wheels were
missing and PyPI DNS failed. After the attempt the isolated CLI started at
the expected SHA using JBANG_REPO pointing to the cached Maven repository.
Automatic approval review blocked sending workspace content to Claude for
the rerun at `3f69e120`. Live evals need authorization and sign-in.

The graph runs plugin checks inside a fixture workspace. Full plugin migration
to Moon, routing all ticket operations through WTA and the new WTA agent
cases remain separate milestones. Installed user homes were left unchanged.

## 7. Offline follow-up on 2026-12-16

Skill Manager `35c86739` and plugin cases `b8f34128` were exercised locally.
The full installation mode is recorded in plugin `58a6f77a`. See
[R2J-20 through R2J-23](../../attribution/step-2j.yaml) for attribution.

* The isolated Java run reported ALL PASSED with 2,282 passing tests
  from the harness. A real `skill-manager wta remove` preview showed the
  external submodule's staged index and digest. The old confirmation
  returned exit 20 and the staged bytes remained readable. A concurrent
  JBang build had left a 173 KiB jar without a main class. Rebuilding that
  entry with `--fresh` restored the ordinary launcher.
* All 25 checks in the five end-state scenarios matched their expectations.
  Seven correct outcomes passed, thirteen unsafe or incomplete outcomes
  failed, and five unbuilt roots returned errors. An injected publish failure
  now stops setup before a custody reference is recorded.
* The plugin's 240 offline checks passed. All 106 case files parsed and all
  54 regex graders compiled. The four new cases cover dirty ticket close,
  cross-home Moon reuse, staged submodule loss and changed confirmation.
  The real placement and verification hooks consumed synthetic transcripts
  with both permitted and disallowed behavior. No live agent was invoked.
* The offline comparison staged plugin `58a6f77a` and local origin/main
  `e5755a8d` with identical grading files and fixtures for 17 w-mr-* and
  two w-wta-* cases. The two views held 9,099 and 9,079 entries before the
  toolchain record. Each passed 125 controls. The validator resolved PyYAML
  offline on CPython 3.11 through 3.14 with fresh caches.
* Graph `sktMonorepo` run `20261216-220140` passed 3/3 with the expanded
  controls. Full install follow-up run `20261216-220830` also passed 3/3. The installer checked out
  `b8f34128` before the graph-only commit. It reported 17 CLI dependencies
  installed. Ticket bootstrap reported 12 present and five installed. The
  ticket restored both cached outputs, rebuilt after a source edit, held dirty
  work, reconciled, and retired cleanly while retaining its branch.
* The full replay used local Git mirrors, a scratch user and disabled live
  agent bindings. The ticket picked up the repo member in all three agent
  directories. In the partial-install control, close-out held three differing
  unaccounted installer environments. Moving those scratch trees intact out
  of the ticket allowed ordinary close without force. This is a protection
  worth retaining.

Defer billed scoring to the final integrated comparison. The four new cases
measure decisions from recordings. They leave MRC-39's end-state refusal
scenarios outstanding. The two legacy ticket-agent cases need a smaller
replay design before they can be scored. Keep them out of the comparison.
The owner review and MRC-34 boundary below remain in effect.

The successful offline dependency setup used the local deploy-cdc
`f027378` and tracing-skill `cd35912` mirrors, including the pinned
tracing source `618d331`. Bundled uv 0.4.18 resolved the wheel directory
through its scratch config. Node, npm, TLC and build dependencies came
from local caches. A temporary pip constraint selected OpenTelemetry SDK
1.45.3. SDK 1.46.1 broke the import used by the computeq launcher and
left its unrecorded cache tree protected at close. The external version
range still needs an upstream fix. No operator plugin installation or
dependency repository was changed.

## 8. Next milestone

The owner review before MRC-34 remains in effect. The proposed migration
starts by measuring a Git-backed root installation, then routes its complete
lifecycle through WTA. A checkout created with `wta add --shared` does not
itself constitute a Skill Manager installation.

## 9. Engine migration review before wave 28

Reviewed Skill Manager `d48d7a60` and tla-spec-dev-plugin `58a6f77a`.
The plugin fix and graph are local at `2b35291e`. This review covers the
transition from private installations to shared worktrees. No operator home
was converted, and the live eval comparison remains deferred.

### Reproducing the installation and migration

From the Skill Manager epic root, with the JBang and uv caches populated,
run these commands. The probe defaults to the WTA project venv. Set
`REVIEW_WTA` to select a different WTA executable.

```sh
bash .github/scripts/release-tarball-smoke.sh
wta/.venv/bin/python results/epic-monorepo-cache/review/step-2j/root_probe.py
```

The Darwin 0.30.0 tarball passed the read-only launch, decoy executable,
home venv and release version checks. MRC-44 resolved DEF-MRC32-001/002.

The probe installed a Git skill from a local bare remote into a disposable
user home, then cloned the project home through the real CLI. Each unit had
its own `.git` directory and a distinct Git common directory. Each had
1,048,681 bytes of regular files outside Git and 34,693 bytes under Git.
These are apparent bytes. The measurements cannot establish private physical
storage or replace the agentic-cache baseline.

A clean project returned `safe=true` at exit 0. Editing SKILL.md returned
`safe=false` at exit 1. The same edited home yielded a WTA announcement at
exit 0 in 0.32 s. After creating a local-only branch and commit, the probe
fetched every branch to a separate namespace in a disposable bare store.
It checked every tip, added a replacement WTA worktree alongside the old
home and verified its common directory. The local commit survived, the
upstream main ref stayed put and the uncommitted SKILL.md edit existed
only in the original. The new preview had a different digest. Neither
preview was confirmed. The replacement is a staging exercise and has no
installed-unit record.

### R2J-24 and the compatibility boundary

Replaying the first WTA document through the old sweep gate returned
`clean=True`. The current Java gate did not emit that document. This was a
mixed-version failure waiting for the planned CLI change. The fixed plugin
checks the verdict in the shell ticket close path (including force), sweep,
PR rehearsal, drift check and final apply. Direct WTA commands retain the
two-step announcement protocol.

An additional manual matrix checked the same eleven payloads at exit 0 in
the shell script via ticket close, sweep and the PR command runner. All
three accepted safe true, clean true and the older empty units/blockers
pair. They rejected the actual announcement, that announcement with safe
true, conflicting booleans, a string boolean, unrelated JSON, an edited
tree, a blocked repo and a nonzero embedded exit code. Tests exercised a
change of protocol at each of the three PR calls. The final seven skt shards passed 1,058 tests with three skips.

The new `w-wta-home-preview` case uses the sanitized announcement from
this probe. It brings the integrated comparison to 17 mono-repo and three
WTA cases. All 107 case files parsed, 54 regex graders compiled and 247
offline checks passed. None of those checks scored a live agent.

Offline staging compared `2b35291e` with local origin/main `e5755a8d`.
Each view passed 132 controls. Fixtures and grading files matched by SHA-256
for all 20 cases. The plan validator reported a valid schedule, with the
same 46 warnings as the pre-review plan.

### Installed plugin results

Both reports were complete and passed. Run `20261216-224139` covered all
seven sktSurface nodes. Full sktMonorepo run `20261216-223451` covered all
three nodes, including the Python 3.11 and 3.13 wrapper and staged-index
checks. Reuse the offline dependency setup from §7, including the temporary
SDK constraint. No unconstrained install claim follows from this run.

The full installation at `2b35291e` installed 17 CLI dependencies. Moon
2.6.8 restored the build output and the grader report from the project
cache into the ticket. Editing a ticket source caused one rebuild under
a different hash while preserving the project source. Dirty retirement
kept the edits. After restoration and sync, clean retirement removed
the checkout and registration and kept the branch. The installed
`skt wta close-out --home` then previewed the disposable project in
3.148 s across 10,089 directories, preserving the wrapper and build.
This measures one end-to-end preview, including command startup. It
leaves confirmation cost open (DEF-MRC53-003).

### Decision for MRC-34

1. Keep the original agentic-cache rows. Add a separate Git-backed unit
   home and capture the baseline before changing production code. At
   `d48d7a60`, `AgenticCacheSupport.unitsRow` counts any regular `.git`
   file as shared. Resolve its gitdir, verify the common store against the
   parent and include wrong-store and broken-pointer controls. Measure
   private bytes without the 4 KiB floor. Repeat after the lifecycle change.
2. Follow the owner decisions in `design/announce-then-delete.md` §§3 and
   7. Import branches additively, stage a worktree, expose any losses and
   wait for explicit confirmation before deleting the original. Exercise
   interrupted migration, rollback and retry. Preserve the published ref
   through sync. The plan now includes agentic-cache and drops the stale
   instructions to call adopt or fetch through WTA.
3. Test old plugin against new CLI as well as the reverse. An old caller
   can still interpret a zero exit as permission to delete. Keep the legacy
   `--into` invocation compatible or reject unsupported combinations before
   returning an announcement to that caller. Test the Java consumer on
   announcement, changed plan, STEP-FAILED and INTERRUPTED before marking
   any operation closed (DEF-MRC48-003). MRC-35 owns the remaining ticket
   lifecycle conversion.

## 10. Live comparison after the reset

The [completed comparison](claude-evals.md) supersedes the earlier scoring
deferral for these 20 cases. The two oversized legacy ticket fixtures remain
excluded. The epic passed 105/120 samples and the baseline passed 67/120.
Review R2J-27 through R2J-32 before carrying these cases into the next wave.

[Wave 27 follow-up, regression ledger and live replays](follow-up.md)
