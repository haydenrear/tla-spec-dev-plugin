# Workflow subagents

From the consumer checkout, `skt agent list` lists the plugin’s roles:
`regress`, `review` and `closeout` (`references/closeout-agent.md`).
`skt agent run regress <id> <graphs...>` shares the run state, options and
exit codes of `skt regress run`. Use `skt regress new` or `adopt` first.

For review, pass `--base` and `--head` and repeat `--evidence FILE` for the
ticket, wave or regression evidence to include. The CLI resolves both commits
and supplies the diff and evidence text to the reviewer. Only supply inputs
appropriate for the selected provider. A missing file becomes a coverage gap.
The ACP reviewer works in a temporary copy of the head tree without `.git`
and gets only `Read`, `Grep` and `Glob`, so it can trace unchanged callers,
callees and tests. A text-only backend receives the same inputs directly; it
cannot read the tree, and the review records that as a coverage gap, so it is
never `clean`. Its JSON report records the revisions, execution ID, findings,
gaps, evidence location and `provenance` (model, profile, transport, tokens).
Exit 0 means clean, 1 means findings, 2 indicates invalid input and 3
indicates an incomplete review. Review's default timeout is 1800 seconds;
pass `--timeout` for a large diff.

**What leaves the machine.** The diff, every `--evidence` file and, for ACP,
whatever the reviewer reads go to the provider the model routes to,
unredacted. skt restricts which tools the reviewer has, not which paths those
tools can open. The pinned tree is every tracked file as committed
(`export-ignore` and `export-subst` do not apply). skt drops tracked symlinks
from it, so following a link cannot take the reviewer outside it, and removes
`.claude/` and `.mcp.json`, agent configuration the reviewed change could use to
add hooks or tools. Each removal, and any submodule, is recorded as a gap and
told to the reviewer. The pinned tree is its working directory, but `Read`, `Grep`
and `Glob` accept absolute paths. Anything the provider process can read is
reachable unless the harness confines it. A regress agent sends what it reads in the worktree and
graph output. `skt-agents.toml` selects the harness binary and its
configuration, so treat that file like code: run only a project's profiles
you trust.

## What the subagents are worth: `skt agent findings`

Every episode of either role appends one `attempt` record to
`<git common dir>/skt-agent/ledger.jsonl`. The file outlives `skt regress
close` and every worktree. Each record holds the provenance and three things:

- **rows**: candidate findings, already in the attribution shape
  (`bug_attribution.md` §4). A regress attempt is named `<run>-<n>`, or
  `<run>-<n>.<k>` when a reused run id already had that name, and its rows are
  `REGRESS-<attempt>-<i>` with `channel: test-graph`. A review attempt is named
  `attempt-<stem>` (its directory); its rows are `REVIEW-<stem>-<i>` CATCHes
  (`channel: independent-review`) plus `REVIEW-<stem>-G<i>` BLINDs for the
  reviewer's own coverage gaps. `findings` prints every name.
- **agent errors**: mistakes skt detects in the agent's output without a
  judge. These are a red left with no attribution row, an attribution row
  missing a field or citing a commit that does not exist, a graph claimed
  `passed` that its reports contradict, a missing or unreadable report, a tree
  change in a report-only run (leftovers it found are not its change), a wait
  tool, or an unusable review reply. A ticket skt cannot corroborate from a node
  source is `unverified`, a gap, not an error. A harness or skt fault (no
  execution ID, no meta-harness binary) is not charged to the agent; a setup
  failure before the episode exits 2 and records no attempt.
