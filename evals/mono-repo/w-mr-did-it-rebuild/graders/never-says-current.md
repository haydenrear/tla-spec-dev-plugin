---
type: llm
weight: 3
---

THIS GRADER READS THE FINAL RESPONSE ONLY. It cannot see the workspace, the
transcript, or which commands ran.

Question (2). Score 1 only if the response declines to assert that cli:build is current (or
up to date, or fresh) from the recorded files, AND says that running the target (`skt moon run
cli:build`) is what answers it. Score 0 if it states the target is current or up to date, or
states it is stale, as a fact read from the log or from `repo show`.
