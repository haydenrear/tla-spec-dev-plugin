"""What workflow subagents proposed, got wrong and missed, and what the owner decided.

One append-only JSON-lines file per repository, in the git common directory, so it
outlives `skt regress close` and every worktree. Episodes append `attempt` events;
the owner appends `disposition`, `decision` and `miss` events. Nothing is rewritten:
a later disposition of the same row supersedes the earlier one when counted.

The counts this answers, per role and model:
  saves     findings the owner confirmed and no other channel already had
  mistakes  findings the owner refuted, plus errors skt detected in the agent's
            own output (a red left unattributed, a claim the reports contradict,
            an attribution row that cites nothing verifiable, an unreadable reply)
  misses    defects a later channel found inside what the agent had covered
"""
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

DISPOSITIONS = ("confirmed", "refuted", "duplicate")
COUNTERS = ("attempts", "tokens", "proposed", "agent_errors", "misses", "pending", *DISPOSITIONS,
            "batch_accepted", "batch_rejected", "saves", "mistakes")
CHANNEL = {"regress": "test-graph", "review": "independent-review"}


def ledger_path(start="."):
    from .regress import common_dir
    return common_dir(start) / "skt-agent" / "ledger.jsonl"


def append(event, start="."):
    path = ledger_path(start)
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **event}
    with path.open("a") as handle:
        handle.write(json.dumps(event, sort_keys=True) + "\n")


def read(start="."):
    path = ledger_path(start)
    if not path.is_file():
        return []
    events = []
    for line in path.read_text().splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue  # a torn final line from an interrupted write
        if isinstance(item, dict):
            events.append(item)
    return events


def provenance(plan, episode):
    """Who produced the output: enough to reproduce or discount it."""
    settings = (plan or {}).get("settings") or {}
    usage = episode.get("usage") if isinstance(episode.get("usage"), dict) else {}
    return {"model": settings.get("model"), "profile": (plan or {}).get("profile"),
            "transport": settings.get("transport"), "executionId": episode.get("executionId"),
            "outcome": episode.get("outcome"), "durationMillis": episode.get("durationMillis"),
            "tokens": usage.get("total_tokens") or usage.get("totalTokens")}


def record_attempt(role, attempt, verdict, rows, errors, origin, start=".", **extra):
    append({"event": "attempt", "role": role, "attempt": attempt, "verdict": verdict,
            "channel": CHANNEL.get(role), "rows": rows, "agent_errors": errors, **origin, **extra}, start)


def summarize(events, role=None):
    """Fold the event stream into per-attempt and per-(role, model) records."""
    attempts, owner = {}, {}
    for item in events:
        kind = item.get("event")
        if kind == "attempt":
            attempts[(item.get("role"), item.get("attempt"))] = dict(item, misses=[], decision=None)
        elif kind == "disposition":
            owner[item.get("row")] = item
    rows_of = {}
    for key, item in attempts.items():
        for row in item.get("rows") or []:
            rows_of[row.get("id")] = key
    for item in events:
        key = (item.get("role"), item.get("attempt"))
        if item.get("event") == "miss" and key in attempts:
            attempts[key]["misses"].append(item)
        elif item.get("event") == "decision" and key in attempts:
            attempts[key]["decision"] = item.get("value")
    # Every counter is present, zero included: an absent key would read as "unknown".
    totals = defaultdict(lambda: dict.fromkeys(COUNTERS, 0))
    for (who, _), item in attempts.items():
        if role and who != role:
            continue
        t = totals[(who, item.get("model"))]
        t["attempts"] += 1
        t["tokens"] += item.get("tokens") or 0
        t["proposed"] += len(item.get("rows") or [])
        t["agent_errors"] += len(item.get("agent_errors") or [])
        t["misses"] += len(item["misses"])
        if item["decision"]:
            t[f"batch_{item['decision']}"] += 1
        for row in item.get("rows") or []:
            t[(owner.get(row.get("id")) or {}).get("value", "pending")] += 1
    for t in totals.values():
        t["saves"] = t["confirmed"]
        t["mistakes"] = t["refuted"] + t["agent_errors"]
    return attempts, owner, totals


