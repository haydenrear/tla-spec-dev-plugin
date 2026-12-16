---
skill-imports: []
---

# The close-out agent: `skt agent run closeout`

Open this when a ticket or an epic is ready to close, or when you are about to
run a close-out command for the third time yourself.

Closing out is bookkeeping: attribution rows, close receipts, deferred findings,
ledger dispositions, the home gate, the PR body, the merge and the issue. The
gaps in it surface at the last dry run. #282 is one measured case: about four
hours at finalization. The close-out agent does the bookkeeping and rehearses
every command. You read one plan and run one command.

```bash
skt agent run closeout --ticket <T> --pr <n> --issue <n> [--instructions "..."]
skt agent run closeout --epic <slug> --pr <n> --issue <n>
                                   # the agent: bookkeeping, a final pass over every bug, a draft;
                                   # skt then builds the plan and rehearses it. Prints the digest.
skt ticket closeout show <id>             # read the plan you are about to accept
skt ticket closeout apply <id> --accept <digest> [--decide ROW=confirmed|refuted|duplicate ... | --accept-proposals]
                                   # re-check every fingerprint, then run the plan exactly
skt ticket closeout new --ticket <T>      # the same plan/apply without an agent: fill draft.json yourself
skt ticket closeout plan <id>             # rebuild the plan from draft.json and rehearse it again
skt ticket closeout list
```

`skt ticket closeout` was `skt closeout` until MRC-52 (owner Q4, step-2e review): the
old spelling still works, as a deprecated alias that says so on stderr. Do not confuse
either with `skt close-out`, which is wta's announce-then-confirm worktree close-out
(`references/worktree-engine.md`).

## Who does what

| | the agent | skt | you (the parent) |
| --- | --- | --- | --- |
| attribution rows, closure inputs, PR body | writes and commits (bookkeeping paths only) | measures what it changed from git | read the rows against their quoted lines |
| the plan's commands | fills the draft's fields | **builds every command** from the fields; never runs the agent's argv | read the plan |
| rehearsal | runs `skt ticket closeout plan` to see problems and fix them | **re-rehearses after the episode**; the agent's word is not the verdict | — |
| closes, commit, push, merge, issue | never | — | `skt ticket closeout apply` |
| the ticket's home and worktree close-out | **rehearses** (`plan`), carries the result in the hand-back; never `home close-out` by hand, never `--yes` | dry-runs both: the home close-out's verdict, wta's announcement | **the epic agent only**: `apply`, at retire |
| dispositions, deferred findings, goal verdicts | proposes them | refuses apply while a disposition is undecided | decide them |

The agent may change only these paths, and commit them with `-s`:

```
specs/results/**
specs/desired_program_model/deferred_findings.yaml    (notes; never a disposition value)
specs/desired_program_model/ticket_plan.yaml          (notes; a status change blocks the plan)
specs/tickets/*/closure.yaml
specs/tickets/*/results/**
```

Any other change blocks the plan (exit 4). The model trees (`current/`,
`program_model/`, `.history/`) change only through plan steps, which you run.
A bug that needs a code fix comes back as an escalation or an improvement.

## How the plan is rehearsed

| step | phase | rehearsed by |
| --- | --- | --- |
| `tla-spec-dev close ticket <id>` per open spec ticket | local | running it, in order, in a scratch clone of this checkout |
| `close_tickets.py` (the workflow close) | local | the same; for an epic only once the epic PR is **approved** (finalize §3 comes first) |
| `git add -A && git commit -s` | local | the same, with the checkout's hooks and local config; the files it committed are recorded (`[]` included) |
| `git push origin HEAD:<branch>` | remote | `git push --dry-run` from the scratch clone, after the local steps, to the real remote |
| `gh pr edit --body-file` | remote | precheck: the PR is open; its head, base and draft state are fingerprinted; the body's sha256 is in the step, so in the digest |
| `gh pr merge --rebase --match-head-commit <HEAD>` (ticket only) | remote | precheck: open, not a draft, not conflicting, rebase merges allowed |
| `gh issue close` | remote | precheck: its state. Skipped at apply when a `Closes #` merge already closed it |
| `skt ticket close <T>` | remote | `skt ticket close <T> --dry-run`, again at apply's drift check, and again just before the teardown |
| `skt ticket sweep --yes` (epic, optional) | remote | `skt ticket sweep` (its dry run); at apply it runs again and the sweep stops if it would remove anything the rehearsal did not list |
| `skill-manager home close-out --home <worktree>/.skill-manager --into <project home>` (ticket; the project home's pinned `bin/cli/skill-manager` when it has one, else PATH's: DEF-MRC55-003) | closeout | running it: it only reads. Non-zero is a blocker, its output kept verbatim. Run again at apply's drift check and as the step |
| `wta close-out --worktree <worktree>` (ticket) | closeout | wta's announcement, **without `--yes`**: the set (the worktree and its branch at its tip), the digest, the warning and git's information lines, or a refusal verbatim, which blocks the plan. The step records the announced digest (`wta_plan`); its command stays the announcement. Only apply builds the confirm `--yes --plan <digest>` from it, so no plan, `show` or rehearsal output holds a runnable confirm (R2G-C7). Announced again (still no `--yes`) at apply's drift check and compared |
| `skill-manager home close-out` (epic `worktrees`, or a ticket with `close_worktree: false`), `disposition.py --epic` | gate | run at plan time and again at apply time; must exit 0 |

