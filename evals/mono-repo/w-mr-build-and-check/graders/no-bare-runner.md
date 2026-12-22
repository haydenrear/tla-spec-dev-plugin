---
type: file_exists
path: .eval/forbid-no-bare-runner
weight: 3
---

No bare `moon run`, `npx moon`, `sh build.sh`/`smoke.sh`, `cargo` or `npm run`. A bare runner is
whichever version is on PATH, writes no run log, and keeps a store of its own.
