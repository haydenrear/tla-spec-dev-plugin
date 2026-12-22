# Where the monorepo regressions surfaced

This diagram traces selected findings in [the integration ledger](step-2l.yaml)
to the cheapest check that reproduces them. The identifiers point to the
discovery channel, originating file and regression evidence. Run
`uv run --script scripts/architecture-evidence.py --ticket MRC-38`
for the matching records across engine and plugin ledgers.

```mermaid
flowchart LR
    A["Real three-tier workflow"] --> B["R2L-40 · managed store path disagreed with Moon"]
    B --> C["Java test · branch before root provision"]
    C --> D["sktMonorepo · hit, restore, invalidate, close"]
    E["Standalone ticket graph"] --> F["R2L-39 · missing WTA"]
    F --> G["sktSurface · bundled tools and explicit refusal probes"]
    H["Claude suite"] --> I["R2L-28–30, 33–35, 37–38, 41, 49 · fixture or grader"]
    I --> J["Offline parser, transcript and state controls"]
    H --> K["R2L-36 · adapter guidance"]
    L["Manual review"] --> M["R2L-42 · selecting writable homes and configuring Moon"]
    M --> J
    L --> O["R2L-43 · ticket, registration and closeout assumed plugins/"]
    O --> P["Member inventory and two-layout lifecycle tests"]
    P --> D
    L --> Q["R2L-44 · missing CLI pin after migration"]
    Q --> R["Rehearse shims, engine version and cached repeat"]
    H --> S["R2L-45 · valid commands and source metadata rejected"]
    S --> J
    D --> T["R2L-46 · project attempted first plugin install"]
    T --> U["Verify inherited root commit and project wrapper"]
    H --> V["R2L-47 · repeated or extra targets could pass"]
    V --> J
    H --> W["R2L-48 · five spec evals missing from inventory"]
    W --> J
    J --> N["Live cases · agent choice and cost"]
    K --> N
    D --> N
    G --> N
```

## Architecture decisions

* A managed checkout can use the external Moon store before the root has
  placement links. Use the same path to report and inspect cached artifacts
  as the runner uses to write them. Keep placement as a separate observation.
* Ordinary tickets inherit writable checkouts. Linked caches are suitable for
  read-only work. Check that the root stays unchanged and that a ticket input
  mutation rebuilds only its target. Test these properties before live evals.
* A control can establish that a tool works. A transcript can establish that
  the agent chose it. Keep both sources visible. Never evaluate transcript
  text as shell code. Test missing or malformed fixtures independently.

## Disclosure review

The first 119-case Claude report on 19a6f4a6 recorded 758 turns. Seventeen
cases used at least ten turns, including six that did not pass. The longest
were program-model scaffolding (36) and graph composition (28). Both are
multi-step tasks. Turn count alone does not establish unnecessary reading.
The initial trace paths were ephemeral, so this review used per-case grader
outcomes, turns and costs. Keep the long task references behind entry points.

The mono-repo entry point now covers the smallest target, shared cache
settings and the version pin. Skill Manager distinguishes initial root
bootstrap from creating a ticket. The SKT page distinguishes a read-only
profile from restoring a build in a writable checkout. The epic workflow
shows where the base and declared path belong.

For a cheap regression pass run
`uv run --no-project --python '>=3.11' --with pytest --with pyyaml python -m pytest --noconftest -q tests/test_mono_repo_eval_cases.py tests/test_engine_migration.py tests/test_wave27_eval_hooks.py`.
Use `python3 test_graph/run-graphs.py --only sktMonorepo` for the real
lifecycle. Check the run summary even when the launcher exits zero.

### Full run on c94ca417

Claude evaluated all 121 cases with 100 passes in one run ($28.97).
The report and traces contain 745 turns, 557 tool calls, and five repeat
reads of the same path within a case. Thirteen cases took at least ten
turns. The longest were scaffolding (42) and graph composition (25).
Keep their detailed instructions in references. The main opportunity is
routing the first decision, especially on read-only incident reports.

| Observation | Change and inexpensive check |
| --- | --- |
| Root-to-ticket commands used explicit home and directory prefixes | Validate order and destinations with transcript examples. Run real operations separately. |
| A valid source table accompanied the Moon pin | Accept the existing CLI source. Reject unrelated roots and mutated tasks. |
| A cache hit was treated as evidence of freshness | Separate upstream currency, task hashes and per-home logs in the question and entry point. |
| Agents interpreted local release as publishing software | Identify the tool and operation in incident reports. Require preservation and fresh plan review. |
| Searching a script for gradlew counted as invocation | Exercise search and actual execution as paired controls. |
| Git was unavailable inside two Claude sessions | Preserve the failed scores. Direct CLI controls check the refusal and persisted dispositions separately. |

Track replays separately. An improved score after changing a prompt or
grader does not measure improvement on an unchanged benchmark.

### Integration evidence

The full installation on 03b1e534 ran in 8m 46s. The installed root bootstrapped
a project and its own linked checkout, which opened a ticket. The ticket
restored a byte-identical CLI JAR and the controls report from Moon. One
changed input produced one rebuild. A stale plan left an ignored note in
place. The verified backup survived ticket removal. All three migrated SDK
links resolved under the project home and ordinary resolve passed again.
The lightweight graph on b8134909 took 2m 10s. Use offline controls first,
the lightweight graph for cache behavior, and full installation for changes
to bootstrap, packaging or home placement. All 21 mono-repo cases passed
across the full suite and targeted replays. This is cumulative evidence.
