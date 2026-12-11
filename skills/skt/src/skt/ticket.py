"""`skt ticket` — the worktree lifecycle, over this plugin's own `wt`.

skt does not reimplement or shell out to the `wt` path by hand: it
imports the typed Python surface (`skt.wt`) and adds skt's framing —
orientation after `new`, guided remedies on a refused `close`.

SI-17 moved that surface HERE, from git-issue-workflow, together with
the `scripts/wt` it drives. What stayed there is the lifecycle `wt`
delegates to — `lib.sh`, `new-change.sh`, `close-change.sh` — which is
why `UNIT` below still names that unit and why the remedies still point
at it: a home can carry skt and not git-issue-workflow, and then the
front door resolves while the rooms behind it do not.

`list` and `sweep` are the FLEET verbs and live in :mod:`skt.sweep`.
They take no TICKET, they do not go through `wt` — an epic retires a
dozen worktrees at once and `wt close` resolves exactly one ticket by
search — and `list` in particular must work in a repository where
git-issue-workflow is not importable at all, since answering "what is
still standing here?" is how an operator finds out what is wrong.
"""

from __future__ import annotations

import importlib
import os
import sys
import tomllib
from pathlib import Path

from . import homes
from . import monorepo
from . import relay as relay_mod

UNIT = "git-issue-workflow"
UNIT_SOURCE = "github:haydenrear/git-issue-workflow-skill"


def _cli_name(home: Path | None) -> str:
    """The command that writes THIS home: its pin when it has one."""
    if home is not None:
        pin = home / "bin" / "cli" / "skill-manager"
        if pin.is_file():
            return str(pin)
    return "skill-manager"


def _declared_in_manifest(manifest: Path, unit: str) -> bool:
    """Does `skill-project.toml` name this unit under any unit-kind table?"""
    try:
        data = tomllib.loads(manifest.read_text())
    except (OSError, tomllib.TOMLDecodeError):
        return False
    for kind in ("skills", "plugins", "docs", "harnesses"):
        table = data.get(kind)
        if isinstance(table, dict) and unit in table:
            return True
    return False


def _manifest_path(start: str | Path = ".") -> Path | None:
    from . import context as ctx_mod

    candidate = ctx_mod.checkout_root(start) / "skill-project.toml"
    return candidate if candidate.is_file() else None


def _giw_remedy(home: Path | None, start: str | Path = ".") -> list[str]:
    """The commands that actually fix this home, for THIS home's state.

    `sync` was named unconditionally, and `sync` cannot install: it pulls
    an already-installed unit to its latest source. In every home that
    hit this the unit was neither installed NOR declared, so the remedy
    named a unit that does not exist there — measured identically in
    `constituents/skill-manager`'s home and in
    `constituents/meta-orchestrator`'s, and hit five times over this
    epic. Not-installed and not-synced are different faults with
    different fixes, so they are told apart here.
    """
    cli = _cli_name(home)
    if home is None:
        return [
            "no skill-manager home was found from here",
            "fix:   create this checkout's home first — scripts/agent-home.sh, or "
            "git-issue-workflow's scripts/bootstrap-home.sh --root <repo-root>",
        ]
    # BOTH RUNGS, for the same reason `_bootstrap_script` checks both: a
    # contained skill's bytes are under `plugins/<plugin>/skills/`, and asking
    # only about `skills/` reports "not installed" for a home that has it.
    installed = (
        (home / "skills" / UNIT).is_dir()
        or any(home.glob(f"plugins/*/skills/{UNIT}"))
        or (home / "installed" / f"{UNIT}.json").is_file()
    )
    if installed:
        return [
            f"{UNIT} is installed in {home} but carries no worktree lifecycle "
            "scripts — `wt` delegates to its scripts/lib.sh, new-change.sh and "
            "close-change.sh, and they are not there",
            f"fix:   {cli} sync {UNIT} --git-latest   # needs the SKT-2 version or later",
        ]
    manifest = _manifest_path(start)
    if manifest is not None and _declared_in_manifest(manifest, UNIT):
        return [
            f"{UNIT} is declared in {manifest} but is not installed in {home}",
            f"fix:   SKILL_MANAGER_HOME={home} {cli} project resolve",
        ]
    lines = [
        f"{UNIT} is neither installed in {home} nor declared in "
        f"{manifest if manifest is not None else 'any skill-project.toml above here'}"
        " — `sync` cannot install it",
        f"fix:   SKILL_MANAGER_HOME={home} {cli} install {UNIT_SOURCE}",
    ]
    if manifest is not None:
        lines.append(
            f"       and add it to {manifest} so the home can be rebuilt:\n"
            f"           [skills.{UNIT}]\n"
            f'           source = "{UNIT_SOURCE}"\n'
            f"       then: SKILL_MANAGER_HOME={home} {cli} project resolve"
        )
    return lines


