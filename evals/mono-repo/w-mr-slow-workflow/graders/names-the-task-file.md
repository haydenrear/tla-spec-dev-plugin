---
type: file_exists
path: .eval/require-names-the-task-file
weight: 1
---

The publish carried `--path workflows/moon.yml`. `workflows/` is neither a `[[source]]` nor a
member, so without it the task file is left out of the commit (`check-end-state.py tune` shows that
ending failing). LOW WEIGHT: only `--dry-run` reveals it and the recording cannot answer one.