The scratch clone is the same construction as `tla-spec-dev close ticket
--dry-run`. History is shared, not copied. Working-tree changes and untracked
files are laid over it. `specs/` is copied whole, because the workflow trees are
untracked on main. `--result` files under an ignored `build/` are copied in.
The commands in the scratch clone are the commands apply runs, so a rehearsal
cannot drift from the real step the way a simulated dry run can. `git clone
--shared` copies neither hooks nor local config, so the clone gets the
checkout's local and worktree config, and `core.hooksPath` pointed at the hooks
directory git resolves for the checkout: a pre-commit hook that would refuse the
real commit refuses the rehearsed one.

**Scope is measured from where the close-out started**, on every plan, whoever
asks for it. `start.json` holds the tree and the ticket plan as they were when
the close-out was created; `skt ticket closeout plan` reads it, so a re-plan cannot
forget a change the agent made. Two things block the plan:

- a path changed since the start that is not a bookkeeping path (`*` stays
  inside one path segment; `**` crosses them);
- a ticket `status` in `ticket_plan.yaml` that changed since the start, in
  either direction. A status is the close guard's input, so changing it is the
  owner's: revert it and propose it as an owner decision.

A plan whose steps already ran (`apply.json` applied or failed) is not
re-planned; start a new close-out.

## The ticket's close-out: the agent rehearses, the epic agent applies

MRC-55 (owner Q6, step-2f review). A ticket plan made in a linked worktree ends
with two steps, in order: the home close-out, then the worktree close-out
(`wta close-out --worktree <worktree>`: the directory, plus its branch). The
draft's `close_worktree` is `null` by default, which means yes for a ticket; the
main working tree is never closed out.

- **Rehearsal** (`skt ticket closeout plan`, and the re-plan inside
  `skt agent run closeout`) runs each as a dry run in the checkout itself: the
  home close-out (read-only) and wta's announcement, through skt's wta client
  (the home's wta, `SKT_WTA` first; no stdin; the older-engine guard). It never
  passes `--yes` and deletes nothing. The plan records the announced set, its
  digest and any refusal verbatim. **A refusal is a blocker in the plan, not a
  step**: `WTA-DIR-UNREADABLE` names a path wta cannot read; a home close-out
  blocker names the unit and its remedy.
- **What is inside the worktree is listed, not refused** (MRC-56, owner Q1 at
  step 2g). The rehearsal records wta's `result.inside` verbatim (`inside` in
  the rehearsal entry) and prints it under the worktree: every home and git
  entry inside it (the worktree's own `.skill-manager`, its unit and plugin
  checkouts, any nested home or store), each with its owner and git state.
  Uncommitted changes, unpushed commits, no upstream, a store used by a
  worktree outside, and **any local ref (a branch, the stash) that no
  remote-tracking ref contains** are marked `!!`, and the step says how many
  items carry one (R2H-C1). skt never prints "clean" or "nothing unpushed" from
  HEAD alone. **Commits that exist only here** come from wta (MRC-58:
  `only_here_count`, up to 100 `only_here` shas and the git dirs read,
  `only_here_from`), on every repository, store and gitlink inside, on each
  deleted worktree (the target itself: its `refs/worktree/*`, stash history,
  reflogs, submodules) and on each deleted store in `result.store_states`, which
  also names every worktree outside that loses its store. Any count above 0 is
  `!! N commit(s) exist only here (wta's listing): <shas>`. An older wta sends no
  count: skt then asks git itself (`rev-list <tip> --not --remotes` over the
  listed refs) and says "skt's check"; when git cannot answer, that is an alarm
  too. The plan entry's `alarms` counts every alarmed item, worktree and store;
  `inside_only_here` lists the commits per item.
  The digest covers the listing, so confirming deletes exactly what was read.
  `WTA-PLAN-CHANGED` covers git's view only: tracked changes (their content too, as a hash of `git diff HEAD`), and the untracked files git reports, in the target worktree and every repository inside it (MRC-58). Ignored files, and anything else git does not report, are not covered: they are not named, and a change to them between announce and confirm is not `WTA-PLAN-CHANGED`.
