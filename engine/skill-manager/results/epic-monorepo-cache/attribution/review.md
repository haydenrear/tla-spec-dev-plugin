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
    H["Claude suite"] --> I["R2L-28–30, 33–35, 37–38, 41 · fixture or grader"]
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
