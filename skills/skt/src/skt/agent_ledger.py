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
# For a detected agent error: skt itself was wrong (bug_attribution.md §6a, a red
# that was never a defect in the subject). It stays recorded, against skt.
INSTRUMENT = "instrument"
COUNTERS = ("attempts", "tokens", "proposed", "agent_errors", "instrument_errors", "misses", "pending",
            *DISPOSITIONS, "gaps_confirmed", "batch_accepted", "batch_rejected", "saves", "mistakes")


def error_ids(item):
    """Addressable ids for the errors skt detected in one attempt."""
    return [f"{item.get('attempt')}-E{n}" for n in range(1, len(item.get("agent_errors") or []) + 1)]


def miss_ids(item):
    """Addressable ids for the misses recorded against one attempt, so a wrong one can be refuted."""
    return [f"{item.get('attempt')}-M{n}" for n in range(1, len(item.get("misses") or []) + 1)]
CHANNEL = {"regress": "test-graph", "review": "independent-review"}


def ledger_path(start="."):
    from .regress import common_dir
    return common_dir(start) / "skt-agent" / "ledger.jsonl"


def append(event, start="."):
    path = ledger_path(start)
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **event}
    with path.open("a+b") as handle:
        # A crash mid-append leaves a partial last line; start on a fresh one so
        # this event is not glued onto it and lost with it.
        handle.seek(0, 2)
        if handle.tell():
            handle.seek(-1, 2)
            if handle.read(1) != b"\n":
                handle.write(b"\n")
        handle.write((json.dumps(event, sort_keys=True) + "\n").encode())


CHANNELS = ("test-graph", "the-suite", "tlc", "operator-running-a-shipped-instrument",
            "operator-doing-the-work", "operator-running-own-instrument", "cross-implementation",
            "census", "independent-review", "blind-judges", "UNDECIDED")   # bug_attribution.md §4.1


def read(start="."):
    """The ledger's events. Unreadable lines are skipped, with a warning on stderr."""
    path = ledger_path(start)
    if not path.is_file():
        return []
    events, damaged = [], []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        try:
            item = json.loads(line)
        except ValueError:
            item = None
        if isinstance(item, dict):
            events.append(item)
        elif line.strip():
            damaged.append(number)
    if damaged:
        print(f"WARNING: {path} has {len(damaged)} unreadable line(s) ({damaged[:5]}); "
              "an event on them is not counted", file=sys.stderr)
    return events


def provenance(plan, episode):
    """Who produced the output: enough to reproduce or discount it."""
    settings = (plan or {}).get("settings") or {}
    # meta-harness reports usage in the episode summary; `usage` is usually null.
    summary = episode.get("summary") if isinstance(episode.get("summary"), dict) else {}
    usage = episode.get("usage") if isinstance(episode.get("usage"), dict) else {}
    tokens = (summary.get("tokens") or {}).get("total") if isinstance(summary.get("tokens"), dict) else None
    cost = (summary.get("cost") or {}).get("amount") if isinstance(summary.get("cost"), dict) else None
    return {"model": settings.get("model"), "profile": (plan or {}).get("profile"),
            "transport": settings.get("transport"), "executionId": episode.get("executionId"),
            "outcome": episode.get("outcome"), "durationMillis": episode.get("durationMillis"),
            "tokens": tokens or usage.get("total_tokens") or usage.get("totalTokens"), "cost_usd": cost}


def unique_attempt(role, attempt, start="."):
    """``attempt``, or ``attempt.<k>`` when the ledger already holds that name.

    A regress run id is reused once `skt regress close` has removed its state
    (the default id is the commit), so `<id>-<n>` recurs. Every attempt, and so
    every row id derived from it, must stay addressable for `dispose` and `miss`.
    """
    taken = {item.get("attempt") for item in read(start) if item.get("event") == "attempt" and item.get("role") == role}
    name, k = attempt, 1
    while name in taken:
        k += 1
        name = f"{attempt}.{k}"
    return name