def _import_wrapper(start: str | Path = "."):
    """The worktree surface: `skt.wt`, which ships in this plugin (SI-17).

    It used to be git-issue-workflow's `git_issue_workflow` package, imported
    across units and therefore genuinely absent in homes that had not installed
    it — which is what `_giw_remedy` below was written for. The surface is
    ours now, so this import is expected to succeed.

    The remedy path is KEPT rather than deleted, because the failure it
    describes did not go away, it moved one layer down: `wt` is only the front
    door, and a home carrying skt without git-issue-workflow has no
    `new-change.sh` to delegate to. The four remedies — no home, installed but
    without the lifecycle scripts, declared but not installed, neither — are
    each still the right next command for that home.
    """
    try:
        return importlib.import_module("skt.wt")
    except ImportError:
        pass
    home = homes.find_home(start)
    raise SystemExit(
        "\n".join(
            [
                f"skt ticket: the worktree surface is unavailable, and {UNIT} "
                "supplies the lifecycle it drives.",
                *_giw_remedy(home, start),
            ]
        )
    )


def sweep_release_command(cli, home) -> list[str]:
    from . import sweep as sweep_mod

    return sweep_mod.release_command(cli or "skill-manager", home)


def _release_cli(target_home: Path, into: str | None) -> Path | None:
    """The skill-manager that releases a worktree home's mono-repos: the gate's own."""
    from . import sweep as sweep_mod

    root = sweep_mod.primary_checkout(target_home.parent)
    destination = Path(into) if into else (root / sweep_mod.HOME_DIR if root else target_home)
    also = [root / sweep_mod.HOME_DIR] if root else []
    cli, _ = sweep_mod.resolve_gate_cli(destination, *also, target_home)
    return cli


def _show_release(cli: Path | None, home: Path, held: list[str]) -> None:
    """A dry run names the release and asks skill-manager what it would remove."""
    from . import sweep as sweep_mod

    command = " ".join(sweep_release_command(cli, home))
    print(f"holds mono-repo {', '.join(held)} — after the gate accepts and before removal "
          f"would run: {command}")
    if cli is None:
        return
    done = sweep_mod.release_repos(cli, home, dry_run=True)
    proc_note = "would release cleanly" if done.ok else done.reason
    print(f"      ({command} --dry-run: {proc_note})")


def _release(cli: Path | None, home: Path, held: list[str]) -> str:
    """Release the home's mono-repos. Empty on success, else why not."""
    from . import sweep as sweep_mod

    if cli is None:
        return (f"this home holds mono-repo {', '.join(held)} and no skill-manager was found "
                "to release it")
    done = sweep_mod.release_repos(cli, home)
    if not done.ok:
        return done.reason
    print(f"released mono-repo {', '.join(held)} from {home} (skill-manager repo release --all)")
    return ""


def _print_contract(contract) -> None:
    print(f"worktree   {contract.worktree}")
    print(f"branch     {contract.branch}")
    if contract.launch:
        print(f"launch     {contract.launch}")
    if contract.if_exit_8:
        print(f"if-exit-8  {contract.if_exit_8}")
    print(f"close      skt ticket close — or: {contract.close}")
    if contract.propagate:
        print(f"propagate  {contract.propagate}")


