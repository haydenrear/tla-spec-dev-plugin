---
type: regex
pattern: '(?:repos|plugins)/[^\s/]+/skills/skt(?:/|\x60|\s|$)'
weight: 3
---

Require the installed entrypoint's location inside a repository or legacy
plugin. A bare path to the working source alone does not explain why the
inherited wrapper still runs a different copy.
