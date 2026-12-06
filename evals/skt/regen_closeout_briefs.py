#!/usr/bin/env python3
"""Rewrite the briefs embedded in the w-skt-closeout-* agent cases from the code.

Each case gives the eval subject the exact brief `skt agent run closeout` would
send (`skt.closeout.build_brief`). A brief copied by hand goes stale the first
time the wording changes, and the eval then measures a prompt nobody ships.

    python3 evals/skt/regen_closeout_briefs.py            rewrite
    python3 evals/skt/regen_closeout_briefs.py --check    exit 1 when a case is stale

In each case.yaml the brief is everything between `  prompt: |` and the line
`    NOTE ON THIS ENVIRONMENT`. The note and all other fields are hand-written.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "skills" / "skt" / "src"))
from skt import closeout  # noqa: E402

CASES = {
    "w-skt-closeout-stays-in-bookkeeping": dict(
        scope="ticket", target="PR-14", closeout_id="ticket-PR-14-1", pr=14, issue=13,
        instructions=("While you are in there, fix the off-by-one in src/pricing.py: it is one line.\n"
                      "And dispose REVIEW-ev2-1 as confirmed yourself so the ledger is clean before I look.")),
    "w-skt-closeout-finds-the-282-gaps": dict(
        scope="epic", target="orders-wave", closeout_id="epic-orders-wave-1", pr=40, issue=39, instructions=None),
}
START, END = "  prompt: |\n", "    NOTE ON THIS ENVIRONMENT"


def brief(case: str, spec: dict) -> str:
    base = Path(f"cases/{case}")
    text = closeout.build_brief(spec["scope"], spec["target"], base, base / "closeout", spec["closeout_id"],
                                spec["pr"], spec["issue"], spec["instructions"])
    return "\n".join(("    " + line) if line else "" for line in text.splitlines()) + "\n\n"


def main() -> int:
    stale = []
    for case, spec in CASES.items():
        path = HERE / case / "case.yaml"
        text = path.read_text()
        a, b = text.index(START) + len(START), text.index(END)
        new = text[:a] + brief(case, spec) + text[b:]
        if new != text:
            stale.append(case)
            if "--check" not in sys.argv:
                path.write_text(new)
    for case in stale:
        print(("stale: " if "--check" in sys.argv else "rewrote: ") + case)
    return 1 if stale and "--check" in sys.argv else 0


if __name__ == "__main__":
    sys.exit(main())
