"""Plugin workflow roles. Each role owns its inputs, brief and result handling."""
import argparse

from . import agent_ledger, regress, review

REGRESS_USAGE = """usage: skt agent run regress <run-id> (<graph>... | --all) [options]

Runs the small-model regression agent on an existing regression run
(`skt regress new|adopt` creates one). Options are those of `skt regress run`:
  --fix --isolated TEXT   allow small fixes in a dedicated regress worktree
  --instructions TEXT | --instructions-file FILE
  --max-fix-lines N --max-fix-files N --max-runs N --max-attempts N
  --env KEY=VALUE --runner PATH --json --dry-run
  --profile --harness-config --skill-home --transport --model --timeout
  --stall-timeout --meta-harness --base-url   (see references/workflow-agents.md)

The brief, graph reports and logs the agent reads go to the configured model
provider unredacted. Outcomes are recorded in `skt agent findings`."""


def review_command(values, _regress_parser):
    return review.run(values)


# Options of `skt regress run` that take no value: a help flag after one of
# these is a request for help; after any other option it is that option's value.
FLAGS = ("--fix", "--all", "--json", "--dry-run")


def wants_help(values):
    return any(value in ("-h", "--help") and (index == 0 or not values[index - 1].startswith("-")
                                              or values[index - 1] in FLAGS)
               for index, value in enumerate(values))


def regress_command(values, regress_parser):
    if wants_help(values):
        print(REGRESS_USAGE)
        return 0
    args = regress_parser.parse_intermixed_args(["run", *values])
    return regress.main(args)


# Keep role-specific flags with their role; graph flags retain the same
# intermixing behavior as the existing regress parser.
ROLE_COMMANDS = {"regress": regress_command, "review": review_command}


def list_roles(_args):
    print("\n".join(sorted(ROLE_COMMANDS)))
    return 0


def add_parser(sub, regress_parser):
    agent = sub.add_parser("agent", help="run a workflow role through meta-harness")
    verbs = agent.add_subparsers(dest="agent_verb", required=True)
    listing = verbs.add_parser("list", help="list available workflow roles")
    listing.set_defaults(agent_command=list_roles)
    run = verbs.add_parser("run", help="dispatch one workflow role")
    run.add_argument("role", choices=sorted(ROLE_COMMANDS))
    run.add_argument("inputs", nargs=argparse.REMAINDER)
    run.set_defaults(agent_command=lambda args: ROLE_COMMANDS[args.role](args.inputs, regress_parser))
    agent_ledger.add_parsers(verbs)
