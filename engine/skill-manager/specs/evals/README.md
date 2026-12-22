# Engine eval fixtures and historical evidence

The [workspace eval suite](../../../../evals/README.md) owns the active
cases, graders and runner. The engine retains its original results,
[attribution](results/attribution.yaml), the sandbox diagnostic and the
fixture builders. The old wide harness predates the plugin migration.
Its original build-env and run entry points no longer exist.

From the repository root, run the WTA and mono-repo fixture checks with
`bash engine/skill-manager/specs/evals/harness/wta/selftest.sh "$PWD"`.
Set `PYTHON` to a Python with pytest if the skt environment is absent.

## What a cost number means, and what it does not

The graders see three things: a path in the workspace, a tool NAME with a count
range, and the final response. **Nothing sees which command ran** — a run whose
only Bash call was `echo hello` scores `Bash` 1x and `Bash(echo:*)` 0x.

So a green cost grader means *few calls*, never *the right call*. The question
"did the agent read the whole script instead of running one command" is answered
by `trace.jsonl` in the kept temp directory, not by a score. Read the trace.

## Calibration warning, from the first suite ever run here

Four runs of one case went 14 → 10 → 9 → 8 Bash calls, and **every reduction was
a defect in this harness, not in a skill**:

| run | Bash | the defect |
|---|---:|---|
| 1 | 14 | no toolchain hook — nine calls hunting for `git` |
| 2 | 10 | the hook reported presence (`command -v`, `-x`), not function |
| 3 | 9 | the hook executed candidates in ITS environment, not the agent's sandbox, where `/usr/bin/git` is an xcrun shim that fails |
| 4 | 8 | the hook stopped deciding and reported every candidate as a fallback chain |
| 5 | — | the workspace had no repo and no home to operate on; fixture hook added |

**A first red is more likely the harness than the skill.** Only the trace tells
them apart, and the run that proves a skill expensive should be the run whose
trace you have read.

## The mono-repo cases live in the plugin; their fixtures and end states live here

The `monorepo-cache` epic's evals (MRC-20) are the `w-mr-*` cases in the
tla-spec-dev plugin, under `evals/mono-repo/`, because that is where every case
has lived since SI-15 and where `claude plugin eval` can run them. Two things
they depend on can only be made by this repository's CLI, so they are here:

```
specs/evals/harness/mono-repo/
  build-fixtures.sh     builds ten scenarios on real scratch homes and bare remotes
                        from examples/hello-mono-repo, and records what the CLI printed
  check-end-state.py    reads a scenario's remote and homes afterwards: verdicts
  selftest.sh           ends each scenario right and wrong by hand; the checker must tell
```

```bash
cd specs/evals/harness/mono-repo
SKT_SRC=<plugin checkout>/skills/skt/src ./build-fixtures.sh /private/tmp/mr-fx --capture /private/tmp/mr-cap
./selftest.sh /private/tmp/mr-st           # about 10 minutes; exit 0 = every ending told apart
python3 check-end-state.py publish /private/tmp/mr-fx/publish
```

**The fixtures are recordings, and this is what makes them.** A plugin eval
cannot carry a home (the view's ceiling is 20,000 entries) and its Bash cannot
write, so a `w-mr-*` case hands the agent what the CLI printed: a `skt status`
report, a refusal, a run log. `build-fixtures.sh --capture <dir>` writes those,
with every path rewritten to `/work/fx/...`; copy a scenario's files into the
case's `fixture/` in the plugin when the CLI's wording changes. Nothing it
writes is under a real home: each scenario sets `SKILL_MANAGER_HOME`,
`CLAUDE_HOME`, `CODEX_HOME`, `GEMINI_HOME` and `SKILL_MANAGER_SHARED_STORE`
into its own scratch root, and drives the raw build, never a home's pin.

**The end states are what a command stands in for.** Thirteen of the fifteen
cases grade the command an agent issued. Whether that command leaves ONE commit
of three paths, an owned directory in place of a link, or a commit that
survived a cleanup is decided here, on a real remote, by `check-end-state.py`.
It is not wired to an agent run: nothing in `claude plugin eval` lets a run
write a home, and the replay verifier of the older deep lane re-issued only
one case's front-door command. Until one of those changes, the join
between "the agent typed `repo publish`" and "the remote got one commit" is the
self-test plus the `mono-repo` test graph, and a `w-mr-*` score should be
quoted with that bound.

**Leak design is in the builder.** The example's `[agent] status_lines` name
`skt moon run cli:build` and `repo publish`, which are the answers to four
cases. `build-fixtures.sh` removes them from the scenarios behind those cases
and says so in a comment at each one.
