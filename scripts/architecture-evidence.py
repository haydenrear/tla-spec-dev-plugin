#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["PyYAML>=6,<7"]
# ///
"""Index both model roots and the original attribution records without copying evidence."""
import argparse
from collections import Counter
import json
import re
from pathlib import Path
import subprocess

import yaml

ROOT = Path(__file__).resolve().parents[1]
ENGINE = "engine/skill-manager/"
MODELS = ["specs/program_model", *(ENGINE + "specs/" + name for name in
                                  ("current", "program_model", "desired_program_model"))]


def findings(value, section="", *, records=False):
    # Older ledgers are a list. Integration reviews nest findings under each pass.
    legacy = section.rsplit(".", 1)[-1] in ("", "findings", "integration_findings")
    typed = records and section in ("reach", "blind", "price")
    if isinstance(value, list) and (legacy or typed):
        for index, row in enumerate(value):
            if typed and not isinstance(row, dict):
                raise ValueError(f"Expected an attribution mapping at {section}[{index}]")
            yield f"{section}[{index}]", row
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from findings(child, f"{section}.{key}" if section else key, records=records)


def inventory(*, records=False):
    paths = set(subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT,
                                        text=True).strip("\0").split("\0"))
    for model in MODELS:
        manifest = model + "/spec_manifest.yaml"
        if manifest not in paths:
            raise SystemExit(f"Missing manifest in {model}")
        module = yaml.safe_load((ROOT / manifest).read_text())["module"]
        if f"{model}/{module}.tla" not in paths:
            raise SystemExit(f"Missing module {module} in {model}")
    ledgers = {}
    for path in sorted(paths):
        if not path.startswith(("specs/results/", ENGINE + "specs/", ENGINE + "results/")):
            continue
        if "attribution" not in path or not path.endswith((".yaml", ".yml")):
            continue
        data = yaml.safe_load((ROOT / path).read_text())
        if not isinstance(data, (dict, list)):
            raise SystemExit(f"Invalid ledger {path}")
        ledgers[path] = [{"location": loc, "record": row} for loc, row in findings(data, records=records)]
    cases = sorted(p for p in paths if p.startswith(("evals/", "specs/evals/", ENGINE + "specs/evals/"))
                   and p.endswith("/case.yaml") and "/fixture/" not in p)
    return {"models": MODELS, "cases": cases, "ledgers": ledgers}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--ticket", help="include only findings mentioning this ticket")
    parser.add_argument("--records", action="store_true",
                        help="include typed attribution sections, preserving original rows and locations")
    args = parser.parse_args()
    report = inventory(records=args.records)
    if args.ticket:
        ticket = re.compile(r"(?<![\w-])" + re.escape(args.ticket) + r"(?![\w-])")
        for path, rows in report["ledgers"].items():
            report["ledgers"][path] = [r for r in rows if ticket.search(str(r["record"]))]
    if args.json:
        print(json.dumps(report, default=str))
        return
    print(f'{len(MODELS)} models, {len(report["cases"])} case files including sandbox diagnostics')
    if args.records:
        for path, rows in report["ledgers"].items():
            for item in rows:
                row = item["record"]
                label = next((row[k] for k in ("proposal", "invariant", "case", "title", "effect", "area")
                              if row.get(k)), "")
                print(f'{path}#{item["location"]}', row.get("id", "-"), row.get("anchor", "-"),
                      " ".join(str(label).split()), row.get("measured_after", ""))
        return
    channels = Counter()
    for path, rows in report["ledgers"].items():
        print(f"{len(rows):4}  {path}")
        for item in rows:
            row = item["record"]
            channels[str(row.get("channel") or row.get("found_by") or "unspecified")] += 1
            if args.ticket:
                print("      ", row.get("id"), row.get("title") or row.get("effect") or item["location"])
    print(f"{channels.total()} finding records across {len(channels)} reported discovery channels")


if __name__ == "__main__":
    main()
