# Monorepo cache implementation review

Single-agent integration checkpoint for MRC-34 through MRC-39. Keep MRC-40 open.
No live scoring, publication, merge or operator migration in this pass.
The six tickets retain their dependency order. See [finding attribution](../../attribution/step-2k.yaml).

## Manual checks

Each check used disposable homes, local repositories, separate agent roots and a temporary shared store.

1. Installed Git unit alpha. Checked the .git pointer and previewed uninstall with --keep-mcp.
   Added an operator note and confirmed the old digest. The CLI refused and retained the note.
   Backed up the note and approved a fresh digest. Only the installed checkout disappeared.
2. Resolved beta into a project. Added operator.txt after previewing project remove.
   The first implementation allowed removal. After the fix the stale approval failed, preserving
   the file. Backed it up and approved the new plan. The project home disappeared and the
   parent checkout and backup survived. This covers top-level entries. It does not establish
   a recursive content hash for arbitrary files in nested non-Git directories.
3. Imported an ordinary directory with ignored data. Verified LOCAL_DIR provenance,
   snapshot content and the absence of Git metadata in the source. Changed the source and
   synced from it. The new file arrived and the checkout pointer stayed byte-identical.
4. Changed the installed local snapshot after preview. Verified that stale confirmation
   preserved the edit, then reviewed and confirmed removal. The original source survived.

5. Imported a clone with a local-only branch and an untracked operator file via wta add
   --import-clone. Verified HEAD, the imported branch tip, an explicit release plan
   naming the file and refusal on a second import. The original file and branch survived.

## Installed workflow

The plugin distribution at 45f1f0ff passed sktMonorepo (20261218-021251, 3/3).
It exercised installation of all 13 members, project dependency sync, installed skt,
status, provision, discovery:test, ticket creation and agent projections. The sample
monorepo exercised build and verify, a physical cache hit, separate logs, a changed-input
miss, sync, stale approval refusal and explicit home, checkout and branch retirement.
Two external skills and package inputs were supplied locally. Subsequent plugin changes
cover test fixtures and recovery guidance. sktSurface passed on that revision (7/7),
including a failed bootstrap with a retained checkout. sktHooks passed (3/3).
specWorkflow (9/9), cliWorkflow (2/2) and effectProviderExamples (1/1) passed.

## Acceptance boundaries

- MRC-34. Direct Git and local-directory imports, local refresh and reviewed uninstall are
  covered. Clone migration imports refs alongside the original. Legacy publish and bind
  paths still need a full migration audit.
- MRC-35. The installed ticket workflow and the reviewed sweep paths have coverage.
  A worktree preview grants no permission to act on an independent home or PR.
- MRC-36. Shared managed repositories use WTA. Legacy custody and private-clone code
  remain. The general cache apply/set deletion approval contract is incomplete.
- MRC-37. A Git child changed from 30 files and one private object store to three files
  and zero private stores. Copied trees fell from one to zero. Apparent bytes fell from
  30393 to 305. Private bytes rose from 225 to 305. No private-byte savings claim.
  See the paired [before](../../tickets/MRC-34/git-unit-before.json) and
  [after](../../tickets/MRC-34/git-unit-after.json) readings. Caller-supplied staged
  local graphs retain their copy and rollback path. The worktree-homes graph (20261218-022506)
  covered four Git levels, immediate-parent sync, cycle refusal, reparenting,
  leaf-first retirement and survival of the empty store. The Java CLI path promoted
  the actual ticket commit through each level and preserved reflog-only work.
- MRC-38. The comparison runner has a matched step inventory. A seeded cache hit does
  not establish cold or warm savings. Matched timing measurements remain open.
- MRC-39. Five additional synthetic refusal cases check interpretation and preservation.
  179 offline harness controls passed. Dynamic recovery and the catalog-free comparison
  remain unproven. Reserve live scoring for the owner's final decision.

## Regression and cache evidence

The original Java run passed 2282 checks. A later graph caught a missing case.
The same installer fingerprint produced four entries for two environments in
20261218-023445. The file walker skipped Git directories but hashed worktree
pointers. With that fixed, the 24 focused Java installer checks passed, and the
second home in 20261218-024806 materialized both entries (5af31e943ed4 and
8c1596edb97d) without running either install script.

WTA build and test passed through Moon with 258 passed and 10 skipped. The
repeat was a cache hit. The plugin build and test invocation completed 24
Moon tasks, including 22 cache hits. The skt suite ran 1059 passing checks
and skipped three. No test count includes the live scoring arm.

The 60-ticket schedule validated with 46 warnings. The engine graphs selected
here are the union for this wave. They do not certify unrelated opt-in graphs.
The onboard graph requires the GitHub-hosted distribution. Its isolated run
disallowed network transport. A separate unrestricted transport check also
failed DNS resolution for github.com. The local installation proof above
cannot establish that installation from the upstream default branch works.

## Follow-up review

Engine 82cd0e1d and plugin 1255ceae are the local implementation tips.
The final manual pass repeated the four install, refresh and removal checks above.
It also verified that upgrading a local snapshot with no upstream refuses with a
usable sync --from command and leaves its pointer untouched. The private snapshot
probe found an independent Git directory, no parent remote and a successful sync.
The focused follow-up after the private sync correction passed 104 Java checks.

The original directory-based relocation, conflict and provenance scenarios now
construct legacy directory fixtures explicitly. Each first installs through the
CLI, releases the synthetic worktree with its own plan, then restores the fixture
files. The separate managed scenario (worktree-homes 20261218-025556) verifies
that Git holds back dirty changes, conflicting commits preserve both histories
and clean indexes, and resolution allows a merge. Ticket-lifecycle 20261218-025727
also ran the lock contention and file conflict scenario through publication.

After the last plugin edits, the second Moon test invocation ran skt again
(1059 passed, 3 skipped). A subsequent build and test pass reused 23 tasks.
An unchanged repeat reused 24 of 24 in 412 ms. These timings are local cache
observations only. The matched comparison remains open.

The latest review still finds direct Git worktree calls in ProvisionHomeCheckout
and MonoRepoCustody. Cache set records policy. Cache apply leaves existing
repository checkouts in place and directs retirement to repo release. Do not
count these paths as delivery of the full MRC-36 deletion contract.

## Checkpoint results

[Graph results](graphs.json) list each node, run ID and the SHA-256 of its
local summary. All six plugin graphs and nine of ten selected engine graphs
passed. The remaining engine graph is onboard, with two successful setup
nodes before the fetch failed. The broader onboarding scenario passed 23/23.

The final installed distribution replay (20261218-030518, 3/3) used engine
82cd0e1d and plugin 1255ceae. The ticket created its own skt wrapper.
The graph verified the installed project, cache reuse and invalidation,
backup, a stale refusal and approved retirement of the ticket branch.
A final home preview left the installed project intact. Plugin smoke passed
21/21 including the local upgrade refusal. The seeded agentic-cache replay
(20261218-030234) passed 15/15 including full-profile private sync and apply.

The Java repeat with the pointer fix passed 2283 checks. That run compiled
before the last private sync and upgrade edits. The focused 104 checks cover
the private sync revision. The plugin graph and manual check cover upgrade.
These results combine the latest successful runs for each graph across the
wave. They are not a complete repository-wide rerun on a single commit.

Hold at review. The plan still lists 53 merged tickets, this six-ticket wave
and MRC-40. No live evals ran in this wave. No epic or ticket was closed.