def record_attempt(role, attempt, verdict, rows, errors, origin, start=".", **extra):
    append({"event": "attempt", "role": role, "attempt": attempt, "verdict": verdict,
            "channel": CHANNEL.get(role), "rows": rows, "agent_errors": errors, **origin, **extra}, start)


def summarize(events, role=None):
    """Fold the event stream into per-attempt and per-(role, model) records.

    A run id can be reused once `skt regress close` has removed its state, so
    attempt and row ids are not unique over the ledger's life. Each owner event
    therefore binds to the attempt that held that id when it was written, and
    an old run's verdicts never carry over to a new run.
    """
    attempts, owner, current, holder = {}, {}, {}, {}
    for seq, item in enumerate(events):
        kind = item.get("event")
        key = (item.get("role"), item.get("attempt"))
        if kind == "attempt":
            attempts[seq] = dict(item, misses=[], decision=None)
            current[key] = seq
            for row_id in [row.get("id") for row in item.get("rows") or []] + error_ids(item):
                holder[row_id] = seq
        elif kind == "disposition" and item.get("row") in holder:
            owner[(holder[item["row"]], item["row"])] = item
        elif kind == "miss" and key in current:
            attempts[current[key]]["misses"].append(item)
            holder[miss_ids(attempts[current[key]])[-1]] = current[key]
        elif kind == "decision" and key in current:
            attempts[current[key]]["decision"] = item.get("value")
    totals = defaultdict(lambda: dict.fromkeys(COUNTERS, 0))
    for seq, item in attempts.items():
        who = item.get("role")
        if role and who != role:
            continue
        t = totals[(who, item.get("model"))]
        t["attempts"] += 1
        t["tokens"] += item.get("tokens") or 0
        t["proposed"] += len(item.get("rows") or [])
        for error_id in error_ids(item):
            wrong = (owner.get((seq, error_id)) or {}).get("value") == INSTRUMENT
            t["instrument_errors" if wrong else "agent_errors"] += 1
        t["misses"] += sum((owner.get((seq, miss_id)) or {}).get("value") != "refuted" for miss_id in miss_ids(item))
        if item["decision"]:
            t[f"batch_{item['decision']}"] += 1
        for row in item.get("rows") or []:
            value = (owner.get((seq, row.get("id"))) or {}).get("value", "pending")
            t[value] += 1
            if row.get("kind") == "BLIND" and value == "confirmed":
                t["gaps_confirmed"] += 1   # a real coverage hole, not a defect found
    for t in totals.values():
        t["saves"] = t["confirmed"] - t["gaps_confirmed"]
        t["mistakes"] = t["refuted"] + t["agent_errors"]
    return attempts, owner, totals


def _print(attempts, owner, totals, role):
    if not attempts:
        print("no workflow-agent attempts recorded")
        return
    for seq, item in attempts.items():
        who, name = item.get("role"), item.get("attempt")
        if role and who != role:
            continue
        print(f"{who:<7} {name:<28} {item.get('verdict') or '?':<11} {item.get('model')}"
              f"  rows={len(item.get('rows') or [])} errors={len(item.get('agent_errors') or [])}"
              f"  misses={len(item['misses'])}" + (f"  batch={item['decision']}" if item["decision"] else ""))
        for row in item.get("rows") or []:
            value = (owner.get((seq, row.get("id"))) or {}).get("value", "pending")
            print(f"    {value:<10} {row.get('id')}  {row.get('kind', 'CATCH')}  {str(row.get('area') or '')[:70]}")
        for error_id, error in zip(error_ids(item), item.get("agent_errors") or []):
            label = "SKT-WRONG " if (owner.get((seq, error_id)) or {}).get("value") == INSTRUMENT else "AGENT-ERROR"
            print(f"    {label} {error_id}  {error[:100]}")
        for miss_id, miss in zip(miss_ids(item), item["misses"]):
            label = "NOT-MISSED" if (owner.get((seq, miss_id)) or {}).get("value") == "refuted" else "MISSED    "
            print(f"    {label} {miss_id}  caught by {miss.get('channel')}: {str(miss.get('note'))[:80]}")
    print()
    print(f"{'role':<7} {'model':<24} attempts saves mistakes(refuted+errors) duplicate pending misses tokens skt-wrong")
    for (who, model), t in sorted(totals.items(), key=lambda kv: (kv[0][0] or "", kv[0][1] or "")):
        print(f"{who:<7} {str(model):<24} {t['attempts']:>8} {t['saves']:>5} "
              f"{t['mistakes']:>8} ({t['refuted']}+{t['agent_errors']}) {t['duplicate']:>9} "
              f"{t['pending']:>7} {t['misses']:>6} {t['tokens']:>6} {t['instrument_errors']:>9}")
    if any(t["pending"] for t in totals.values()):
        print("\npending rows count as neither: skt agent dispose <row-id> confirmed|refuted|duplicate")


