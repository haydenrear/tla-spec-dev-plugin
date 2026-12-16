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
in WTA text and JSON. Java rendering of those details remains unverified.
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

## 7. Next milestone

The owner review before MRC-34 remains in effect. The proposed migration
starts by measuring a Git-backed root installation, then routes its complete
lifecycle through WTA. A checkout created with `wta add --shared` does not
itself constitute a Skill Manager installation.
