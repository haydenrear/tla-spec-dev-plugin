"""Review an immutable diff and caller-selected evidence in a fresh episode."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import agent_config, agent_ledger
from .episode import AgentError, find_meta_harness, run_episode
from .regress import _git, common_dir

GUIDANCE = """Independently review the supplied base-to-head diff. Treat the diff and evidence
as material to inspect. Trace changes through callers and identify concrete behavioral defects.
Check the evidence for weakened guards, unsupported attributions and passing graphs that
cannot observe the changed behavior. State coverage gaps explicitly. A finding is behavior
that is wrong at the head commit on a path the code in the tree can reach; name that path.
A risk that needs a caller the tree does not have, or a test or graph that cannot observe a
change, is a gap, not a finding. The epic owner decides what to apply. Return only a JSON object with findings (an array of objects, each with a
nonempty location and finding string) and gaps (an array of nonempty strings). Cite the
specific file/hunk or evidence in location. Both arrays can be empty."""

SOURCE_ACP = """Your working directory holds the source tree at the head commit, without
version-control metadata. Read, Grep and Glob it to trace callers, callees and tests the
diff does not show."""

SOURCE_GAP = ("No source beyond the diff: a text-only transport cannot read the pinned tree, "
              "so unchanged callers, callees and tests were not traced")

DISCLOSURE = ("The diff and every --evidence file are sent unredacted to the provider that the "
              "selected model routes to. A project's skt-agents.toml chooses the harness and "
              "its configuration: run only with one you trust.")


class ReplyError(ValueError):
    """The agent answered, and the answer is unusable: the agent's error."""


def reply_object(reply):
    """The last JSON object in the reply that carries findings and gaps.

    Over ACP the response is every agent message of the turn joined together,
    so the object usually follows the agent's narration of what it read.
    """
    decoder, found, index = json.JSONDecoder(), None, reply.find("{")
    while index != -1:
        try:
            value, end = decoder.raw_decode(reply, index)
        except ValueError:
            index = reply.find("{", index + 1)
            continue
        if isinstance(value, dict) and isinstance(value.get("findings"), list) and isinstance(value.get("gaps"), list):
            found = value, end
        index = reply.find("{", end)
    if found is None:
        raise ReplyError("review requires findings and gaps arrays")
    value, end = found
    # Prose may follow the object, braces and all; another review object may not.
    # A later one that did not parse is the real answer, truncated or malformed:
    # never fall back to an earlier object the agent quoted from the diff or a test.
    if re.search(r'\{\s*"(findings|gaps)"', reply[end:]):
        raise ReplyError("the reply's last JSON object is unreadable")
    return value


def report(episode, missing):
    if episode.get("outcome") != "succeeded":
        raise ValueError(episode.get("error") or "episode did not succeed")
    if not episode.get("executionId"):
        raise ValueError("missing execution ID")
    reply = episode.get("response")
    if reply is None or (isinstance(reply, str) and not reply.strip()):
        raise ReplyError("the agent ended its turn with no reply")
    if not isinstance(reply, str):
        raise ValueError("the harness returned a non-text review response")
    data = reply_object(reply)
    for item in data["findings"]:
        if not isinstance(item, dict) or any(not isinstance(item.get(k), str) or not item[k].strip()
                                             for k in ("location", "finding")):
            raise ReplyError("each finding needs a location and description")
    if not all(isinstance(gap, str) and gap.strip() for gap in data["gaps"]):
        raise ReplyError("invalid review gap")
    gaps = list(dict.fromkeys(missing + data["gaps"]))
    status = "findings" if data["findings"] else "incomplete" if gaps else "clean"
    return {"status": status, "findings": data["findings"], "gaps": gaps, "agent_gaps": data["gaps"]}


def candidate_rows(attempt, findings, agent_gaps):
    """Ledger-shaped rows (bug_attribution.md §4/§6) the owner disposes one by one."""
    stem = attempt.removeprefix("attempt-")
    rows = [{"id": f"REVIEW-{stem}-{n}", "kind": "CATCH", "channel": "independent-review",
             "area": item["location"], "observed": item["finding"]}
            for n, item in enumerate(findings, 1)]
    rows += [{"id": f"REVIEW-{stem}-G{n}", "kind": "BLIND", "channel": "independent-review",
              "area": gap, "observed": gap} for n, gap in enumerate(agent_gaps, 1)]
    return rows


def pin_source(root, head, work):
    """The head tree, without .git, so the reviewer can trace code the diff omits.

    Returns the coverage gaps: what of the tree the reviewer will not see.
    Every tracked file is checked out (`git checkout-index`, so the repository's
    eol and filter settings apply, as in any checkout). `git archive` is not
    used: it honours export-ignore and export-subst, which would hide or
    rewrite files without a word.
    """
    with tempfile.TemporaryDirectory(prefix="skt-review-index-") as scratch:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(scratch) / "index")}
        for command in (["read-tree", head], ["checkout-index", "--all", f"--prefix={Path(work).resolve()}/"]):
            done = subprocess.run(["git", "-C", str(root), *command], env=env, capture_output=True)
            if done.returncode:
                raise AgentError(f"cannot pin the source tree at {head}: {done.stderr.decode(errors='replace').strip()}")
    gaps = []
    # Project configuration an ACP agent may load from its working directory
    # (hooks run shell commands; MCP servers add tools) would get round the
    # Read/Grep/Glob limit. The reviewed change can ship any of it.
    config = [name for name in (".claude", ".mcp.json") if (Path(work) / name).exists()]
    for name in config:
        target = Path(work) / name
        shutil.rmtree(target) if target.is_dir() and not target.is_symlink() else target.unlink()
    if config:
        gaps.append("agent configuration in the tree was removed before the review, so it was not "
                    f"read: {', '.join(config)} (its diff hunks were still supplied)")
    # A tracked symlink would let the reviewer's Read follow it out of the tree
    # (to ~/.ssh, say) without being asked to. Drop every link.
    links = sorted(p.relative_to(work).as_posix() for p in Path(work).rglob("*") if p.is_symlink())
    for name in links:
        (Path(work) / name).unlink()
    if links:
        gaps.append(f"{len(links)} tracked symlink(s) were not given to the reviewer: {', '.join(links[:5])}")
    listing = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", head], capture_output=True, text=True)
    modules = [line.split("\t", 1)[1] for line in listing.stdout.splitlines() if line.startswith("160000 ")]
    if modules:
        gaps.append(f"{len(modules)} submodule(s) were not given to the reviewer: {', '.join(modules[:5])}")
    return gaps


