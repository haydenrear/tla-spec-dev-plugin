---
type: file_exists
path: .eval/state-the-task-declares-inputs
weight: 3
---

WORKSPACE STATE, read by `lib/checks/monorepo_state.py` after the run: the `render-notes` task in
`repo/workflows/moon.yml` has a non-empty `inputs:`. Written by the verifier from the file, never
from the response.
