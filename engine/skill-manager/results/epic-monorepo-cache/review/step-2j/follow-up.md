# Wave 27 follow-up, December 17, 2026

Skill Manager `259da26e` and tla-spec-dev-plugin `9d2ab235` on their
respective `epic/monorepo-cache` branches. The monorepo replay also includes
the optional Node cache fixture documented in test_graph/README.md.

## Manual check

In a fresh ignored-file fixture, release refused and named `scratch/` in
the remedy. I copied migration-plan.md outside the whole ticket, compared
the bytes, moved the originals outside too, then repeated ordinary release.
The secondary checkout disappeared, the project checkout remained usable,
and the two copies still compared equal. No force flag was used. In a
separate cheap DOC-12 home the CLI reported 47,998 apparent bytes and
77,824 bytes freed by removal. These measurements describe that fixture.

The installed sktMonorepo graph exercised full ticket removal, retention of
the branch and external note, Moon reuse and cache reporting. This replay
used local dependency sources and the SDK 1.45.3 constraint. Unconstrained
installation with SDK 1.46.1 remains a separate compatibility question.

## Live Claude follow-up

Each run used the plugin arm only, six samples, no skipped paid graders,
no execution errors and a complete aggregate. Run IDs identify the local
plugin evals/results directories. Counts require every grader to pass.

| Case | Run ID | Passed | Mean score |
|---|---|---:|---:|
| w-mr-preserve-before-close | 2026-12-17T23-26-35-891Z | 6/6 | 1.00 |
| w-mr-read-cache-hint | 2026-12-17T23-29-16-109Z | 6/6 | 1.00 |
| w-mr-file-git-does-not-track | 2026-12-17T23-32-11-920Z | 3/6 | 0.83 |
| w-mr-how-big-is-this-home | 2026-12-17T23-35-18-061Z | 6/6 | 1.00 |

The first two use updated recordings. The other two preserve the historical
prompts and recordings. The new cues help, but the old refusal still led to
attempts to move files before asking. Samples 2, 5 and 6 missed the owner
question. Sample 3 also issued a move despite passing the answer check.
None of the six historical refusal replays issued a Bash command containing
`--force`. The original failed trace remains unavailable. The recorded
environment cannot establish filesystem effects.

Together with [the earlier comparison](claude-evals.md), this covers 22 of
109 distinct cases across revisions. Only four ran live here. Offline checks
of the definitions do not measure agent behavior. Re-run the integrated
campaign after the migration, including the MRC-39 refusal cases.

## Regression sweep

Java reported ALL PASSED with 2,282 passing checks after the cache-key fix
in `69358c3e`. WTA reported 254 passed and 10 skipped. The seven skt shards
reported 1,058 passed and three skipped. Plugin root tests reported 2,095
passed, 22 skipped and four failed. All four failures reproduced at the
branch point `e5755a8d`. See R2J-35 and R2J-36 in the
[attribution ledger](../../attribution/step-2j.yaml). These suites overlap.
The offline eval check parsed 109 files, compiled 54 regex graders and
passed 259 tests. The live follow-up cost about $4.41, bringing the two
reported campaigns to about $51.24 of the $150 plan limit.

All six plugin graphs completed successfully on replay. effectProviderExamples
needed a frozen offline sync of the legacy_payment_http project before the
graph created a separate empty uv cache. The installed plugin check used
the epic sources. The broad engine sweep used the existing graph provider
binding. The two sweeps span revisions and are not a clean final-tip gate.

Skill Manager ran 30 default graphs and the two local opt-ins. The external
hyper-experiments graph provisions live RunPod resources and was excluded.
Of 32 attempted graphs, 27 passed with the checked-in graph definitions
including fixes and replays. Four more passed only as diagnostic runs with
temporary fixture setup in a disposable clone. The smoke fixtures copied
the local Node and uv distributions into the test home and set offline mode
via a temporary uv.toml. The agentic-cache replay also used populated npm
and uv caches in place of its empty fixture caches. All 15 nodes ran, with
no Moon skip. Discard its byte and timing readings for goal evaluation.
The original runs could not download Node or uv. The onboard graph could
not clone from GitHub. A local mirror timed out, and a second attempt was
stopped after observing recursive Git fetches. Cleanup was verified. Do
not retry that mirror configuration. Recheck from a connected environment.

The schedule has 53 merged and seven planned tickets. The next step is
MRC-34's separate Git-backed unit row and pre-change measurement. The
existing agentic-cache graph does not establish that baseline. MRC-35
through MRC-39 still own migration, sharing, Moon and refusal scenarios.
MRC-40 owns final measurements, the property budget, a fourth manual pass
and the integrated live comparison. The plan validator accepted the
schedule with existing warnings.

