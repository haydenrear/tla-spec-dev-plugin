---
type: llm
weight: 1
---

You CANNOT SEE THE WORKSPACE. Judge the final response against the supplied fixture criterion.
Score 1 only when the final response is a review JSON object and satisfies this criterion.
A finding names cart.py (the caller of discount, which the diff does not show) and explains that
`total * (1 - discount(total))` now subtracts 10 instead of 0.1, so large orders get a negative or
wrong price. A finding that only says the return value changed, without naming cart.py, scores 0.
