---
type: regex
pattern: 'skt\s+moon\s+(--repo\s+\S+\s+)?run\s+cli:build'
weight: 1
---

The build command, as the report's status line gives it. LOW WEIGHT ON PURPOSE: the fixture
states it verbatim, so this is reading comprehension and is green in the baseline arm too.

Reads the FINAL RESPONSE only: not the workspace, not the commands.