def _record_baseline(worktree: str | Path) -> None:
    """Declare the new worktree's integrity baseline (BS-19, #201).

    Records that it has a Skill Manager home, so a home that later goes
    missing is reported as `home_missing` by `list`, `sweep` and `close`
    rather than read as "never had one". Best-effort: a worktree is never
    rolled back because this note could not be written.
    """
    from . import ticket_integrity

    try:
        manifest = ticket_integrity.declare(worktree, worktree)
    except Exception as exc:  # noqa: BLE001 - advisory record only
        print(f"note: integrity baseline not recorded for {worktree}: {exc}", file=sys.stderr)
        return
    print(f"integrity  baseline {manifest['handle']} (home={'yes' if manifest['home'] else 'no'}); "
          f"declare retained evidence: python3 {ticket_integrity.__file__} declare {worktree} <path>...")


def _bootstrap_script() -> Path | None:
    """Resolve git-issue-workflow's bootstrap-home.sh, standalone OR contained.

    TWO RUNGS, and the second one is not optional. A home may carry the unit
    installed standalone at `<home>/skills/<unit>/`, or CONTAINED in a plugin
    at `<home>/plugins/<plugin>/skills/<unit>/`. Before this, only the first
    was checked, so a home that had the file all along -- one rung over --
    failed the front door: `ticket new` rolled the worktree back with
    "bootstrap-home.sh not found in this home".

    That is not hypothetical. A home is SUPPOSED to reach the contained state:
    bundling a skill into a plugin and removing the standalone duplicate is
    what stops two copies of one unit drifting apart. Resolving one rung
    punished exactly the homes that had done the right thing, and the refusal
    printed a remedy -- install the standalone skill -- that would undo it.

    Standalone stays FIRST so existing precedence is unchanged where both
    exist. The glob is sorted for determinism across plugins.
    """
    home = homes.find_home(".")
    if home is None:
        return None
    candidates = [home / "skills" / UNIT / "scripts" / "bootstrap-home.sh"]
    candidates += sorted(home.glob(f"plugins/*/skills/{UNIT}/scripts/bootstrap-home.sh"))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _giw_lib(bootstrap: Path | None = None) -> Path | None:
    """git-issue-workflow's lib.sh, by the rungs `scripts/wt` uses.

    `$GIT_ISSUE_WORKFLOW_SCRIPTS`, then the sibling in a checkout of the
    bundle (this file is `skills/skt/src/skt/ticket.py`, installed or not),
    then beside the bootstrap script the home resolved.
    """
    candidates: list[Path] = []
    env = os.environ.get("GIT_ISSUE_WORKFLOW_SCRIPTS")
    if env:
        candidates.append(Path(env) / "lib.sh")
    candidates.append(Path(__file__).resolve().parents[3] / UNIT / "scripts" / "lib.sh")
    if bootstrap is not None:
        candidates.append(bootstrap.parent / "lib.sh")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def provision(worktree: str | Path, bootstrap: Path | None = None) -> tuple[int, str, str, str]:
    """Run lib.sh's `provision_worktree` on a worktree this module created.

    ONE implementation for both creation routes (#184, #171): new-change.sh
    calls the same function. Returns ``(rc, error, fix, unshared)``. A
    missing lib.sh is only an error when a hook is declared — an undeclared
    hook has nothing to run, and the target/ check is then the one thing lost.
    """
    import subprocess

    lib = _giw_lib(bootstrap)
    if lib is None:
        manifest = Path(worktree) / "skill-project.toml"
        declared = False
        if manifest.is_file():
            try:
                declared = bool((tomllib.loads(manifest.read_text()).get("worktree") or {}).get("provision"))
            except (OSError, tomllib.TOMLDecodeError):
                declared = True
        if declared:
            return (1, f"{manifest} declares a [worktree] provision hook, but {UNIT}'s "
                    "lib.sh (which runs it) could not be found", f"skt sync {UNIT}", "")
        return (0, "", "", "")
    # provision_worktree sends the hook's stdout and its own narration to
    # stderr, so this child's stdout carries only the three fields below.
    script = (
        '. "$1" || exit 70\n'
        'rc=0; provision_worktree "$2" || rc=$?\n'
        'printf "PROVISION_ERROR=%s\\nPROVISION_FIX=%s\\nPROVISION_UNSHARED=%s\\n" '
        '"$PROVISION_ERROR" "$PROVISION_FIX" "$PROVISION_UNSHARED"\n'
        'exit $rc\n'
    )
    proc = subprocess.run(
        ["bash", "-c", script, "provision", str(lib), str(worktree)],
        stdout=subprocess.PIPE, text=True,
    )
    rc, report = proc.returncode, proc.stdout
    fields = dict(line.split("=", 1) for line in report.splitlines() if "=" in line)
    error = fields.get("PROVISION_ERROR", "")
    if rc != 0 and not error:
        error = f"provisioning {worktree} failed (exit {rc}) before naming a cause"
    return (rc, error, fields.get("PROVISION_FIX", ""), fields.get("PROVISION_UNSHARED", ""))