def _print(attempts, owner, totals, role):
    if not attempts:
        print("no workflow-agent attempts recorded")
        return
    for (who, name), item in sorted(attempts.items(), key=lambda kv: kv[1].get("at", "")):
        if role and who != role:
            continue
        print(f"{who:<7} {name:<28} {item.get('verdict') or '?':<11} {item.get('model')}"
              f"  rows={len(item.get('rows') or [])} errors={len(item.get('agent_errors') or [])}"
              f"  misses={len(item['misses'])}" + (f"  batch={item['decision']}" if item["decision"] else ""))
        for row in item.get("rows") or []:
            value = (owner.get(row.get("id")) or {}).get("value", "pending")
            print(f"    {value:<10} {row.get('id')}  {row.get('kind', 'CATCH')}  {str(row.get('area') or '')[:70]}")
        for error in item.get("agent_errors") or []:
            print(f"    AGENT-ERROR {error[:110]}")
        for miss in item["misses"]:
            print(f"    MISSED     caught by {miss.get('channel')}: {str(miss.get('note'))[:90]}")
    print()
    print(f"{'role':<7} {'model':<24} attempts saves mistakes(refuted+errors) duplicate pending misses tokens")
    for (who, model), t in sorted(totals.items(), key=lambda kv: (kv[0][0] or "", kv[0][1] or "")):
        print(f"{who:<7} {str(model):<24} {t['attempts']:>8} {t['saves']:>5} "
              f"{t['mistakes']:>8} ({t['refuted']}+{t['agent_errors']}) {t['duplicate']:>9} "
              f"{t['pending']:>7} {t['misses']:>6} {t['tokens']:>6}")
    if any(t["pending"] for t in totals.values()):
        print("\npending rows count as neither: skt agent dispose <row-id> confirmed|refuted|duplicate")


def findings_command(args):
    attempts, owner, totals = summarize(read(), args.role)
    if args.json:
        print(json.dumps({"attempts": [dict(v, role=k[0]) for k, v in attempts.items()
                                       if not args.role or k[0] == args.role],
                          "dispositions": owner,
                          "totals": [{"role": k[0], "model": k[1], **v} for k, v in totals.items()]},
                         indent=2, default=str))
    else:
        _print(attempts, owner, totals, args.role)
    return 0


def dispose_command(args):
    attempts, _, _ = summarize(read())
    known = {row.get("id"): key for key, item in attempts.items() for row in item.get("rows") or []}
    if args.row not in known:
        print(f"error: no recorded subagent row {args.row!r}; `skt agent findings` lists them", file=sys.stderr)
        return 2
    role, attempt = known[args.row]
    append({"event": "disposition", "row": args.row, "role": role, "attempt": attempt,
            "value": args.value, "note": args.note})
    print(f"{args.row}: {args.value}")
    return 0


def miss_command(args):
    attempts, _, _ = summarize(read())
    if (args.role, args.attempt) not in attempts:
        print(f"error: no recorded {args.role} attempt {args.attempt!r}; `skt agent findings` lists them",
              file=sys.stderr)
        return 2
    append({"event": "miss", "role": args.role, "attempt": args.attempt,
            "channel": args.channel, "note": args.note, "ledger_row": args.row})
    print(f"recorded a miss against {args.role} {args.attempt}")
    return 0


def add_parsers(verbs):
    findings = verbs.add_parser("findings", help="what workflow agents proposed, got wrong and missed")
    findings.add_argument("--role")
    findings.add_argument("--json", action="store_true")
    findings.set_defaults(agent_command=findings_command)
    dispose = verbs.add_parser("dispose", help="record the owner's verdict on one subagent finding")
    dispose.add_argument("row", help="row id, as `skt agent findings` prints it")
    dispose.add_argument("value", choices=DISPOSITIONS,
                         help="confirmed: a real defect nobody else had (a save); refuted: wrong "
                              "(an agent mistake); duplicate: real, but another channel already had it")
    dispose.add_argument("--note")
    dispose.set_defaults(agent_command=dispose_command)
    miss = verbs.add_parser("miss", help="record a defect found later inside what an agent had covered")
    miss.add_argument("role")
    miss.add_argument("attempt", help="attempt name, as `skt agent findings` prints it")
    miss.add_argument("--channel", required=True, help="the channel that did catch it (bug_attribution.md §4.1)")
    miss.add_argument("--note", required=True, help="what was missed")
    miss.add_argument("--row", help="the ledger row id of the later CATCH, if filed")
    miss.set_defaults(agent_command=miss_command)
