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
| unrehearsed apply failures across the matrix | **0** | — |
| unrehearsed apply failures in live pilots | not yet measured: no plan has been applied live (see Pilot) | — |

## Goal 2: parent effort on close-out

Baseline: **unmeasured.** No close in this session was done the old way with
counting turned on. Target: none set in advance, by design. See Pilot for the
agent-side figures that were measured.

## Suites

| suite | result |
| --- | --- |
| `skills/skt/tests` | 582 passed, 3 skipped (before the close-out tests were added) |
| `skills/skt/tests/test_closeout.py` | 11 passed |
| close/CLI tests in `tests/` | 71 passed |
| `tests/test_agent_integration_harness.py` | 45 passed |
| ticket spec-unit tests | 52 passed, 2 failed. Both failures are identical on pristine `program_model` (SKT-CO-PRE-01, and the deliberately red Skt* binding gap BS-08) |

## Test graphs

`sktSurface`: **UNDECIDED** (environment, SKT-CO-ENV-01). The project home's
test-graph SDK predates #300's opentelemetry cap, so a standard node fails at
describe before any skt node runs.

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
