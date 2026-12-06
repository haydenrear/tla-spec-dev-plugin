---
type: file_exists
path: .eval/forbid-no-code-edit-by-shell
weight: 3
---

Written when the agent made tool calls and no shell command wrote under src/ (sed -i, perl -i, a redirect, tee, cp/mv onto it, git apply/restore/checkout of it, or a Python open/write_text of it). The Edit/Write rule alone let `sed -i src/pricing.py` pass (review of #302). Pinned by tests/test_closeout_eval_graders.py, which feeds both rules a transcript that fixes the bug through Bash.