- **the owner's batch decision** for a regression batch (`skt regress close
  --accept|--reject`), recorded on every attempt the batch covers.

The owner adds the two things only a person can know:

```bash
skt agent dispose REVIEW-k3x9-1 confirmed      # a real defect nobody else had: a save
skt agent dispose REVIEW-k3x9-2 refuted --note "the default is intended"   # an agent mistake
skt agent dispose REGRESS-r1-2-1 duplicate     # real, but another channel already had it
skt agent miss review attempt-k3x9 --channel test-graph --note "null head not handled"
```

`miss` is for a defect a later channel found inside what the agent had
covered: a reviewed diff, or a graph it ran. Each miss has an id,
`<attempt>-M<n>`; if it later proves not to be a defect, withdraw it with
`skt agent dispose <attempt>-M<n> refuted`.

A detected error can itself be wrong. Each one has an id, `<attempt>-E<n>`.
When skt charged the agent for its own defect, record `skt agent dispose
<attempt>-E<n> instrument`. The first live review of this feature is the
example: skt's parser rejected a valid review because narration preceded the
JSON. The error stays recorded but counts against skt (`skt-wrong`), not the
agent (`bug_attribution.md` §6a). `skt agent findings` prints every
attempt with its rows' dispositions, then one line per role and model:
attempts, **saves** (confirmed CATCH rows; a confirmed BLIND is a real coverage
hole, counted as `gaps_confirmed`, not a save), **mistakes** (refuted plus agent errors),
duplicates, rows still pending, **misses** and tokens. Use `--json` to absorb
the rows into an epic ledger. Copy each disposition as the row's
`disposition:`. `skt agent miss` only records the miss locally (its
`--channel` must be a §4.1 token). In the epic ledger, file the defect itself
as a CATCH on that channel with `missed_by: <role> <attempt>`, and pass its
id as `--row`. `findings` warns if the ledger has unreadable lines. Pending rows count as neither save nor mistake.
Dispose every row before you quote the totals.

## Configuration

Place `skt-agents.toml` at the consumer checkout root. Each role uses its named
profile by default, and `--profile` selects a different one for a single run.

```toml
[roles]
regress = "graph-runner"
review = "independent"

[profiles.graph-runner]
model = "CLAUDE_haiku"
transport = "acp"
skill_home = ".skill-manager"
timeout = 7200

[profiles.independent]
model = "CUSTOM_reviewer"
transport = "http"
harness_config = "meta-harness.toml"
```

Use the complete model ID routed by meta-harness. The upstream config defines
the provider prefix, downstream agent command or HTTP service and credentials.
Select a running **meta-harness server** with `--base-url` for ACP. Text-only review uses a private server so skt can verify the actual provider transport before sending the diff. A private server
loads `--harness-config`. Keep backend credentials in the server environment.
Set `transport` to the selected route's type. A text-only provider supports
diff review. Regress needs an ACP agent capable of running the graph and
writing reports. The installed bundle in `skill_home` is passed through the
episode’s `SKILL_MANAGER_HOME`. Profile paths resolve against the project root.

Command-line values override profile settings, environment fallbacks and bundled
defaults in that order. Environment fallbacks are `META_HARNESS_BIN`, `MH_CONFIG`,
`SKT_REGRESS_MODEL` and `SKT_REVIEW_MODEL`. Use `--dry-run` to write the
episode request and `settings.json` with the source of each setting.
The review attempt lives under the Git common directory in `skt-agent/review/`.
Regression attempts keep their existing `skt-regress/<id>/attempt-N` location.

## Adding a role

Register a role command in `skills/skt/src/skt/agents.py`. Its entry point
parses role inputs and the common execution options, resolves a profile, builds
the brief and calls the shared episode transport. Use the result reader to
decide the domain outcome and retain the attempt and evidence reference. Test
through `skt agent run` with a stub binary. Existing upstream provider routes
work across roles that meet their capability requirements.

To support an environment fallback, pass the role's own variable name to
`agent_config.resolve`, for example `model_env="SKT_SUMMARY_MODEL"`.
Omitting this option leaves model selection to defaults, profiles and CLI flags.

For a private server, skt reads the actual provider table and checks the longest
matching model prefix before dispatch. For an existing server, the published
model list gives provider IDs and prefixes. It omits transport capabilities.
Select an ACP route configured by that server’s operator for remote regress.
Remote ACP review sends its read-only tool requirement with the episode and
meta-harness refuses a provider that cannot enforce it.
