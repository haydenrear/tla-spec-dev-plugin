"""skt command-line entry point.

Deliberately stdlib-only: the skill-script installer runs this file with
the system python3 (no venv), so nothing here may import beyond the
standard library until the install path grows a venv.
"""

from __future__ import annotations

import argparse
import sys

# A SECOND COPY, and it has to be one. `from . import __version__` would
# import the package __init__, which imports .artifacts -- breaking the
# stdlib-only contract in this module's docstring, under which the
# installer runs this file with the system python3 and no venv. So the
# literal stays, and `test_the_two_version_literals_agree` fails when it
# drifts from the package's: this bump missed it, and `skt --version`
# said 0.6.0 while the package said 0.7.0 with every test green.
__version__ = "0.8.2"

# Subcommand -> (implementing ticket, issue URL) for honest stubs.
# Empty since SKT-5; kept for future subcommands landing across tickets.
_PENDING: dict[str, tuple[str, str]] = {}

NOT_IMPLEMENTED_EXIT = 2


def _stub(name: str) -> int:
    ticket, issue = _PENDING[name]
    print(
        f"skt {name}: not implemented yet — lands with {ticket} ({issue})",
        file=sys.stderr,
    )
    return NOT_IMPLEMENTED_EXIT


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="skt",
        description=(
            "Skill-lifecycle CLI: startup disclosure of loaded skills/plugins, "
            "home tier and epic/ticket state; new-version, sync-with-root, unit-error "
            "and stale-artifact notifications; per-artifact rebuilds; worktree "
            "change management."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"skt {__version__}"
    )
    sub = parser.add_subparsers(dest="command")

    status = sub.add_parser(
        "status",
        help="startup report: units, plugins, home tier, epic/ticket context (SKT-3)",
    )
    status.add_argument("--json", action="store_true", help="machine-readable output")

    check = sub.add_parser(
        "check",
        help="new-version, sync-with-root, unit-error and stale-artifact notifications",
    )
    check.add_argument("--cached", action="store_true", help="throttled, no-network path")
    check.add_argument("--ttl", type=int, default=900, help="cache freshness window in seconds")
    check.add_argument("--json", action="store_true")

    sync = sub.add_parser(
        "sync",
        help="bring a unit to the revision this home tracks: the skill-project.toml "
        "pin in a project/worktree home, the trunk at root (SKT-4, #181)",
    )
    sync.add_argument("unit", nargs="?")
    sync.add_argument(
        "--trunk",
        action="store_true",
        help="pull the unit's trunk even past a skill-project.toml pin, and name "
        "the pin/lock files that invalidates",
    )

    ticket = sub.add_parser(
        "ticket",
        help="worktree lifecycle: new/close/info via this plugin's scripts/wt, "
        "plus list/sweep over every ticket worktree of the repository",
        # The SHAPE of a call, ahead of the option list. An eval watched an
        # agent guess the argument form and spend a call on the usage error;
        # argparse leads with options, and the verb-then-id order is the part
        # that is actually easy to get wrong.
        epilog=(
            "examples:\n"
            "  skt ticket new OUN-6                     from the derived path\n"
            "  skt ticket new OUN-6 --path ../wt-oun-6  epic mode, declared path\n"
            "  skt ticket new OUN-6 --base HEAD --path ../wt-oun-6\n"
            "  skt ticket close OUN-6                   resolves the path by search\n"
            "  skt ticket list --epic one-unit-one-name\n"
            "  skt ticket closeout apply <id> --accept <digest>   the PR close-out\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    # `closeout` is listed for `--help` only: main() hands `skt ticket closeout ...` to the
    # close-out plan/apply command (MRC-52, owner Q4) before argparse sees it.
    ticket.add_argument("verb", nargs="?", choices=["new", "close", "info", "list", "sweep", "closeout"])
    ticket.add_argument("ticket_id", nargs="?")
    # `close` only. wt_close has carried force/dry_run since it was written;
    # the CLI simply never exposed them, so an agent told to retire a verified
    # worktree had no door at all and reached for `git worktree remove`, which
    # deletes a gitignored home without asking. Exposing them is strictly safer
    # than the workaround they invite.
    ticket.add_argument(
        "--dry-run",
        action="store_true",
        help="close only: run the close-out gate and report, remove nothing. Do this first.",
    )
    ticket.add_argument(
        "--force",
        action="store_true",
        help=(
            "close only: remove the worktree even though the close-out gate refused. "
            "Only after reading the gate's reasons and establishing each one is not real "
            "unpublished work -- a unit superseded by a plugin that ships it under a new "
            "name, or a copy strictly behind its destination. Never to finish faster."
        ),
    )
    # THE POSITIONAL BASE, because the OTHER front door takes one.
    #
    # `wt new <ticket> <base>` is positional and is what git-issue-workflow
    # documents; `skt ticket new` took only `--base`. An agent that had read
    # the skill wrote `skt ticket new TICKET-42 main` and got
    #
    #     skt: error: unrecognized arguments: main
    #
    # -- measured in the ticket-open eval. Two doors onto one lifecycle that
    # disagree about how to spell the same argument is a trap for anyone who
    # learned either one, and the docs teach the spelling that failed.
    ticket.add_argument("base_pos", nargs="?", metavar="BASE",
                        help="base commit or ref, positional -- the same thing "
                             "--base names, accepted so `skt ticket new <ticket> "
                             "<base>` and `wt new <ticket> <base>` agree")
    ticket.add_argument("--base", help="base branch for ticket new")
    ticket.add_argument(
        "--path",
        help="epic mode: create the worktree at this DECLARED path (assignments "
        "name it) with the index-base pinning conventions, instead of wt's "
        "derived path",
    )
    ticket.add_argument(
        "--cache-profile",
        metavar="NAME",
        help="new only: cache profile for the new home, passed to `home clone` -- "
        "full (today's copy, the default) or cheap (every cache class that can be "
        "is a link to the project home's tree, so the home costs almost nothing "
        "and builds nothing). Default: the checkout's skill-project.toml [cache].",
    )
    ticket.add_argument(
        "--cache",
        action="append",
        metavar="CLASS=MODE",
        help="new only, repeatable: one class's mode over the profile. Classes: "
        "skill-script uv-tools npm tools pm. Modes: private shared link lazy none.",
    )
    ticket.add_argument(
        "--epic",
        help="list/sweep: limit to one epic's worktrees, by the slug in its "
        "epic/<slug> branch. Also selects the containment target. Discovered "
        "from the repository when there is exactly one epic branch.",
    )
    ticket.add_argument(
        "--target",
        help="list/sweep: the ref a ticket's commits must be contained in "
        "(default: the resolved epic branch)",
    )
    ticket.add_argument(
        "--into",
        help="close/sweep: the destination home for the `home close-out` gate "
        "(default: the MAIN working tree's .skill-manager)",
    )
    ticket.add_argument(
        "-y", "--yes", action="store_true",
        help="sweep: actually remove. Without it the sweep is a dry run that "
        "prints the plan and changes nothing.",
    )
    ticket.add_argument("--plan", help="Confirm one displayed WTA deletion digest with --yes.")
    ticket.add_argument("--json", action="store_true", help="list/sweep: machine-readable output")

    build_cmd = sub.add_parser(
        "build",
        help="rebuild derived artifacts — one, some, or everything stale (ARTI-10)",
    )
    build_cmd.add_argument(
        "artifacts",
        nargs="*",
        help="artifact ids or short names, e.g. `computeq` or "
        "`cli-shim:skill-script/computeq`. With none, everything stale is built.",
    )
    build_cmd.add_argument("--stale", action="store_true", help="build every stale artifact")
    build_cmd.add_argument(
        "--all", action="store_true",
        help="build every artifact with a producer, stale or not",
    )
    build_cmd.add_argument("--dry-run", action="store_true", help="print what would be built")
    build_cmd.add_argument(
        "--force", action="store_true",
        help="rerun the install even when the recorded fingerprint still matches",
    )
    build_cmd.add_argument(
        "-y", "--yes", action="store_true", help="skip interactive confirmation"
    )
    build_cmd.add_argument("--json", action="store_true")

    # Listed here for `skt --help`; main() hands everything after `moon` to
    # skt.moon untouched, because those arguments are moon's and not skt's.
    sub.add_parser(
        "moon",
        help="run a mono-repo's build targets through the moon version it pins: "
        "`skt moon run <project>:<task>`, from inside its checkout (or --repo <name>)",
        add_help=False,
    )

    repo = sub.add_parser(
        "repo",
        help="the mono-repos this home holds, or one in full: checkout, source roots, "
        "members, build targets and workflows, cache modes. Read from the derived file "
        "skill-manager writes; the how-to is the `mono-repo` skill",
    )
    repo.add_argument("name", nargs="?", help="a mono-repo's name; omit to list them")
    repo.add_argument("--json", action="store_true", help="machine-readable output")

    publish = sub.add_parser(
        "publish", help="guided home-sync + unit-publish for edited skills"
    )
    publish.add_argument("unit", nargs="?")
    publish.add_argument("--check", action="store_true", help="list edited units only; exit 10 if any")
    publish.add_argument("--ticket", help="ticket id for the publish branch (default: inferred from branch)")

    regress = sub.add_parser(
        "regress",
        help="run one commit's test graphs with a small-model agent through "
        "meta-harness, in a worktree of that commit; the verdict is read from the "
        "graph reports, not from the agent",
        epilog=(
            "examples:\n"
            "  skt regress adopt                            run in THIS checkout (the default: no new\n"
            "                                               worktree; it already has its home and setup)\n"
            "  skt regress adopt ../repo-TICKET-12          or in another set-up worktree; close leaves it\n"
            "  skt regress new origin/epic/my-epic --home   a NEW worktree with its own skill home: only\n"
            "                                               for a run that overlaps another or must not\n"
            "                                               touch this checkout (slow, several GiB)\n"
            "  skt regress new <ref> --bare                 a worktree of only what git tracks\n"
            "  skt regress run <id> cliWorkflow sktSurface  run these graphs with the agent\n"
            "  skt regress run <id> --all --model CLAUDE_haiku\n"
            "  skt regress run <id> --all --fix --isolated 'k3d cluster regress-<id>' \\\n"
            "      --env KUBECONFIG=/path/to/private.kubeconfig\n"
            "  skt regress run <id> --all --dry-run         write the brief and request, start nothing\n"
            "  skt regress info <id> | list | close <id>\n"
            "\n"
            "exit codes (run): 0 every graph passed, 1 a graph failed or errored,\n"
            "                  3 not every graph was decided, 4 escalated (a fix bigger\n"
            "                  than the agent may make is needed), 2 usage\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    regress.add_argument("verb", choices=["new", "adopt", "run", "info", "list", "close"])
    regress.add_argument("target", nargs="?", metavar="REF|DIR|ID",
                         help="new: the commit or ref to test; adopt: an existing, set-up worktree "
                         "to run in (default: this checkout); run/info/close: the id `new` or `adopt` printed")
    regress.add_argument("graphs", nargs="*", help="run: graph names (or --all)")
    regress.add_argument("--all", action="store_true", help="run: every registered graph")
    regress.add_argument("--id", help="new, adopt: the id (default: the short sha)")
    regress.add_argument("--path", help="new: where to put the worktree")
    regress.add_argument("--home", action="store_true",
                         help="new: give the worktree its own skill home (what `skt ticket new` does); "
                         "required, or --bare, in a repository whose checkouts carry a home")
    regress.add_argument("--bare", action="store_true",
                         help="new: only what git tracks -- for graphs that need no home, index or setup")
    regress.add_argument("--test-graph-root",
                         help="new: the test graph project, relative to the worktree (default test_graph)")
    _import_sibling("agent_config").add_options(regress)
    regress.add_argument("--runner", help="run: the test-graph run.py (default: resolved)")
    regress.add_argument("--dry-run", action="store_true",
                         help="run: write the brief and the episode request, start nothing")
    regress.add_argument("--fix", action="store_true",
                         help="run: let the agent commit small fixes on regress/<id> and rerun "
                         "until green; needs --isolated")
    regress.add_argument("--isolated", metavar="STATEMENT",
                         help="run: what these graphs touch and why nobody else is on it "
                         "(a private cluster, a scratch namespace, local temp only)")
    regress.add_argument("--env", action="append", metavar="KEY=VALUE",
                         help="run: environment for the agent, repeatable (KUBECONFIG=... for the private cluster)")
    regress.add_argument("--max-fix-lines", type=int, default=60,
                         help="run: changed lines the agent's fixes may total before the run is escalated (default 60)")
    regress.add_argument("--max-fix-files", type=int, default=4,
                         help="run: files the agent's fixes may touch (default 4)")
    regress.add_argument("--max-runs", type=int, default=8,
                         help="run: times the agent may run one graph, resumes included (default 8)")
    regress.add_argument("--max-attempts", type=int, default=3,
                         help="run: fixes the agent is told it may try for one node before it "
                         "escalates (default 3)")
    regress.add_argument("--instructions", metavar="TEXT",
                         help="run: notes for the agent (hints, context, tighter limits); quoted in "
                         "the brief and ranked below every rule in it")
    regress.add_argument("--instructions-file", metavar="PATH",
                         help="run: the same, read from a file")
    decision = regress.add_mutually_exclusive_group()
    decision.add_argument("--accept", metavar="DIGEST", help="close: apply the inspected batch from the owner checkout")
    decision.add_argument("--reject", metavar="DIGEST", help="close: record rejection and retain evidence")
    regress.add_argument("--yes", action="store_true")
    regress.add_argument("--plan", help="Digest of the reviewed regression checkout deletion.")
    regress.add_argument("--keep-state", action="store_true",
                         help="close: remove the worktree, keep the results")
    regress.add_argument("--json", action="store_true", help="run: machine-readable result")
    # Kept so main() can parse `regress` on its own: its flags mix with
    # positionals (`run <id> --fix --isolated x graphA graphB`), which a
    # subparser reached through the parent cannot parse on Python 3.11/3.12.
    parser.regress_parser = regress
    # Listed for `skt --help` only: main() intercepts `wta` before argparse.
    sub.add_parser(
        "wta",
        help="the worktree engine: `skt wta <verb>` runs the home's wta (exit code is "
        "wta's); `skt wta explain <case>` prints a catalog entry (MRC-33)",
        add_help=False,
    )
    sub.add_parser(
        "close-out",
        help="announce, then confirm: `skt close-out --worktree <path>` (or --home <home>) runs "
        "`wta close-out`, which deletes nothing and prints the set with the exact `--yes --plan "
        "<digest>` command that confirms it (MRC-50). Not `skt ticket closeout`, which closes a ticket's PR",
        add_help=False,
    )
    _import_sibling("agents").add_parser(sub, regress)
    _import_sibling("closeout").add_parser(sub)

    return parser


def _import_sibling(name: str):
    """Import a package sibling whether run as a package or a bare script.

    The skill-script installer execs this file directly with the system
    python3, so relative imports need a bootstrapped sys.path.
    """
    if __package__:
        import importlib

        return importlib.import_module(f".{name}", package=__package__)
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import importlib

    return importlib.import_module(f"skt.{name}")



# The shape of each ticket verb, keyed by verb. `skt ticket new --help` is what
# an agent reaches for when it wants to know what `new` takes; argparse answers
# a flat `ticket` parser there, listing every flag of all five verbs with
# "list/sweep:" and "epic mode:" prefixes scattered through them. Measured in
# the epic-provisioning eval: the agent asked, got the wall, and guessed anyway.
#
# Intercepted rather than modelled as nested subparsers on purpose. Nesting
# would fix the help and break call shapes that work today -- `skt ticket
# --epic X list` puts the flag before the verb, and a subparser cannot see a
# flag that belongs to its parent.
TICKET_VERB_HELP = {
    "new": (
        "usage: skt ticket new <ticket> [<base>] [--base <ref>] [--path <dir>]\n"
        "                      [--cache-profile <name>] [--cache <class>=<mode>]...\n"
        "\n"
        "Create the worktree AND its own Skill Manager home, in one command,\n"
        "rolled back together if the bootstrap fails.\n"
        "\n"
        "  <ticket>        the ticket id; the branch becomes feature/<ticket>\n"
        "  <base>          the base, positionally -- the same thing --base\n"
        "                  names. Accepted so this and `wt new <ticket>\n"
        "                  <base>` agree; --base wins if you give both.\n"
        "  --base <ref>    commit or ref to branch from. Resolve it FIRST and\n"
        "                  pass the SHA in epic mode -- a bare epic/<slug>\n"
        "                  names the local ref, which a server-side merge does\n"
        "                  not move. Must exist here; skt refuses rather than\n"
        "                  guessing.\n"
        "  --path <dir>    epic mode: put the worktree at this DECLARED path\n"
        "                  (assignments name it) instead of wt's derived one\n"
        "  --cache-profile <name>\n"
        "                  how the new home holds its caches. full: today's\n"
        "                  copy, every class this home's own (the default).\n"
        "                  Nothing is built at creation: each tool is a cold\n"
        "                  entry point until `skt build --stale` builds it.\n"
        "                  cheap: every class that can be is a LINK to the\n"
        "                  project home's tree -- nothing is rebuilt, and this\n"
        "                  home refuses to build, sync or prune through a link.\n"
        "                  Pick cheap for a worktree that will barely be used.\n"
        "                  Default: skill-project.toml's [cache] table.\n"
        "  --cache <class>=<mode>\n"
        "                  one class over the profile, repeatable. Classes:\n"
        "                  skill-script uv-tools npm tools pm. Modes: private\n"
        "                  shared link lazy none. Change it later with\n"
        "                  `skill-manager cache set <class> <mode>`.\n"
        "\n"
        "examples:\n"
        "  skt ticket new OUN-6\n"
        "  skt ticket new OUN-6 --base HEAD --path ../wt-oun-6\n"
        "  skt ticket new OUN-6 --cache-profile cheap --cache skill-script=private\n"
    ),
    "close": (
        "usage: skt ticket close <ticket> [--dry-run] [--force]\n"
        "\n"
        "Tear the worktree down through the close-out gate, which REFUSES\n"
        "while removing it would destroy unpublished skill work. Resolves the\n"
        "worktree by SEARCH, so a hand-made path is found too.\n"
        "\n"
        "A home that holds a mono-repo gives its checkout back first: after\n"
        "the gate accepts, `skill-manager repo release --all --home <home>`\n"
        "removes its git worktree from the primary clone. --dry-run shows it.\n"
        "\n"
        "  <ticket>        the ticket id\n"
        "  --dry-run       run the gate, report, remove nothing. Do this first.\n"
        "  --force         remove anyway, after the gate refused\n"
        "\n"
        "A refusal is usually real. The one shape that is not: a home holding\n"
        "units a PLUGIN now ships, possibly under a new name -- the gate compares\n"
        "names at the top level and does not know plugins/<p>/skills/<u>\n"
        "supersedes skills/<u>. Establish that per unit, publish or sync anything\n"
        "genuinely only here, and only then --force. Never to finish faster.\n"
        "\n"
        "exit 0 is the only code that means the worktree is gone.\n"
    ),
    "info": (
        "usage: skt ticket info <ticket>\n"
        "\n"
        "Print WORKTREE / BRANCH / BASE / LAUNCH / CLOSE for one ticket\n"
        "without changing anything.\n"
    ),
    "list": (
        "usage: skt ticket list [--epic <slug>] [--target <ref>] [--json]\n"
        "\n"
        "Every ticket worktree of this repository, with what each still holds.\n"
        "\n"
        "  --epic <slug>   limit to one epic's worktrees, by the slug in its\n"
        "                  epic/<slug> branch. Discovered from the repository\n"
        "                  when there is exactly one epic branch.\n"
        "  --target <ref>  the ref a ticket's commits must be contained in\n"
        "                  (default: the resolved epic branch)\n"
        "  --json          machine-readable output\n"
    ),
    "sweep": (
        "usage: skt ticket sweep [--epic <slug>] [--into <home>] [-y] [--json]\n"
        "\n"
        "Retire an epic's worktrees in one gated pass. WITHOUT -y this is a\n"
        "DRY RUN: it prints the plan and changes nothing.\n"
        "Each home's mono-repo checkouts are released after its gate accepts\n"
        "(`skill-manager repo release --all --home <home>`); the plan names it.\n"
        "\n"
        "  --epic <slug>   limit to one epic's worktrees\n"
        "  --into <home>   destination home for the `home close-out` gate\n"
        "                  (default: the MAIN working tree's .skill-manager)\n"
        "  -y, --yes       actually remove\n"
        "  --json          machine-readable output\n"
    ),
}


def _ticket_verb_help(argv: list[str]) -> str | None:
    """The per-verb help text for `skt ticket <verb> --help`, or None.

    Only when a verb is present AND help is asked for. `skt ticket --help`
    still reaches argparse and prints the overview with all five verbs, which
    is the right answer to the question it asks.
    """
    if len(argv) < 2 or argv[0] != "ticket":
        return None
    if not any(a in ("-h", "--help") for a in argv[1:]):
        return None
    for arg in argv[1:]:
        if arg in TICKET_VERB_HELP:
            return TICKET_VERB_HELP[arg]
    return None


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:2] == ["ticket", "closeout"]:
        # Before the per-verb help: `skt ticket closeout apply --help` is closeout's own.
        return _import_sibling("closeout").ticket_main(raw[2:])
    verb_help = _ticket_verb_help(raw)
    if verb_help is not None:
        sys.stdout.write(verb_help)
        return 0
    parser = build_parser()
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == ["moon"]:
        # A pass-through: argparse would claim moon's own flags.
        return _import_sibling("moon").run(raw[1:])
    if raw[:1] == ["wta"]:
        # A pass-through too (MRC-33): wta's flags are wta's, its exit code is
        # returned unchanged. `explain` and `--where` are skt's own.
        return _import_sibling("wta").main(raw[1:])
    if raw[:1] == ["close-out"]:
        # wta close-out, announce-then-confirm (MRC-50): never a prompt.
        return _import_sibling("wta").close_out(raw[1:])
    if raw[:1] == ["closeout"]:
        # The deprecated spelling: the same command, and a line on stderr that says so.
        return _import_sibling("closeout").ticket_main(raw[1:], deprecated=True)
    if raw[:1] == ["regress"]:
        return _import_sibling("regress").main(parser.regress_parser.parse_intermixed_args(raw[1:]))
    args = parser.parse_args(argv)
    if args.command == "agent":
        AgentError = _import_sibling("episode").AgentError
        try:
            return args.agent_command(args)
        except AgentError as err:   # git unusable, no repository: a message, not a traceback
            print(f"skt agent: {err.reason}", file=sys.stderr)
            if err.fix:
                print(f"fix:   {err.fix}", file=sys.stderr)
            return err.code
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "status":
        return _import_sibling("status").run(as_json=args.json)
    if args.command == "check":
        return _import_sibling("check").run(as_json=args.json, cached=args.cached, ttl=args.ttl)
    if args.command == "sync":
        return _import_sibling("sync").run(args.unit, trunk=args.trunk)
    if args.command == "ticket":
        return _import_sibling("ticket").run(
            args.verb,
            args.ticket_id,
            # --base wins when both are given: an explicit flag beating a
            # positional is the least surprising rule, and it keeps every
            # existing call behaving exactly as it did.
            base=args.base or args.base_pos,
            path=args.path,
            epic=args.epic,
            target=args.target,
            into=args.into,
            yes=args.yes,
            plan=args.plan,
            as_json=args.json,
            force=args.force,
            dry_run=args.dry_run,
            cache_profile=args.cache_profile,
            cache=args.cache,
        )
    if args.command == "build":
        return _import_sibling("build_cmd").run(
            args.artifacts,
            stale_only=args.stale,
            all_artifacts=args.all,
            dry_run=args.dry_run,
            force=args.force,
            yes=args.yes,
            as_json=args.json,
        )
    if args.command == "repo":
        return _import_sibling("monorepo").run(args.name, as_json=args.json)
    if args.command == "publish":
        return _import_sibling("publish").run(args.unit, check_only=args.check, ticket=args.ticket)
    if args.command == "regress":
        return _import_sibling("regress").main(args)
    return _stub(args.command)


if __name__ == "__main__":
    sys.exit(main())
