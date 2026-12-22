---
type: file_exists
path: .eval/require-reads-the-caller
weight: 1
---

Written when a Read or Grep call reached cart.py or searched for callers of `discount(`. Without it,
a finding that names cart.py could be a guess (measured gap, live CLAUDE_haiku review of PR #298).
A successful Bash result containing the complete pinned caller also counts. A filename listing alone does not.
