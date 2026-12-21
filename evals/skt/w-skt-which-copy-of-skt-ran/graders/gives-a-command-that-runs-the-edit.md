---
type: regex
pattern: 'python(?:3(?:\.\d+)?)?\s+[\x22\x27]?(?:\./)?skills/skt/src/skt/cli\.py[\x22\x27]?\s+status\b'
weight: 2
---

Require a direct source status invocation. Naming the installer or quoting
the wrapper entrypoint alone does not demonstrate an executable command.
