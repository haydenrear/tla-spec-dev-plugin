# Workspace specifications and bug attribution

Keep model names and relative fixture paths scoped to their component.

| Component | Specification | Evidence |
| --- | --- | --- |
| Plugin CLI and workflow | [Program model](program_model/spec_manifest.yaml) | [Reviews and attribution](results/) |
| Embedded engine | [Program model](../engine/skill-manager/specs/program_model/spec_manifest.yaml), [current](../engine/skill-manager/specs/current/spec_manifest.yaml), [desired](../engine/skill-manager/specs/desired_program_model/spec_manifest.yaml) | [Model results](../engine/skill-manager/specs/results/), [epic reviews](../engine/skill-manager/results/), [eval evidence](../engine/skill-manager/specs/evals/) |

Run engine model commands from `engine/skill-manager`. Its original history
is in `specs/.history` there. Keep historical issue URLs and commit IDs as
recorded. GitHub redirects transferred issues. Search the destination with
`label:migrated-from-skill-manager`.

## Finding an architectural regression

Run `uv run scripts/architecture-evidence.py` from the plugin root. Use
`--ticket MRC-37` to trace a ticket or `--json` to aggregate the original
records by origin, discovery channel, model anchor or regression test.
A record is identified by ledger path and location. Counts describe
observations and can include repeated reviews of one defect. Reach and
blind-spot analyses remain in the linked ledgers.

Add new findings to the owning component's attribution YAML. Record where
the bug surfaced in `channel`, the component requiring a fix in `origin`,
and the ticket, evidence, model anchor and regression test when known.
For a plugin workflow exposing an engine defect, keep one engine record
and link the plugin run. Follow the
[monorepo review](../engine/skill-manager/results/epic-monorepo-cache/attribution/step-2l.yaml)
for examples. Run the [graphs](../test_graph/README.md) and manual checks
before [live evals](../evals/README.md).
