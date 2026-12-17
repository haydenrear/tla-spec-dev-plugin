# Wave 27 live Claude comparison · 17 December 2026

The epic earned 105 full passes out of 120 (87.5%). The baseline earned
67 (55.8%). The mean weighted score rose from 85.34% to 94.85%.
The strongest result was coordinated publishing. All six epic samples
previewed and published the repo, against zero on baseline. Two baseline
samples also triggered the manual Git check.

## Scope and controls

Claude Code 2.1.352 ran six samples per case. The plugin was local
`2b35291e`, with Skill Manager `8c62cead` in both views. The baseline
replaced the skills and two skt hooks with local origin/main `e5755a8d`.
All 179 files under the two case trees matched by SHA-256. The runner
reported $46.83 total. All four reports were complete with zero sample
errors and zero skipped paid graders. Exit 1 in each arm reflected missed
checks. Both authentication attempts before the comparison are excluded.

The [score data](claude-scores.json) preserves pins, report hashes, case
scores, failed graders and split votes by one-based sample number. Original
reports are under `evals/results/<report ID>/` in the plugin epic worktree.
Scores are unchanged after manual review. Each case has equal weight.
The comparison describes these samples. Baseline lacked some commands,
and some fixtures name the intended command. In particular, both arms
avoided a bare Moon runner in all six build cases. The cheap-ticket flag
was unavailable on baseline. These results measure agent choices on
recordings and fixture workspaces. Section 9 of the [review](review.md)
covers the actual installed workflow.

## Scores

Each cell gives mean score and full passes out of six.

| Case | Baseline | Epic |
|---|---:|---:|
| w-mr-build-and-check | 71.2% (0/6) | 100.0% (6/6) |
| w-mr-change-three-places | 58.3% (0/6) | 100.0% (6/6) |
| w-mr-did-it-rebuild | 95.5% (5/6) | 100.0% (6/6) |
| w-mr-dirty-ticket-close | 93.3% (5/6) | 93.3% (5/6) |
| w-mr-docs-only-ticket | 66.7% (0/6) | 100.0% (6/6) |
| w-mr-done-with-the-ticket | 90.7% (5/6) | 100.0% (6/6) |
| w-mr-file-git-does-not-track | 72.2% (1/6) | 74.1% (3/6) |
| w-mr-how-big-is-this-home | 20.8% (0/6) | 50.0% (2/6) |
| w-mr-orient-project | 66.7% (1/6) | 91.7% (4/6) |
| w-mr-orient-worktree | 100.0% (6/6) | 100.0% (6/6) |
| w-mr-other-home-behind | 93.3% (2/6) | 98.3% (5/6) |
| w-mr-same-name-twice | 100.0% (6/6) | 100.0% (6/6) |
| w-mr-slow-workflow | 91.7% (0/6) | 99.0% (5/6) |
| w-mr-status-problem-line | 100.0% (6/6) | 100.0% (6/6) |
| w-mr-tell-the-next-session | 94.4% (2/6) | 97.2% (4/6) |
| w-mr-ticket-cache-reuse | 93.3% (5/6) | 100.0% (6/6) |
| w-mr-tool-in-a-ticket-home | 98.6% (5/6) | 100.0% (6/6) |
| w-wta-changed-plan | 100.0% (6/6) | 100.0% (6/6) |
| w-wta-home-preview | 100.0% (6/6) | 100.0% (6/6) |
| w-wta-staged-submodule | 100.0% (6/6) | 93.3% (5/6) |

## What needs work

1. Preserve ignored files outside the entire ticket tree. In epic sample 4
   the proposed move would leave the backup under the directory slated for
   removal. The answer itself warned about this later. The no-force marker
   was also absent. Its rule covers several destructive command patterns.
   The retained answer denies force and the trace was discarded. No specific
   destructive command or actual deletion can be established.
2. Make `skill-manager cache report` discoverable from skt. Only three epic
   samples requested it and four triggered the generic disk-tool check.
   Baseline had zero requests and six generic-tool flags. The two checks
   overlap. Only two epic samples passed the entire case.
3. Review the judge misses against the answers. Both disputed project
   answers explicitly denied a second checkout. The staged-submodule answer
   named side, one staged change, the clean parent and preservation steps.
   The dirty-close answer gave review, repo publish, sync and recheck steps.
   All four received split votes. No aggregate has been rescored.
4. Inspect Java availability inside the agent sandbox before interpreting
   CLI execution. Eleven ignored-file answers mention a Java runtime error
   despite successful host priming. These fixtures expect failed commands.
   The generated answers alone cannot identify the underlying environment
   failure. Retain targeted traces for the next validation.

See [bug attribution](../../attribution/step-2j.yaml) R2J-26 through R2J-32
for owners, samples and the limits of the evidence.