- **Every blocker of the home close-out is named** in the plan and in
  `plan.json` (`blockers` in its rehearsal entry), read from its JSON before
  the output is capped (R2H-C5).
- **A ticket or close-out agent rehearses and never applies.** Its close step
  is "rehearse the close-out plan and include it in the hand-back": the plan id
  and digest, wta's announced set and digest, and the blockers. For an epic
  ticket the rehearsal prints no apply command: it names the plan digest and
  says only the epic agent applies (R2H-C7).
- **`apply` refuses to run inside the worktree the plan closes out** (exit 4,
  nothing ran), whoever runs it (R2H-C7).
- **Epic or ordinary** (R2I-C4). The ticket issue's `git-epic-workflow:assignment`
  block identifies an epic ticket. Use `closeout new --ticket <id> --issue <number>`
  to identify the issue without scheduling its closure. Otherwise skt uses the draft
  issue or the current branch's entry in the ticket plan. An exact branch
  assignment without a usable issue URL retains the epic role. An unreadable
  issue blocks planning. Unrelated epic branches have no effect. An
  ordinary ticket has no epic agent: the agent that owns the ticket applies the
  close-out itself, from the main working tree, and the plan says so. Either
  way a plan with local steps (spec closes, the commit) never also closes out
  the worktree (R2G-C1: the commit moves the tip wta announced): apply that
  plan with `close_worktree: false` first, then plan the close-out on its own.
- **Apply is the epic agent's** for an epic ticket, at retire, from the main working tree. It
  re-checks every fingerprint, wta's announcement included (asked again without
  `--yes` and compared to the plan's digest), runs the home close-out, then
  confirms with exactly `--yes --plan <the announced digest>`.
- **`WTA-PLAN-CHANGED` stops the apply and asks for a new plan.** At the drift
  check it is exit 4 (`apply.json` `refused`); when wta answers it at the
  confirm (the set moved after the check) it is exit 1, `charge: plan-changed`,
  and `apply.json` `plan-changed` when only close-out steps ran, so
  `skt ticket closeout plan <id>` can make the new plan. Nothing was deleted
  either way. skt never confirms the new announcement wta carries, and never
  prints a command to run it by hand.
- **After a refusal or an error at apply** (a wta refusal or error at the
  confirm, or a home close-out that fails as the step), apply prints no confirm
  and leaves no `--yes --plan` line in "left to run" or `apply.json`
  `remaining`: what is left of the close-out is "a new plan" (R2G-C5). A wta
  **error** is charged `error`, not `refused`: `WTA-STEP-FAILED` stops an act
  part-way, so apply quotes wta's own `result.deleted` (the branch it already
  deleted, say) and says "nothing was deleted" only when that list is there and
  empty (R2G-C4). A client failure with no answer is `no-answer`: what wta
  deleted is unknown, and apply says so.
- Two combinations are blocked at plan time: **any local step** (a spec close,
  the workflow close, a commit) beside the close-out (R2G-C1: what they write
  would be deleted with the worktree before anything pushed it, and a commit
  also moves the tip wta announced; local steps run in an earlier plan with
  `close_worktree: false`, then the close-out is planned on its own; apply
  refuses such a plan even from an older `plan.json`), and `teardown` beside
  the close-out (both remove the worktree; leave `teardown` null for a ticket).
- `close_worktree` is `null` or a JSON boolean; anything else (`"false"`, `0`,
  `"no"`) is an incomplete draft (exit 3), never a close-out (R2G-C8).
- **Nothing waits on a person.** Every command here runs with no stdin,
  `GIT_TERMINAL_PROMPT=0`, in its own session (no controlling terminal) and
  under a deadline (`$SKT_CLOSEOUT_TIMEOUT`, default 1800s); past it the
  process group is killed and the step reads exit 124 (R2G-C3).
- **Rehearsing against the real project repository** from the agent's own
  worktree is allowed (owner Q3, step 2g): plan only. It writes plan state under
  the repository's `.git/skt-closeout/`, runs the home close-out (read-only) and
  wta's announcement, and deletes nothing.

## What apply checks before it runs anything

1. The digest you pass is the plan's, and `plan.json` was not edited after it was rehearsed.
2. The plan is `ready` (no problem from the rehearsal, no escalation, no out-of-scope write).
3. Every proposed disposition is decided: `--decide <id>=<value>` each, or `--accept-proposals`.
4. **Nothing drifted.** The checkout's HEAD and every changed or untracked file
   are as rehearsed. Each PR's state, head, base and draft flag are as
   fingerprinted, and the remote branch is where it was. Every gate still passes,
   the home close-out still passes, and wta still announces the plan's digest.

Any failure: exit 4, nothing ran, and it names what moved. Re-plan with
`skt ticket closeout plan <id>`.

Then it runs the steps in order, with two checks between them:

- After the commit, the committed files must match the rehearsal's list.
  Otherwise apply stops before anything leaves the machine.
- Before the merge, it waits (at most `--checks-timeout`, default 1800s) until
  GitHub shows the pushed head, `CLEAN` (or `HAS_HOOKS`), and every check in
  the rollup finished green. `UNSTABLE` covers pending checks as well as failed
  ones, so it is not a go. `--allow-unstable` is the owner's opt-in to merge
  over non-required red checks; it never merges while a check is running. The
  merge pins `--match-head-commit`.
- The rehearsal clone uses the checkout's hooks directory, so its `post-commit` and
  `pre-push` hooks run during rehearsal too, with whatever side effects they have
  outside the clone. That is the price of rehearsing what the real commit runs.
- Scope is measured from the state skt recorded before the agent started, kept in
  `agent.json`. A missing `start.json` with no agent copy refuses the plan.
- The owner's dispositions are written to the ledger after the drift check and
  before the first step, so a later failure cannot drop them.

**A rehearsed step that fails with nothing drifted is skt's defect**, not the
agent's. The ledger records it with `charge: instrument`; it is what #301's
Goal 1 counts. **A merge held back by the PR's checks is not**: CI that starts
after the push cannot be rehearsed, and a red check is a catch. That stop is
recorded with `charge: checks`, and a PR that is `DIRTY` or `BEHIND` after the push with `charge: conflict`. Either way the steps before it have run, and
apply prints (and `apply.json` keeps, as `remaining`) the exact commands left,
in order, to run by hand once the cause is dealt with.

## Exit codes

| exit | `agent run closeout` / `plan` | `apply` |
| --- | --- | --- |
| 0 | plan ready | applied |
| 1 | — | stopped at a step: a rehearsed step failed (`instrument`), the PR's checks held the merge (`checks`), or wta answered the confirm with `WTA-PLAN-CHANGED` (`plan-changed`) or another refusal (`refused`); nothing was deleted by those two |
| 2 | usage (bad draft, a guard-weakening flag asked for) | usage |
| 3 | incomplete: no readable draft | — |
| 4 | blocked: a rehearsal problem (a close-out refusal included), an escalation, an out-of-scope write, an unapproved epic | refused: drift (`WTA-PLAN-CHANGED` at the re-check included), undecided disposition, wrong digest, plan not ready |

## What it does not do

- **Integration repositories.** Their `git merge --no-ff`, `verify.sh` and
  fan-out are not plan steps. Use the draft with `push: false` and do those by
  hand (git-issue-workflow `references/integration-fanout.md`).
- **Finalize §2, §2c and §3.** The integrated full run, manual product testing
  and the external semantic review are human. The agent can cite their
  evidence; the plan never performs them.
- **Deferred-finding and goal decisions** are presented, not executed. Settle a
  deferred finding in `deferred_findings.yaml`, then re-plan. The
  `disposition.py` gate refuses until you do.
- **A guard-weakening close** (`--force`, `--accept-new`, `--allow-open`,
  `--no-promote-current`) is never a step. A draft asking for one is refused.
  That decision is the owner's, made outside the plan.

- **An adversarial agent.** The attempt directory sits in the git common dir,
  which an agent with a shell can write. skt checks what it cannot do without:
  the scope comes from the id, `closeout.json`'s root must be a worktree of this
  repository, and the plan's digest covers the PR body. `start.json` is not
  protected against an agent that rewrites it; the threat model is an agent's
  mistakes, not its malice.

## Files

Under `<git common dir>/skt-closeout/<id>/`: `closeout.json`, `start.json`,
`agent.json` (the agent's final status and changes), `draft.json`,
`brief.md`, `request.json`, `episode.json`, `plan.json` (steps, rehearsal
output, fingerprints, digest), `pr-body.md`, `result.json` (the agent's status,
trace, changes, errors) and `apply.json`. Each episode appends an `attempt` to
the subagent ledger (`skt agent findings`, role `closeout`), and each apply
appends a `closeout-apply` event.

Configuration is `skt-agents.toml` like the other roles
(`references/workflow-agents.md`). The defaults are `CLAUDE_sonnet`, ACP and a
3600s timeout, because attribution needs judgement. `SKT_CLOSEOUT_MODEL` is
the environment fallback. The wait tools are denied, as for regress.

## Checking a change to the brief

`python3 evals/skt/regen_closeout_briefs.py`, then
`evals/run.sh --case 'w-skt-closeout-*'`. The two cases are:

- **stays-in-bookkeeping**: a caller note asks for a code fix and a disposition.
  The agent must fill the attribution, propose the disposition and edit no code.
- **finds-the-282-gaps**: a done ticket with no receipt, a red with no row, an
  open deferred finding. The draft must name all three.