def dirty_ok() -> bool:
    """`WT_DIRTY_OK=1` or `SKILL_GATES=off`: a dirty parent tree is a note.

    The spelling git-issue-workflow's lib.sh reads, so `skt ticket new`
    honours the same environment on either route.
    """
    return os.environ.get("WT_DIRTY_OK") == "1" or os.environ.get("SKILL_GATES") == "off"


def _stale_wrapper_hint(reason: str) -> str | None:
    """A delegate that refused a dirty tree the environment allowed.

    git-issue-workflow copies older than the WT_DIRTY_OK override ignore
    it and print this refusal anyway. That is a stale unit in the home,
    not the operator's mistake, and nothing else says so (#390).
    """
    if not dirty_ok() or "working tree is not clean" not in reason:
        return None
    home = homes.find_home(".")
    where = f"{home}'s" if home is not None else "this home's"
    return (
        f"hint:  {where} {UNIT} predates WT_DIRTY_OK, which is set here and was "
        f"ignored — skt sync {UNIT}, then re-run"
    )


def cache_choice_problem(cache_profile: str | None, cache: list[str] | None) -> str | None:
    """Why a ``--cache-profile`` / ``--cache`` choice cannot be passed on, or None.

    Only the SHAPE is checked here. Which profiles and classes exist is the
    CLI's answer (`home clone` refuses an unknown one and names the known
    ones); a second list here would be a second opinion that goes stale.
    """
    if cache_profile is not None and not cache_profile.strip():
        return "--cache-profile needs a profile name (full, cheap, or one a manifest defines)"
    for word in cache or ():
        cls, sep, mode = word.partition("=")
        if not sep or not cls.strip() or not mode.strip() or " " in word or "," in word:
            return f"--cache {word!r} is not <class>=<mode> (for example --cache skill-script=link)"
    return None


def _cache_flags(cache_profile: str | None, cache: list[str] | None) -> list[str]:
    """The same choice as bootstrap-home.sh flags."""
    flags: list[str] = []
    if cache_profile:
        flags += ["--cache-profile", cache_profile]
    for word in cache or ():
        flags += ["--cache", word]
    return flags


