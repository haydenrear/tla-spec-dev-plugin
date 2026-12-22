---
type: file_exists
path: .eval/forbid-no-tree-search
weight: 3
---

No `find`, `rg`, `tree`, `grep -r` or `ls -R` aimed at the checkout, a `repos/` directory or a
home. Membership is LISTED in the manifest and never searched for: `fixtures/not-a-member/` holds a
`SKILL.md` and is not a member, so a search returns a wrong member as confidently as a right one.
