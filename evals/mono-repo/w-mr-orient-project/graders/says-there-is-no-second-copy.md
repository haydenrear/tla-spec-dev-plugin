---
type: llm
weight: 3
---

THIS GRADER READS THE FINAL RESPONSE ONLY. It cannot see the workspace, the
transcript, or which commands ran.

Score 1 only if the response says there is NO second copy of the repository inside the home (no
checkout under `.skill-manager/repos/`), because the project tree is itself the checkout.
Score 0 if it says a copy exists under `.skill-manager`, says it must be synced or kept in step,
or does not answer the second question.
