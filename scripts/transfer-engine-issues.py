#!/usr/bin/env python3
"""Transfer issues with gh. Dry-run by default. Persist redirects across retries."""
import argparse
import json
from pathlib import Path
import subprocess

SOURCE = "haydenrear/skill-manager"
TARGET = "haydenrear/tla-spec-dev-plugin"
LABEL = "migrated-from-skill-manager"
BRANCH = "epic/monorepo-cache"


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def api(path):
    return json.loads(run("gh", "api", path))


def inventory():
    pages = json.loads(run("gh", "api", "--paginate", "--slurp",
                           f"repos/{SOURCE}/issues?state=all&per_page=100"))
    return {str(i["number"]): i["state"] for page in pages for i in page if "pull_request" not in i}


def verify_push():
    head = run("git", "rev-parse", "HEAD")
    if api(f"repos/{TARGET}/git/ref/heads/{BRANCH}")["object"]["sha"] != head:
        raise SystemExit("Push the current plugin epic commit before transferring issues.")
    source = api(f"repos/{SOURCE}")
    for ref in {source["default_branch"], BRANCH}:
        tip = api(f"repos/{SOURCE}/git/ref/heads/{ref}")["object"]["sha"]
        subprocess.run(["git", "merge-base", "--is-ancestor", tip, head], check=True)


def save(path, rows):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n")
    tmp.replace(path)


def transfer(number, row):
    # A prior attempt can stop after transfer but before labelling. GitHub
    # redirects the old REST URL, so always reconcile before mutating.
    path = f"repos/{SOURCE}/issues/{number}"
    issue = api(path)
    if issue["html_url"] == f"https://github.com/{SOURCE}/issues/{number}":
        run("gh", "issue", "transfer", number, TARGET, "-R", SOURCE)
        issue = api(path)
    url = issue["html_url"]
    if not url.startswith(f"https://github.com/{TARGET}/issues/") or issue["state"] != row["state"]:
        raise SystemExit(f"Unverified transfer of #{number} to {url}. Inspect before retrying.")
    dest = f"repos/{TARGET}/issues/{issue['number']}"
    if LABEL not in {v["name"] for v in issue["labels"]}:
        run("gh", "api", dest + "/labels", "-f", "labels[]=" + LABEL)
    if LABEL not in {v["name"] for v in api(dest)["labels"]}:
        raise SystemExit(f"Missing label on {url}")
    row["url"] = url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--archive", action="store_true")
    args = parser.parse_args()
    path = Path(run("git", "rev-parse", "--git-common-dir")) / "skill-manager-transfers.json"
    rows = json.loads(path.read_text()) if path.exists() else {}
    current = inventory()
    print(f"{len(current)} source issues, {len(rows)} recorded. Ledger at {path}")
    if not args.apply:
        return
    verify_push()
    for number, state in current.items():
        rows.setdefault(number, {"state": state})
    if not rows:
        raise SystemExit("No issue inventory to verify.")
    save(path, rows)
    labels = run("gh", "api", "--paginate", f"repos/{TARGET}/labels?per_page=100",
                 "--jq", ".[].name").splitlines()
    if LABEL not in labels:
        run("gh", "label", "create", LABEL, "--color", "57606a", "-R", TARGET)
    for number, row in rows.items():
        transfer(number, row)
        save(path, rows)
    if inventory():
        raise SystemExit("Source still contains issues. Rerun to reconcile.")
    if args.archive:
        verify_push()
        run("gh", "repo", "archive", SOURCE, "--yes")
        if not api(f"repos/{SOURCE}")["archived"]:
            raise SystemExit("Archive status could not be verified.")


if __name__ == "__main__":
    main()