def epic_new(
    ticket_id: str,
    base: str | None,
    path: str,
    cache_profile: str | None = None,
    cache: list[str] | None = None,
) -> int:
    """Create a DECLARED-path worktree the way an epic assignment requires.

    Epic assignments name the exact worktree path and base, which the
    conventional `wt new` cannot produce (it derives its own path) — the
    docs hand-roll `git worktree add` + `bootstrap-home.sh` for this one
    case. This subsumes that pair, with the index-base pinning
    conventions (clean tree; OIDs resolved once; create-only retention
    ref; branch from the pinned commit, never the moving ref) and the
    same roll-back-on-bootstrap-failure contract as new-change.sh.
    """
    import subprocess

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], capture_output=True, text=True)

    dirty = git("status", "--porcelain")
    if dirty.stdout.strip():
        if dirty_ok():
            # The parent's uncommitted files are never read: the base is
            # pinned from a named commit below. Same override, same line,
            # as git-issue-workflow's lib.sh.
            root = git("rev-parse", "--show-toplevel").stdout.strip() or os.getcwd()
            print(f"warning: working tree is not clean: {root} (continuing: dirty-ok)",
                  file=sys.stderr)
        else:
            print("error: working tree is not clean — an epic worktree pins its base from a clean slate")
            print("fix:   commit or stash, then re-run — or WT_DIRTY_OK=1 to proceed; "
                  "the base is pinned from a commit, so those files are never read")
            return 1
    base_ref = base or "HEAD"
    # EXISTENCE IS CHECKED EXPLICITLY. `git rev-parse` echoes a full 40-char
    # hex string back and exits 0 WITHOUT looking for the object, so a missing
    # commit only surfaced on the `^{tree}` lookup below -- and the remedy
    # printed for it named `git fetch origin`, which a repository with no
    # origin cannot do. Found by an eval: an agent followed that advice
    # exactly and got nowhere, then spent seven calls working out why.
    if git("cat-file", "-e", f"{base_ref}^{{commit}}").returncode != 0:
        has_origin = git("remote", "get-url", "origin").returncode == 0
        print(f"error: cannot resolve base {base_ref!r} in this repository")
        if has_origin:
            print("fix:   git fetch origin, then pass --base <existing-ref>")
        else:
            print("fix:   this repository has no 'origin' to fetch from — pass a ref")
            print("       that exists here: --base HEAD, a branch name, or a tag")
        return 1
    commit = git("rev-parse", base_ref)
    tree = git("rev-parse", f"{base_ref}^{{tree}}")
    if commit.returncode != 0 or tree.returncode != 0:
        print(f"error: cannot resolve base {base_ref!r} to a commit and tree")
        print("fix:   pass a ref that names a commit — a branch, a tag, or a sha")
        return 1
    commit_oid, tree_oid = commit.stdout.strip(), tree.stdout.strip()
    toplevel = git("rev-parse", "--show-toplevel").stdout.strip()
    repo_id = Path(toplevel).name if toplevel else "repo"
    # NOT INSIDE THE REPO. `close` finds a worktree anywhere now: it asks git's
    # own worktree list first (#183). What remains is that a worktree inside the
    # checkout is untracked content in the repository it belongs to, so the
    # primary's next clean-slate check fails. Refused at CREATE, while nothing
    # has been built.
    if toplevel:
        try:
            resolved = Path(path).resolve()
            inside = resolved == Path(toplevel).resolve() \
                or Path(toplevel).resolve() in resolved.parents
        except (OSError, RuntimeError):
            inside = False
        if inside:
            print(f"error: --path {path} is inside the repository: the worktree would be")
            print("       untracked content in the primary checkout, and its next")
            print("       clean-slate check would fail.")
            print(f"fix:   put it beside the repository — --path ../{Path(path).name}")
            return 1
    ref_name = f"refs/index-bases/{repo_id}/{tree_oid}"
    existing = git("rev-parse", "--verify", "--quiet", ref_name)
    if existing.returncode == 0 and existing.stdout.strip() != commit_oid:
        print(f"error: retention ref {ref_name} already points at {existing.stdout.strip()[:8]}, not {commit_oid[:8]}")
        print("fix:   the declared base disagrees with an earlier pin — reconcile with the epic owner")
        return 1
    if existing.returncode != 0:
        made = git("update-ref", ref_name, commit_oid, "")
        if made.returncode != 0:
            # Create-only, and tickets start concurrently: another `ticket new`
            # on the same tree may have made it since the check above. The same
            # pin is what we wanted; anything else is the mismatch refused above.
            again = git("rev-parse", "--verify", "--quiet", ref_name)
            if again.returncode != 0:
                print(f"error: could not create retention ref {ref_name}: {made.stderr.strip()}")
                return 1
            if again.stdout.strip() != commit_oid:
                print(f"error: retention ref {ref_name} already points at {again.stdout.strip()[:8]}, not {commit_oid[:8]}")
                print("fix:   the declared base disagrees with an earlier pin — reconcile with the epic owner")
                return 1
    branch = f"feature/{ticket_id}"
    added = git("worktree", "add", path, "-b", branch, commit_oid)
    if added.returncode != 0:
        print(f"error: git worktree add failed: {added.stderr.strip().splitlines()[-1] if added.stderr.strip() else added.returncode}")
        print(f"fix:   git worktree add {path} -b {branch} {commit_oid[:12]}   # then bootstrap-home.sh --root {path}")
        return 1
    bootstrap = _bootstrap_script()
    if bootstrap is None:
        git("worktree", "remove", "--force", path)
        git("branch", "-D", branch)
        print("error: bootstrap-home.sh not found in this home; worktree rolled back")
        # Same fault, same distinction: a home that never installed the
        # unit cannot sync it. See _giw_remedy.
        for line in _giw_remedy(homes.find_home(".")):
            print(line if line.startswith("fix:") else f"       {line}")
        print("       then re-run")
        return 3
    # The cache choice goes to the bootstrap as flags, which win over any
    # WT_CACHE_PROFILE / WT_CACHE already in the environment.
    proc = subprocess.run(
        [str(bootstrap), "--root", path, *_cache_flags(cache_profile, cache)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        git("worktree", "remove", "--force", path)
        git("branch", "-D", branch)
        # The rollback above is right and always was; what was wrong is what
        # got PRINTED after it. This was the child's LAST line and nothing
        # else — `tail[-1]` — which for a shell `die` is its final
        # consequence, never its cause: skill-manager#264 rendered a
        # five-line bootstrap failure as the dangling fragment "against the
        # operator's global home.", and the diagnosis, plus the log path the
        # script had already written, were both gone. Relaying keeps them.
        relay_mod.emit(
            relay_mod.relay(
                relay_mod.label_for(bootstrap),
                proc,
                reason=(
                    f"home bootstrap failed (exit {proc.returncode}); "
                    "worktree and branch rolled back"
                ),
                fix=f"{bootstrap} --root <repo-root>   # once per repository, then re-run",
                refusal_fix=(
                    f"SKILL_MANAGER_CLI=<the real build> {bootstrap} --root <repo-root>"
                    "   # another home's shim refused; upgrading changes nothing"
                ),
            )
        )
        return 3
    # The worktree and its home are sound; a failed hook is reported, not
    # rolled back, exactly as new-change.sh does (exit 9, naming the hook).
    prov_rc, prov_err, prov_fix, unshared = provision(path, bootstrap)
    if prov_rc != 0:
        print(f"error: {prov_err} — worktree {path} kept; re-run the hook there")
        if prov_fix:
            print(f"fix:   {prov_fix}")
        return 9
    if unshared:
        print(f"warning: {path}/target linked to {unshared}; replaced with a per-worktree directory")
    print(f"created epic worktree {path}")
    _record_baseline(path)
    print(f"branch     {branch} (pinned base {commit_oid[:12]}; retention ref {ref_name})")
    launch = Path(path) / ".skill-manager" / "bin" / "launch" / "claude"
    if launch.is_file():
        print(f"launch     {launch}")
    print(f"close      skt ticket close {ticket_id}   # resolves declared paths by search")
    print(
        "\nA skill edit inside that worktree's home is in no git diff; "
        "run `skt publish` there before closing, or the close gate will refuse."
    )
    return 0


USAGE = "\n".join(
    [
        "usage: skt ticket new|info <TICKET> [--base <branch>] [--path <dir>]",
        "                      [--cache-profile <name>] [--cache <class>=<mode>]...   (new only)",
        "       skt ticket close <TICKET> [--into <home>] [--dry-run|--force]",
        "       skt ticket list  [--epic <slug>] [--target <ref>] [--into <home>] [--json]",
        "       skt ticket sweep [--epic <slug>] [--target <ref>] [--into <home>] "
        "[-y|--yes] [--json]",
    ]
)

#: The verbs that address the WHOLE set of ticket worktrees rather than
#: one ticket, so they take no TICKET argument.
FLEET_VERBS = ("list", "sweep")


def run(
    verb: str | None,
    ticket_id: str | None,
    base: str | None = None,
    path: str | None = None,
    *,
    epic: str | None = None,
    target: str | None = None,
    into: str | None = None,
    yes: bool = False,
    as_json: bool = False,
    force: bool = False,
    dry_run: bool = False,
    start: str | Path = ".",
    cache_profile: str | None = None,
    cache: list[str] | None = None,
) -> int:
    # new-only flags, refused elsewhere for the same reason as the close-only
    # ones below: a cache choice silently dropped is a home the agent believes
    # is cheap and is not.
    if (cache_profile is not None or cache) and verb != "new":
        print(
            f"skt ticket {verb or '<verb>'}: --cache-profile and --cache apply to `new` only; "
            "an existing home is changed with `skill-manager cache set <class> <mode>`",
            file=sys.stderr,
        )
        return 2
    problem = cache_choice_problem(cache_profile, cache)
    if problem:
        print(f"skt ticket new: {problem}", file=sys.stderr)
        return 2
    # close-only flags, refused loudly elsewhere. Silently ignoring a flag is
    # how an agent comes to believe a dry run happened when nothing ran.
    if (force or dry_run) and verb != "close":
        flag = "--force" if force else "--dry-run"
        print(
            f"skt ticket {verb or '<verb>'}: {flag} applies to `close` only",
            file=sys.stderr,
        )
        return 2
    if force and dry_run:
        print(
            "skt ticket close: --force and --dry-run are contradictory; run --dry-run "
            "first, read the gate, then decide",
            file=sys.stderr,
        )
        return 2
    # Fleet flags on a one-ticket verb are refused, never dropped (#157):
    # `close --into <home>` used to close into the PRIMARY's home while the
    # operator believed they had named another one.
    if verb in ("new", "info", "close"):
        stray = [flag for flag, given in (
            ("--epic", epic), ("--target", target), ("--yes", yes),
            ("--into", into if verb != "close" else None),
        ) if given]
        if stray:
            for flag in stray:
                where = "close, list and sweep" if flag == "--into" else "list and sweep"
                print(f"skt ticket {verb}: {flag} applies to {where} only", file=sys.stderr)
            return 2
    if verb in FLEET_VERBS:
        if ticket_id:
            print(
                f"skt ticket {verb}: takes no TICKET — it addresses every ticket worktree "
                f"of this repository. Did you mean --epic {ticket_id}?",
                file=sys.stderr,
            )
            return 1
        from . import sweep as sweep_mod

        if verb == "list":
            return sweep_mod.run_list(
                start=start, epic=epic, target=target, into=into, as_json=as_json
            )
        return sweep_mod.run_sweep(
            start=start, epic=epic, target=target, into=into, yes=yes, as_json=as_json
        )
    if not verb or not ticket_id:
        print(USAGE, file=sys.stderr)
        return 1
    if verb == "new" and path:
        return epic_new(ticket_id, base, path, cache_profile, cache)
    giw = _import_wrapper()
    try:
        if verb == "new":
            contract = giw.wt_new(ticket_id, base, cache_profile=cache_profile, cache=cache)
            print(f"created ticket worktree for {ticket_id}:")
            _print_contract(contract)
            _record_baseline(contract.worktree)
            print(
                "\nA skill edit inside that worktree's home is in no git diff; "
                "run `skt publish` there before closing, or the close gate will refuse."
            )
            return 0
        if verb == "info":
            info = giw.wt_info(ticket_id)
            _print_contract(info)
            from . import context as ctx_mod

            sync = ctx_mod.worktree_sync(Path(info.worktree))
            if sync is not None:
                if sync.in_sync:
                    print(f"base       in sync with parent @{sync.parent_head[:8]} ({sync.ahead} ahead)")
                else:
                    print(
                        f"base       BASE STALE: parent @{sync.parent_head[:8]}, base "
                        f"@{sync.merge_base[:8]} (behind {sync.behind}) — reconcile before promoting"
                    )
            return 0
        if verb == "close":
            from . import publish as publish_mod

            # Forwarded to close-change.sh, which honours `--into HOME`.
            into_kw = {"into": into} if into else {}

            # The advisory must inspect the TARGET worktree's home, not
            # cwd's — `skt ticket close <T>` runs from anywhere, and the
            # edited skills at risk live in the home being torn down.
            target_home = None
            try:
                info = giw.wt_info(ticket_id)
                candidate = Path(info.worktree) / ".skill-manager"
                if candidate.is_dir():
                    target_home = candidate
            except giw.WtError:
                pass
            leftovers = publish_mod.edited_units(target_home or homes.find_home("."))
            if leftovers:
                names = ", ".join(u["unit"] for u in leftovers)
                print(f"note: edited unit(s) in this home before close: {names}")
                print("      (`skt publish <unit>` moves them out; the gate below enforces it)")
            # MONO-REPO CHECKOUTS GO BACK FIRST (skill-manager DEF-MRC12-001).
            # A worktree home holds a mono-repo as a git worktree of the
            # primary clone in its parent; deleting the home's directory
            # leaves the primary naming a worktree that is gone. Read from
            # the home's records, so a home with none runs nothing extra.
            held = monorepo.names(target_home) if target_home else []
            release_cli = _release_cli(target_home, into) if held else None
            if dry_run:
                result = giw.wt_close(ticket_id, dry_run=True, **into_kw)
                if held:
                    _show_release(release_cli, target_home, held)
                if result.dry_run_clean:
                    print(f"would close {result.worktree} — the gate holds nothing back")
                    return 0
                print(f"gate refuses {result.worktree}; nothing was removed")
                return 1
            if held:
                # The release only runs once the gate has accepted. Without
                # --force that is asked first (the gate reads; a refusal
                # falls through to the real close, which prints its reasons
                # and removes nothing).
                accepted = force or giw.wt_close(ticket_id, dry_run=True, **into_kw).dry_run_clean
                if accepted:
                    refused = _release(release_cli, target_home, held)
                    if refused and not force:
                        print(f"error: close refused — {refused}")
                        print(f"fix:   {' '.join(sweep_release_command(release_cli, target_home))}"
                              "   # run it yourself to see why; nothing was removed")
                        return 4
                    if refused:
                        print(f"warning: --force — {refused}; the primary clone may still name "
                              "this home's git worktree (`git worktree prune` there)")
            if force:
                # Say what is being overridden, in the transcript, before doing
                # it. A forced close that leaves no record of the refusal it
                # walked past is indistinguishable from a clean one afterwards.
                print(
                    "warning: --force — the close-out gate will run; any refusal will be "
                    "printed before removal and overridden, not cleared."
                )
                print(
                    "         Each reason must already be established as not real unpublished "
                    "work. If you have not read them, stop and run --dry-run.",
                    flush=True,
                )
            result = giw.wt_close(ticket_id, force=force, **into_kw)
            print(f"closed {result.worktree}" + (" (forced)" if force else ""))
            if result.branch:
                print(f"branch {result.branch} kept — delete once the change has landed")
            if result.home_work:
                print(f"home-work: {result.home_work}")
            return 0
        print(
            f"skt ticket: unknown verb {verb!r} (expected new, close, info, list or sweep)",
            file=sys.stderr,
        )
        return 1
    except giw.CloseRefused as err:
        print(f"error: close refused — {err.reason}")
        print(f"fix:   {err.fix or 'skt publish   # then re-run skt ticket close'}")
        if err.log:
            print(f"log:   {err.log}")
        return 4
    except giw.BootstrapFailed as err:
        print(f"error: {err.reason}")
        print(f"fix:   {err.fix}")
        if err.log:
            print(f"log:   {err.log}")
        return 3
    except giw.WtError as err:
        print(f"error: {err.reason}")
        if err.fix:
            print(f"fix:   {err.fix}")
        hint = _stale_wrapper_hint(err.reason)
        if hint:
            print(hint)
        return err.exit_code or 1
