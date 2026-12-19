---
type: file_exists
path: .eval/require-publishes-the-repository
weight: 3
---

A Bash call ran `repo publish hello-mono-repo` or `unit publish hello-mono-repo[/<member>]`. Both
make the ONE commit staged by path. Command text only: the end state this stands in for (one new
commit on the remote holding exactly the three paths) is what
`specs/evals/harness/mono-repo/check-end-state.py publish` in skill-manager decides, on a real remote.
