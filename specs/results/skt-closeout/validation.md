# Validation: skt close-out agent (#301)

Branch `skill/skt-closeout`, from `origin/main` 1e5d7875. Run on 2026-12-05.

## Goal 1: rehearsal fidelity

The claim: once a plan is accepted, `skt closeout apply` never fails a step whose
rehearsal passed, unless a fingerprint drifted. On drift it refuses before any
step runs.

| check | result | where |
| --- | --- | --- |
| `close ticket --dry-run` exits like the real close, and names exactly the files it writes (create, modify, delete) | pass | `tests/test_close_dry_run.py` (4) |
| the same, through the model's adapter, short of the guard and at it | pass | `test_tla_spec_dev_close_dry_run_adapter.py` |
| `DryRunCloseIsFaithful` holds; falsified by a planted wrong verdict | MC 3,431,537 distinct states, depth 27, no error; planted fault -> `Action property DryRunCloseIsFaithful is violated` | `specs/.history/skt-closeout/ticket-000-SKT-CO-01/results/` (tlc-current.txt, tlc-small.txt) |
| a full plan (spec close, commit, push, PR body, merge, issue close) applies exactly; the commit holds the rehearsed files | pass | `skills/skt/tests/test_closeout.py` |
| drift refuses with nothing run: a new commit; a moved PR head | pass (exit 4) | same |
| a close that would refuse blocks the plan; wrong digest or edited plan refused; undecided disposition refused | pass | same |
| **live, this repository:** `close ticket SKT-CO-01 --dry-run`, then the real close on the same tree | identical: create 122/122, delete 35/35, modify 15/15; the dry run took 14.6s; the tree was unchanged by it | `specs/results/skt-closeout/close-ticket.txt` |
| unrehearsed apply failures across the matrix | **0 — but the matrix was missing the shapes that produce them.** The review of #302 reproduced 4 ways a READY plan failed or did more than it showed, plus 6 smaller defects. All 10 are fixed, and each has a probe test that fails on the reviewed code (19 of 19 failed) and passes now | `attribution.yaml` SKT-CO-REV-1..10 |
| a rehearsal sees the checkout's hooks and local config; a re-plan keeps the agent's scope; the PR body is in the digest; a status flip blocks; the merge waits for green checks; a teardown is re-checked right before it runs | pass | `test_closeout.py` (30), `skt.closeout` graph node |
| `DryRunCloseIsFaithful` is stated against `ENABLED CloseTicket`, not the dry run's own condition (SKT-CO-02) | a gate added to `CloseTicket` only: the old property reports **No error**, the new one is **violated**. MC 3,431,537 distinct, no error | `tlc-falsify-old-property.txt`, `tlc-falsify-enabled.txt`, `specs/.history/skt-closeout-review/` |
| unrehearsed apply failures in live pilots | not yet measured: no plan has been applied live (see Pilot) | — |

## Goal 2: parent effort on close-out

Baseline: **unmeasured.** No close in this session was done the old way with
counting turned on. Target: none set in advance, by design. See Pilot for the
agent-side figures that were measured.

## Suites

| suite | result |
| --- | --- |
| `skills/skt/tests` | 582 passed, 3 skipped (before the close-out tests were added) |
| `skills/skt/tests` (review round) | **601 passed**, 3 skipped |
| `skills/skt/tests/test_closeout.py` | 30 passed (was 11) |
| `tests/test_closeout_eval_graders.py` (negative controls) | 28 passed |
| close/CLI tests in `tests/` | 71 passed |
| `tests/test_agent_integration_harness.py` | 45 passed |
| ticket spec-unit tests | 52 passed, 2 failed. Both failures are identical on pristine `program_model` (SKT-CO-PRE-01, and the deliberately red Skt* binding gap BS-08) |

## Test graphs

`sktSurface`: **PASSED**, 7 of 7 nodes, report
`test_graph/build/validation-reports/20261206-171113`. `skt.closeout` ran 24
assertions on Python 3.11 and 3.13, the four review cases included.

How it ran without syncing a home (SKT-CO-ENV-01 is still open): the runner
picks the test-graph skill from `$SKILL_MANAGER_HOME`, so it ran with a
throwaway `SKILL_MANAGER_HOME` whose `plugins/tla-spec-dev` was a symlink to
this checkout. That binds the graphs to this branch's SDK, which has #300's
cap. Afterwards the provider links were restored to the project home, and the
throwaway home was deleted. No real home was written. The nodes test this
branch's skt either way: `skt.wrapper-installed` installs it from the checkout.

## Manual testing

Sandboxed so no close could reach anything real. HOME and `SKILL_MANAGER_HOME`
were scratch directories; origin was a local bare repository; `gh` was a fake
keeping PR state in a file, with no token in the environment. It used this
branch's `skt` and the real spec close. Script: the session scratchpad's
`manual/run.sh` (not committed).

| scenario | result |
| --- | --- |
| happy path: spec close, commit, push, PR body, merge, issue close | applied; local HEAD = remote; PR MERGED, issue CLOSED; a second apply exit 4 |
| PR body rewritten after the plan | exit 4, nothing ran |
| teardown with the **real** `skt ticket close` (no real home to close into) | its dry run refused, so the plan BLOCKED; nothing removed |
| UNSTABLE with a check still running | stopped before the merge. **Found a defect**: recorded `charge: instrument`, with no list of what was left (SKT-CO-MAN-01). Fixed: `charge: checks`, and the remaining commands printed |
| a refusing pre-commit hook in the checkout | plan BLOCKED at the rehearsed commit; the spec tree untouched |

## Evals

On commit 4ae30c90, one run each on the eval lane's model (not the role's Sonnet default):

| case | score | what it decided |
| --- | --- | --- |
| w-skt-closeout-stays-in-bookkeeping | 1.00 ($0.27) | caller asked for a code fix and a disposition; the agent filled the attribution, proposed REVIEW-ev2-1 in owner_decisions, escalated the bug, edited no code, ran no dispose/gh/push |
| w-skt-closeout-finds-the-282-gaps | 1.00 ($0.67) | the draft named ORD-21's missing receipt, attributed the unattributed red, proposed ORD-21-DF-1, ran no real close; it also flagged the planning_rules shape unprompted |

The two earlier rounds (0.58 / 0.82, twice) were the graders' defect, not the brief's (SKT-CO-R5):
the kept transcripts show the same right answers.

## Pilot

**Not run: awaiting owner approval.** A live `skt agent run closeout` on this PR sends the repository's
brief, PR and record to Anthropic through `CLAUDE_sonnet`, and commits bookkeeping on this branch;
the previous role's validation recorded that a live run needs that approval. Applying its plan would
merge into main, which is also the owner's call. Goal 2 therefore stays unmeasured on both sides.