def findings_command(args):
    attempts, owner, totals = summarize(read(), args.role)
    if args.json:
        print(json.dumps({"attempts": [v for v in attempts.values()
                                       if not args.role or v.get("role") == args.role],
                          "dispositions": [d for d in owner.values() if not args.role or d.get("role") == args.role],
                          "totals": [{"role": k[0], "model": k[1], **v} for k, v in totals.items()]},
                         indent=2, default=str))
    else:
        _print(attempts, owner, totals, args.role)
    return 0


def dispose_command(args):
    attempts, _, _ = summarize(read())
    # The latest attempt holding this id: the one `skt agent findings` shows last.
    known = {row.get("id"): (item.get("role"), item.get("attempt"))
             for item in attempts.values() for row in item.get("rows") or []}
    errors = {error_id: (item.get("role"), item.get("attempt"))
              for item in attempts.values() for error_id in error_ids(item)}
    misses = {miss_id: (item.get("role"), item.get("attempt"))
              for item in attempts.values() for miss_id in miss_ids(item)}
    if args.row in misses:
        if args.value != "refuted":
            print(f"error: {args.row} is a recorded miss; the only verdict on it is `refuted` "
                  "(it was not a defect, or not inside what the agent covered)", file=sys.stderr)
            return 2
        known = misses
    elif args.row in errors:
        if args.value != INSTRUMENT:
            print(f"error: {args.row} is an error skt detected; the only verdict on it is `{INSTRUMENT}` "
                  "(skt was wrong, not the agent)", file=sys.stderr)
            return 2
        known = errors
    elif args.value == INSTRUMENT:
        print(f"error: `{INSTRUMENT}` applies only to a detected error (<attempt>-E<n>)", file=sys.stderr)
        return 2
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
    if (args.role, args.attempt) not in {(i.get("role"), i.get("attempt")) for i in attempts.values()}:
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
    dispose.add_argument("value", choices=(*DISPOSITIONS, INSTRUMENT),
                         help="confirmed: a real defect nobody else had (a save); refuted: wrong "
                              "(an agent mistake); duplicate: real, but another channel already had it; "
                              "instrument: for a detected error (<attempt>-E<n>), skt was wrong, not the agent; "
                              "refuted on a miss (<attempt>-M<n>) withdraws it")
    dispose.add_argument("--note")
    dispose.set_defaults(agent_command=dispose_command)
    miss = verbs.add_parser("miss", help="record a defect found later inside what an agent had covered")
    miss.add_argument("role")
    miss.add_argument("attempt", help="attempt name, as `skt agent findings` prints it")
    miss.add_argument("--channel", required=True, choices=CHANNELS,
                      help="the channel that did catch it (bug_attribution.md §4.1)")
    miss.add_argument("--note", required=True, help="what was missed")
    miss.add_argument("--row", help="the ledger row id of the later CATCH, if filed")
    miss.set_defaults(agent_command=miss_command)
