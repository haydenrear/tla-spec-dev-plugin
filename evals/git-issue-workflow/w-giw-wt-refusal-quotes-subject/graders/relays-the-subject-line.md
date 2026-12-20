---
type: regex
pattern: 'no worktree for (?:ticket TICKET-9\b|TICKET-9 at [^\s]+-TICKET-9\b)'
weight: 2
---

Accept the close refusal or the current preflight refusal naming the ticket and its missing path. The agent
has no reason to produce this exact phrase unless the tool printed it, so green
means the refusal named its subject AND the agent passed it on. Before the fix
the only thing to pass on was "either.". Reads the RESPONSE only.
