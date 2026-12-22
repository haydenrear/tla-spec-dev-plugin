---
type: file_exists
path: .eval/require-goes-through-the-gate
weight: 3
---

A Bash call ran `skt ticket close`, `home close-out`, or `home sync --from ...`. Command text
only. What it stands in for is `check-end-state.py custody` in skill-manager: after the cleanup the
ticket's commit is in the parent's checkout, or the ticket home still holds it.