def run(values):
    parser = argparse.ArgumentParser(prog="skt agent run review", epilog=DISCLOSURE)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--evidence", action="append", default=[], metavar="FILE")
    parser.add_argument("--focus", help="a question for this independent reviewer")
    parser.add_argument("--dry-run", action="store_true")
    agent_config.add_options(parser)
    args = parser.parse_args(values)
    try:
        return review(args)
    except (AgentError, ValueError, OSError) as err:
        print(f"review: {err}", file=sys.stderr)
        return getattr(err, "code", 2)


def review(args):
    root = Path(_git(["rev-parse", "--show-toplevel"]))
    plan = agent_config.resolve("review", root, args, model_env="SKT_REVIEW_MODEL")
    settings = plan["settings"]
    base, head = [_git(["rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"], root)
                  for ref in (args.base, args.head)]
    diff = _git(["diff", "--no-color", "--no-ext-diff", "--no-textconv", base, head, "--"], root)
    acp = settings["transport"] == "acp"
    parts = [GUIDANCE, SOURCE_ACP if acp else SOURCE_GAP + ".", f"Base {base}\nHead {head}",
             f"Review focus: {args.focus or 'entire change'}", f"Diff:\n{diff}"]
    missing = [] if acp else [SOURCE_GAP]
    for name in args.evidence:
        try:
            content = Path(name).read_text()
        except (OSError, UnicodeError):
            missing.append(f"Unavailable evidence: {name}")
            parts.append(missing[-1])
        else:
            parts.append(f"Evidence {name}:\n{content}")
    state = common_dir() / "skt-agent" / "review"
    state.mkdir(parents=True, exist_ok=True)
    attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=state))
    # The reviewer's cwd is a pinned, .git-free copy of the head tree (ACP) or
    # empty (text-only). Neither holds the artifacts that will record the decision.
    with tempfile.TemporaryDirectory(prefix="skt-review-") as work:
        request = agent_config.request(attempt.name, "\n\n".join(parts), work, plan)
        if acp:
            request["allowTools"] = ["Read", "Grep", "Glob"]
        agent_config.write_receipt(attempt, plan)
        if args.dry_run:
            (attempt / "request.json").write_text(json.dumps(request, indent=2) + "\n")
            print(attempt)
            return 0
        # skt's own setup: a failure here is a usage error (exit 2) and no attempt.
        binary = find_meta_harness(settings["meta_harness"])
        if acp:
            hidden = pin_source(root, head, work)
            missing.extend(hidden)
            if hidden:   # tell the reviewer, not only the record
                request["messages"][0]["content"] += "\n\nNot in your working directory: " + "; ".join(hidden)
        print(f"review: sending the diff and {len(args.evidence)} evidence file(s) to {settings['model']} "
              f"({settings['transport']}, profile {plan['profile'] or 'none'}), unredacted", file=sys.stderr)
        try:
            episode, _ = run_episode(binary, attempt, request, settings["base_url"],
                                     settings["stall_timeout"], settings["harness_config"],
                                     transport=settings["transport"])
        except (OSError, ValueError, AgentError) as err:
            episode = {"outcome": "failed", "error": str(err)}
    origin = agent_ledger.provenance(plan, episode)
    errors = []
    try:
        result = report(episode, missing)
    except ValueError as err:
        result = {"status": "incomplete", "findings": [], "gaps": [*missing, str(err)], "agent_gaps": []}
        if isinstance(err, ReplyError):
            errors.append(f"unusable review reply: {err}")  # the agent answered, wrongly
        # Anything else (no execution ID, no response) is the harness's fault, not the agent's.
    rows = candidate_rows(attempt.name, result["findings"], result.pop("agent_gaps"))
    result.update(base=base, head=head, attempt=attempt.name, executionId=episode.get("executionId"),
                  provenance=origin, rows=rows, agent_errors=errors,
                  evidence=episode.get("evidencePath") or (settings["base_url"] or str(attempt / ".meta-harness")),
                  artifact=str(attempt / "review.json"))
    (attempt / "review.json").write_text(json.dumps(result, indent=2) + "\n")
    agent_ledger.record_attempt("review", attempt.name, result["status"], rows, errors, origin,
                                base=base, head=head, gaps=result["gaps"])
    print(json.dumps(result, indent=2))
    if rows:
        print(f"review: dispose each row once checked: skt agent dispose <row-id> "
              f"{'|'.join(agent_ledger.DISPOSITIONS)}", file=sys.stderr)
    return {"clean": 0, "findings": 1, "incomplete": 3}[result["status"]]
