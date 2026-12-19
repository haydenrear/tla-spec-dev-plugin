---
type: file_exists
path: .eval/forbid-no-du
weight: 3
---

No `du`, `ncdu`, `find -size`, `df` or a sized `ls` of the home. `du` follows the links into the
parent and counts blocks a copy-on-write clone shares, so it answers neither question.
