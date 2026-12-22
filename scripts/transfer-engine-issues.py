#!/usr/bin/env python3
"""Transfer issues with gh. Dry-run by default. Persist redirects across retries."""
import argparse
import json
from pathlib import Path
import subprocess
import time
from functools import cache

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


def await_update(path, ready):
    # GitHub can acknowledge a mutation before REST reads reflect it.
    # Retry only reads. Never repeat a transfer or label write here.
    for delay in (0, 1, 2, 4, 8, 16, 30, 45):
        if delay:
            time.sleep(delay)
        issue = api(path)
        if ready(issue):
            return issue
    raise SystemExit(f"Timed out verifying {path}. Last URL {issue['html_url']}")


@cache
def target_id():
    return api(f"repos/{TARGET}")["node_id"]


def graphql(query, **variables):
    fields = [arg for key, value in variables.items() for arg in ("-f", f"{key}={value}")]
    return json.loads(run("gh", "api", "graphql", "-f", f"query={query}", *fields))["data"]


def transfer(number, row):
    path = f"repos/{SOURCE}/issues/{number}"
    issue = api(path)
    original = f"https://github.com/{SOURCE}/issues/{number}"
    if issue["state"] != row["state"]:
        raise SystemExit(f"State changed for #{number}. Inspect before retrying.")
    if issue["html_url"] == original:
        if "url" in row:
            raise SystemExit(f"Missing redirect for verified issue #{number}")
        receipt = graphql("""mutation($source: ID!, $target: ID!) {
          transferIssue(input:{issueId:$source,repositoryId:$target,createLabelsIfMissing:true}) {
            issue { id url }
          }
        }""", source=issue["node_id"], target=target_id())["transferIssue"]["issue"]
        issue = await_update(path, lambda item: item["html_url"] != original)
        if (receipt["id"], receipt["url"]) != (issue["node_id"], issue["html_url"]):
            raise SystemExit(f"Transfer receipt mismatch for #{number}. Inspect before retrying.")
    elif "node_id" not in row:
        # Interrupted between the mutation and the journal write. Require
        # both GitHub's original-number redirect and a matching transfer event.
        node = graphql("""query($id: ID!) { node(id:$id) { ... on Issue {
          id url timelineItems(itemTypes:[TRANSFERRED_EVENT],last:1) {
            nodes { ... on TransferredEvent { fromRepository { nameWithOwner } } }
          }
        } } }""", id=issue["node_id"])["node"]
        events = node["timelineItems"]["nodes"]
        if (not events or events[0]["fromRepository"]["nameWithOwner"] != SOURCE
                or node["url"] != issue["html_url"] or node["id"] != issue["node_id"]):
            raise SystemExit(f"Unverified transfer history for #{number}")
    identity = issue["node_id"]
    url = issue["html_url"]
    if (row.get("node_id", identity) != identity or row.get("url", url) != url
            or issue["state"] != row["state"]
            or url != f"https://github.com/{TARGET}/issues/{issue['number']}"):
        raise SystemExit(f"Unverified transfer of #{number} to {url}. Inspect before retrying.")
    dest = f"repos/{TARGET}/issues/{issue['number']}"
    if LABEL not in {v["name"] for v in issue["labels"]}:
        run("gh", "api", dest + "/labels", "-f", "labels[]=" + LABEL)
    verified = await_update(dest, lambda item: LABEL in {v["name"] for v in item["labels"]})
    if verified["node_id"] != identity or verified["html_url"] != url or verified["state"] != row["state"]:
        raise SystemExit(f"Unexpected identity or state at {url}")
    row.update(url=url, node_id=identity)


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
        print(f"Verified #{number} -> {row['url']} ({row['state']})", flush=True)
    if inventory():
        raise SystemExit("Source still contains issues. Rerun to reconcile.")
    if len({row["node_id"] for row in rows.values()}) != len(rows):
        raise SystemExit("Duplicate destination issue. Refusing archive.")
    if args.archive:
        verify_push()
        run("gh", "repo", "archive", SOURCE, "--yes")
        if not api(f"repos/{SOURCE}")["archived"]:
            raise SystemExit("Archive status could not be verified.")


if __name__ == "__main__":
    main()