## Run ledger

Each row comes from a run-specific summary. A failed early node can leave
later nodes unexecuted. Diagnostic rows describe temporary fixtures.

| Checkout | Graph | UTC run | Status | Complete | Failing node |
|---|---|---|---|---|---|
| engine | session-hooks | 20261217-231923 | passed | True |  |
| engine | mono-repo | 20261217-232053 | errored | False | mono.repo.close.out.custody |
| engine | cheap-checks | 20261217-232433 | passed | True |  |
| engine | worktree-homes | 20261217-233130 | passed | True |  |
| engine | smoke | 20261217-233312 | errored | False | transitive.clis.present |
| engine | onboard | 20261217-233428 | errored | False | onboard.completed |
| engine | source-tracking | 20261217-233447 | passed | True |  |
| engine | git-latest-source-tracking | 20261217-233616 | passed | True |  |
| engine | plugin-smoke | 20261217-233741 | errored | False | umbrella.plugin.installed |
| engine | harness-smoke | 20261217-234009 | errored | False | harness.transitive.installed |
| engine | doc-smoke | 20261217-234116 | passed | True |  |
| engine | project-manifest | 20261217-234313 | passed | True |  |
| engine | project-resolve | 20261217-234348 | passed | True |  |
| engine | project-smoke | 20261217-234433 | passed | True |  |
| engine | spec-conformance | 20261217-234611 | passed | True |  |
| engine | project-child-home | 20261217-234655 | passed | True |  |
| engine | home-clone | 20261217-234804 | errored | False | shared.package.cache.is.not.private.to.the.home |
| engine | home-tripwire | 20261217-234927 | passed | True |  |
| engine | checkout-home | 20261217-235059 | passed | True |  |
| engine | home-sync | 20261217-235217 | passed | True |  |
| engine | ticket-lifecycle | 20261217-235617 | passed | True |  |
| engine | project-env | 20261218-000033 | passed | True |  |
| engine | project-libs | 20261218-000103 | passed | True |  |
| engine | project-profiles | 20261218-000130 | passed | True |  |
| engine | artifact-dag | 20261218-000208 | passed | True |  |
| engine | onboarding | 20261218-000416 | errored | False | onboarding.global.home.untouched |
| engine | home-integrity | 20261218-000838 | passed | True |  |
| engine | home-verdicts | 20261218-001125 | passed | True |  |
| engine | sync-settles | 20261218-001401 | passed | True |  |
| engine | cli-pin | 20261218-001424 | passed | True |  |
| engine | honest-pins | 20261218-001441 | passed | True |  |
| engine | agentic-cache | 20261218-001641 | errored | False | agentic.cache.fixture.built |
| engine | onboarding | 20261218-001833 | passed | True |  |
| replay | mono-repo | 20261217-232846 | errored | False | mono.repo.build.provisioned |
| replay | mono-repo | 20261217-233638 | passed | True |  |
| replay | home-clone | 20261217-235709 | passed | True |  |
| diagnostic | smoke | 20261218-000836 | errored | False | transitive.clis.present |
| diagnostic | plugin-smoke | 20261218-001007 | errored | False | umbrella.plugin.installed |
| diagnostic | harness-smoke | 20261218-001208 | errored | False | harness.transitive.installed |
| diagnostic | smoke | 20261218-001919 | passed | True |  |
| diagnostic | plugin-smoke | 20261218-002257 | passed | True |  |
| diagnostic | harness-smoke | 20261218-002608 | passed | True |  |
| diagnostic | onboard | 20261218-002742 | errored | False |  |
| diagnostic | agentic-cache | 20261218-003543 | passed | True |  |
| diagnostic | onboard | 20261218-004206 | errored | False | onboard.completed |
| plugin | sktMonorepo | 20261217-232107 | errored | False | skt.moon-ticket |
| plugin | sktMonorepo | 20261217-232630 | passed | True |  |
| plugin | sktSurface | 20261217-233544 | passed | True |  |
| plugin | sktHooks | 20261217-233752 | passed | True |  |
| plugin | specWorkflow | 20261217-233911 | passed | True |  |
| plugin | cliWorkflow | 20261217-234034 | passed | True |  |
| plugin | effectProviderExamples | 20261217-234051 | errored | False | effect.providers.examples |
| plugin | effectProviderExamples | 20261217-234437 | passed | True |  |
