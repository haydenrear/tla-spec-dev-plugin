"""`skt ticket list|sweep` — retire an epic's worktrees in one pass.

An epic keeps its ticket worktrees alive until the end: a ticket's
worktree is where its reviewer looks, and the epic owner wants them all
standing until integration is done. So the retirement is not N
independent `skt ticket close` calls spread over a month — it is one
sweep at the end, over a dozen directories, and doing it by hand is
where the safety checks get skipped. The hand-loop that motivated this
was `for d in ../wt-*; do git worktree remove --force $d; done`, which
is `rm -rf` with extra steps: it takes the worktree's Skill Manager home
with it, and that home is gitignored, so the loss appears in no diff.

Two verbs, and the split is deliberate:

  `list`   read-only. Every ticket worktree this checkout created, with
           the flags that decide whether it may be retired. Nothing is
           removed and nothing is written.
  `sweep`  the pass. Refuses by default — with no `--yes` it prints the
           same plan `list` would justify and changes nothing.

The safety model
----------------

**Per worktree, re-checked immediately before that worktree is
removed.** Not once up front: a sweep over a dozen homes takes minutes
(the close-out gate is a full compare of two homes, per worktree), and
an agent finishing a ticket in one of them halfway through the pass is
the normal case, not the exotic one. A plan computed at t=0 is a
description of the past. So :func:`inspect` runs again inside the
removal loop and the second answer is the one that decides.

Five things make a worktree **skipped, not removed**, and a skip is a
normal outcome that keeps the pass going:

  locked           git itself refuses; say so rather than discover it.
  uncommitted      the only state `git worktree remove` alone protects.
  stash entries    attributed by branch — see `_stash_entries`.
  unpushed commits the branch ref outlives the worktree, so this is not
                   a data-loss gate; it is the workflow one. Work that
                   never reached the remote has not been reviewed, and
                   retiring its worktree is how it gets forgotten.
  not contained    commits not in the epic/target branch, and no evidence
                   their change landed there by squash or rebase — see
                   :func:`landed_by_content`. The branch name is never
                   evidence.
  integrity        :mod:`skt.ticket_integrity`, measured from the live
                   filesystem: a missing `.git` pointer, missing tracked
                   source, a missing declared home, missing or replaced
                   declared evidence — and intact declared evidence, which
                   removal would delete. `SKILL_GATES=off` turns these into
                   warnings (the owner's force path); nothing here passes
                   `--force` to git, so git's own refusals still hold. A
                   final `git worktree prune` is skipped while any worktree
                   has lost its pointer: prune would delete the admin entry
                   `git worktree repair` restores it from.

and one more that is not a property of the repository at all: the
worktree's Skill Manager home. `git worktree remove` deletes
`<worktree>/.skill-manager` without asking. Nothing in git can see that,
so the gate is `skill-manager home close-out --home <worktree-home>
--into <destination>`, which is the same gate `skt ticket close` runs,
here run per worktree. A non-clean verdict skips.

**The destination home is the MAIN working tree's**, resolved from the
primary checkout — never `homes.find_home(".")`. Run from inside a
worktree, that helper walks up from `$PWD` and finds the worktree's OWN
home, and a close-out gate whose `--home` and `--into` are the same
directory compares a home against itself and reports clean for
everything. The one path that must not have a plausible-looking bug is
the one deciding whether it is safe to delete a directory.

Two exit codes from that gate mean things the summary must not flatten
into "not clean" (documented in git-issue-workflow's `complete.md`):

  exit 2  the path passed to `--home` is not a home at all. Nothing was
          assessed, so nothing is printed — and the classic cause is
          passing the worktree directory instead of its `.skill-manager`,
          which is also the path `git worktree remove` takes. Counted as
          a FAILURE here, not a safety skip: it means this command's own
          derivation was wrong, or the home is broken.
  exit 9  the destination home's policy is `frozen`, so the gate was
          refused and nothing was attempted. That is a statement about
          the destination, not about any worktree — it will repeat
          identically for every one — so the pass is abandoned rather
          than emitting N identical skips.

Removal is `git worktree remove`, never `rm -rf`, and `--force` is never
passed: it is the flag whose whole purpose is to make a blocker go away,
and every blocker above is one this command exists to respect. The
primary checkout is never a candidate, and the worktree the command is
running in is refused explicitly — removing the directory you are
standing in is how a sweep becomes an incident.

Why free-space delta and not `du`
---------------------------------

These homes are cloned copy-on-write (APFS `clonefile`), so `du`
attributes every shared block to every copy and over-reports by roughly
30x: a home `du` calls 1.1 GB was measured to cost 33.7 MB of real
space. Reporting that number would tell an operator they are about to
reclaim thirty times what they will. So this module never runs `du`.
It reports the free-space delta over the whole pass, from `os.statvfs`
before and after, and, per removed worktree, what `skill-manager cache
report --json` (MRC-11) measured that home to hold of its own: the
bytes the filesystem says deleting it frees. Where the CLI cannot
measure that (`measured: false`, or a CLI that predates the command)
the per-worktree number is absent, never estimated.

(Nothing here is re-exported from `skt/__init__.py`, deliberately: the
module is `skt.sweep` and its main entry point is `sweep`, so a
re-export would shadow one with the other depending on import order —
the collision `build_cmd.py` was renamed to avoid. Import it as
`from skt.sweep import sweep`.)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import context as ctx_mod
from . import monorepo
from .home_gate import permits_removal
from . import ticket_integrity as integ
from .publish import _cli, _cli_env

#: Budget for one read (`status`, `rev-list`, a reflog walk). Generous for
#: a local call and a hard stop for a git that hangs on a credential
#: helper — `check._run_git` carries the same note about git's children.
READ_TIMEOUT_SECONDS = 10.0

#: Budget for the squash-landing read: one `git log -p` over the target's
#: side of the merge base, which grows with the epic. Exceeding it blocks
#: the worktree (`unmeasured`), so the bound can only cost a skip.
LANDING_TIMEOUT_SECONDS = 30.0

#: The gate is the slow step by an order of magnitude: a CLI start plus a
#: full compare of two homes, per worktree. Bounded anyway, because a
#: sweep that stops answering at worktree 4 of 12 is worse than one that
#: skips worktree 4 and says why. It writes nothing, so a killed gate
#: leaves nothing half-done.
GATE_TIMEOUT_SECONDS = 180.0

#: And nothing for the removal, deliberately — the same reasoning as
#: `artifacts.BUILD_TIMEOUT_SECONDS`. `_run` kills the whole process
#: group on a deadline, which is right for a read and is damage on a
#: write: a `git worktree remove` SIGKILLed partway through leaves a
#: half-deleted directory and an admin entry pointing into it.
REMOVE_TIMEOUT_SECONDS: float | None = None

#: `skill-manager home close-out`'s reserved exits. See the module
#: docstring — neither may be flattened into "not clean".
GATE_EXIT_NOT_A_HOME = 2
GATE_EXIT_FROZEN = 9

#: This command's own exits.
#:
#:   0  the pass completed. Removals AND safety skips both live here: a
#:      skip is the gate doing its job, and `build_cmd` sets the same
#:      precedent for `not buildable here` rows ("that is not a failure
#:      of this run and exiting non-zero for it would make every printed
#:      remedy fail after doing its job correctly").
#:   1  something FAILED — a removal errored, or a gate could not
#:      establish anything — or a precondition refused before the pass.
#:   9  the destination home is frozen; the pass was abandoned.
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_FROZEN_DESTINATION = GATE_EXIT_FROZEN

TICKET_PLAN = "specs/desired_program_model/ticket_plan.yaml"

#: The worktree's own Skill Manager home, which is NOT part of the
#: repository's working-tree state for this purpose. Real repos gitignore
#: it, but a repo that does not would otherwise report its home as
#: "uncommitted changes" — the wrong reason for the right directory. The
#: home is what `home close-out` assesses, in far more detail than
#: `status --porcelain` could, so the gate owns it and this check does not
#: double-count it.
HOME_DIR = ".skill-manager"

#: `refs/stash` is SHARED between worktrees (measured on git 2.50: a
#: stash pushed in a linked worktree is listed by `git stash list` in the
#: primary and in every sibling). So a per-worktree stash count read from
#: `git -C <worktree> stash list` is the WHOLE repository's count, and
#: blocking on it would make one unrelated stash in the primary refuse
#: every worktree in the sweep. Attribution comes from the entry's own
#: reflog subject instead, which records the branch it was made on:
#: `WIP on feature/T-1: a666a10 init`, or `On feature/T-1: <message>` for
#: an explicit `git stash push -m`.
_STASH_SUBJECT = re.compile(r"^(?:WIP on|On) (?P<branch>.+?): ")

#: What a stash made on a detached HEAD looks like. It cannot be
#: attributed to a worktree, so it blocks only the detached ones.
_STASH_NO_BRANCH = "(no branch)"

#: Bound on how much of a probe's output is carried into a report.
MAX_REASON_ITEMS = 6


# ------------------------------------------------------------------ plumbing


def _run(
    argv: list[str],
    *,
    cwd: str | Path | None = None,
    timeout: float | None,
    env: dict | None = None,
    text: bool = True,
) -> subprocess.CompletedProcess | None:
    """One bounded child. None on deadline; `timeout=None` is unbounded.

    `subprocess.run(timeout=)` kills only the direct child, and both
    programs run here spawn helpers that inherit the pipes and keep the
    caller open past its budget (git's credential and ssh helpers,
    skill-manager's package managers). Own session + killpg reaps the
    lot — the same treatment `check._run_git` and `artifacts._run` give
    it, and the same reason `REMOVE_TIMEOUT_SECONDS` is None.
    """
    if timeout is not None and timeout <= 0:
        return None
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd) if cwd is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=text,
            env=env,
            start_new_session=True,
        )
    except OSError:
        return None
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:  # group already gone, or unkillable
            proc.kill()
        try:
            proc.communicate(timeout=5)  # reap — SIGKILL cannot be blocked
        except (subprocess.TimeoutExpired, OSError):
            pass
        return None
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _git(*args: str, cwd: str | Path | None = None) -> subprocess.CompletedProcess | None:
    return _run(["git", *args], cwd=cwd, timeout=READ_TIMEOUT_SECONDS)


def _out(*args: str, cwd: str | Path | None = None) -> str | None:
    """Stdout of a successful git read; None when it did not succeed.

    None and "" are different answers and both happen: `rev-parse
    --verify --quiet` on a missing ref exits 1 with no output, while
    `status --porcelain` on a clean tree exits 0 with no output. A probe
    that could not run must never read as "nothing to worry about".
    """
    proc = _git(*args, cwd=cwd)
    if proc is None or proc.returncode != 0:
        return None
    return proc.stdout.strip()


def _count(*args: str, cwd: str | Path | None = None) -> int | None:
    raw = _out(*args, cwd=cwd)
    if raw is None:
        return None
    try:
        return int(raw.splitlines()[0]) if raw else 0
    except (ValueError, IndexError):
        return None


def _free_bytes(path: Path) -> int | None:
    try:
        st = os.statvfs(path)
    except OSError:
        return None
    return st.f_bavail * st.f_frsize


def human_bytes(value: int | None) -> str:
    """Signed, so a delta reads as one. `None` when it was not measured."""
    if value is None:
        return "unmeasured"
    sign = "-" if value < 0 else ""
    size = float(abs(value))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            precision = 0 if unit == "B" else 1
            return f"{sign}{size:.{precision}f} {unit}"
        size /= 1024
    return f"{sign}{size:.1f} TiB"  # unreachable; keeps the type checker honest


# ----------------------------------------------------------- squash landings


#: Pinned, because user diff config would otherwise change the bytes compared.
#: `--binary` puts binary content in the text, so unequal bytes compare unequal.
_DIFF_FLAGS = (
    "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--binary",
    "--ignore-submodules=none", "--diff-algorithm=myers", "--unified=3",
    "--src-prefix=a/", "--dst-prefix=b/",
)
_COMMIT_MARK = b"\0\0commit "
_HUNK_HEADER = re.compile(rb"^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@.*$")


def _git_bytes(*args: str, cwd: Path, timeout: float = READ_TIMEOUT_SECONDS) -> bytes | None:
    """Stdout as bytes: a diff is not guaranteed to decode as UTF-8."""
    proc = _run(["git", *args], cwd=cwd, timeout=timeout, text=False)
    return proc.stdout if proc is not None and proc.returncode == 0 else None


def _changed_paths(root: Path, a: str, b: str) -> set[bytes] | None:
    raw = _git_bytes(
        "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
        "--ignore-submodules=none", a, b, "--", cwd=root,
    )
    return None if raw is None else {p for p in raw.split(b"\0") if p}


def _fingerprint(diff: bytes) -> str | None:
    """A hash of a diff that survives being applied at another line number.

    Deliberately not `git patch-id`: it ignores whitespace, so two tickets
    differing only in indentation — the whole change, in Python — hash alike,
    and its text form drops binary content. This keeps every byte except the
    blob ids and the hunk positions. None for an empty diff.
    """
    kept = bytearray()
    for line in diff.split(b"\n"):  # not splitlines: a bare \r is content
        if line.startswith(b"index "):
            continue
        kept += b"@@\n" if _HUNK_HEADER.match(line) else line + b"\n"
    return hashlib.sha256(bytes(kept)).hexdigest() if kept else None


def landed_by_content(root: Path, rev: str, target: str) -> tuple[str | None, bool]:
    """Did `rev`'s change reach `target` without its commits? `(how, measured)`.

    A squash or rebase leaves the commits unreachable, so ancestry cannot
    answer. Two routes, each comparing the content of the ticket's WHOLE
    change — merge base to tip, so anything committed after the squash is
    part of what must be found:

      identical paths  every path the branch changes is byte-identical (mode
                       included) in the target.
      whole-change     one commit on the target's side has exactly this diff.
      match            Needed once a later commit has edited one of those paths.

    `how` is None when neither holds. A net-empty branch, or one with no
    single merge base, proves nothing and stays blocked. `measured` False
    means git did not answer, which also blocks.
    """
    bases = _out("merge-base", "--all", target, rev, cwd=root)
    if bases is None:
        return None, False
    bases_list = bases.split()
    if len(bases_list) != 1:
        return None, True
    base = bases_list[0]
    changed = _changed_paths(root, base, rev)
    drift = _changed_paths(root, rev, target)
    if changed is None or drift is None:
        return None, False
    if not changed:
        return None, True
    if not changed & drift:
        return f"all {len(changed)} path(s) it changes are identical in {target}", True
    mine = _git_bytes("diff", *_DIFF_FLAGS, base, rev, "--", cwd=root)
    theirs = _git_bytes(
        "log", "-p", "--no-merges", "--no-show-signature", *_DIFF_FLAGS,
        "--format=%x00%x00commit %H", f"{base}..{target}", "--",
        cwd=root, timeout=LANDING_TIMEOUT_SECONDS,
    )
    if mine is None or theirs is None:
        return None, False
    wanted = _fingerprint(mine)
    for chunk in theirs.split(_COMMIT_MARK)[1:]:
        sha, _, body = chunk.partition(b"\n")
        if wanted is not None and _fingerprint(body.strip(b"\n") + b"\n") == wanted:
            return f"its whole change matches commit {sha.decode()[:12]} on {target}", True
    return None, True


# -------------------------------------------------------------- the worktrees


@dataclass(frozen=True)
class Worktree:
    """One record from `git worktree list --porcelain`."""

    path: Path
    head: str
    branch: str | None  # short name; None when detached or bare
    primary: bool
    bare: bool = False
    locked: str | None = None
    prunable: str | None = None

    @property
    def home(self) -> Path:
        return self.path / HOME_DIR

    @property
    def missing(self) -> bool:
        """The admin entry survives a directory somebody deleted by hand."""
        return not self.path.is_dir()

    @property
    def ticket(self) -> str | None:
        if not self.branch:
            return None
        match = ctx_mod._TICKET_RE.match(self.branch)
        return match.group(1) if match else None

    @property
    def epic_slug(self) -> str | None:
        if not self.branch:
            return None
        match = ctx_mod._EPIC_RE.match(self.branch)
        return match.group(1) if match else None

    @property
    def owner_of_epic(self) -> str | None:
        """The epic this worktree RUNS, if it is an owner/planning worktree.

        `epic/<slug>`, or `feature/epic-<slug>` — the branch git-epic-workflow's
        planning step gets from `skt ticket new epic-<slug>` and need not rename.
        """
        if self.epic_slug is not None:
            return self.epic_slug
        match = re.match(r"^epic-(.+)$", self.ticket or "")
        return match.group(1) if match else None

    #: `branch` when there is one, else the recorded HEAD — whatever the
    #: reachability probes below can name this worktree's tip by from the
    #: common repository, which still works after the directory is gone.
    @property
    def rev(self) -> str:
        return self.branch or self.head


def list_worktrees(start: str | Path = ".") -> list[Worktree]:
    """Every worktree of this repository. The primary is always first.

    That ordering is git's own and `publish._parent_home` already relies
    on it; it is what lets the primary checkout be identified without a
    second git call.
    """
    listing = _out("worktree", "list", "--porcelain", cwd=start)
    if not listing:
        return []
    records: list[Worktree] = []
    fields: dict[str, str | None] = {}

    def flush() -> None:
        if not fields.get("worktree"):
            return
        branch = fields.get("branch")
        if branch and branch.startswith("refs/heads/"):
            branch = branch[len("refs/heads/") :]
        records.append(
            Worktree(
                path=Path(str(fields["worktree"])),
                head=fields.get("HEAD") or "",
                branch=branch,
                primary=not records,
                bare="bare" in fields,
                locked=fields.get("locked"),
                prunable=fields.get("prunable"),
            )
        )
        fields.clear()

    for line in listing.splitlines():
        if not line.strip():
            flush()
            continue
        key, _, value = line.partition(" ")
        fields[key] = value.strip() or ""
    flush()
    return records


def primary_checkout(start: str | Path = ".") -> Path | None:
    """The main working tree — NOT `$PWD`'s nearest git toplevel.

    Run from inside a linked worktree those are different paths, and
    every destination this module derives hangs off this one.
    """
    trees = list_worktrees(start)
    return trees[0].path if trees else None


def current_worktree(start: str | Path = ".") -> Path | None:
    top = _out("rev-parse", "--show-toplevel", cwd=start)
    return Path(top) if top else None


# ------------------------------------------------------------ the target ref


def resolve_epic_ref(root: Path, slug: str) -> str | None:
    """`epic/<slug>` locally, else on any remote. None when unknown."""
    for candidate in (f"epic/{slug}", f"origin/epic/{slug}"):
        if _out("rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}", cwd=root):
            return candidate
    refs = _out(
        "for-each-ref", "--format=%(refname:short)", f"refs/remotes/*/epic/{slug}", cwd=root
    )
    if refs:
        return refs.splitlines()[0].strip()
    return None


def discover_epic_slug(root: Path) -> str | None:
    """The epic this checkout is about, if exactly one is discoverable.

    Same derivation as `context.gather`: the current branch when it is an
    `epic/*`, else any `epic/*` ref local or remote — a fresh clone has
    no local one until somebody checks it out.
    """
    branch = _out("branch", "--show-current", cwd=root) or ""
    match = ctx_mod._EPIC_RE.match(branch)
    if match:
        return match.group(1)
    refs = _out(
        "for-each-ref", "--format=%(refname:short)",
        "refs/heads/epic/*", "refs/remotes/*/epic/*", cwd=root,
    )
    # SHARED, not merely "the same idea". This function's docstring claimed
    # "same derivation as context.gather" while gather took the FIRST of however
    # many epic/* refs there were and this one refused unless there was exactly
    # one (SI-20-DF-05). There is one implementation now and both call it.
    return ctx_mod.epic_slug_from_refs(refs or "")


@dataclass(frozen=True)
class DeclaredTickets:
    """The tickets an epic's plan DECLARES, in both spellings.

    A ticket worktree's branch spells the ISSUE (`feature/201-alpha`, the
    assignment block's `feature_branch`); the plan spells the SPEC ID
    (`EP-1`) and joins the two through `github_issue`. Comparing only the
    spec id missed every real ticket, and `build_plan` then fell through
    to ancestry — which also selected unrelated worktrees (#157).
    """

    ids: frozenset[str]
    issues: frozenset[str]
    #: Read from the epic's history because the tip no longer carries a plan
    #: (a finalize removed it). It then adds tickets but is not final: see
    #: `_epic_exclusion`.
    historical: bool = False

    def declares(self, ticket: str | None) -> bool:
        if not ticket:
            return False
        return ticket in self.ids or ctx_mod.issue_number(ticket, strict=True) in self.issues


class PlanUnreadable(Exception):
    """The epic branch's plan exists, or might, but could not be read."""


def epic_declared_tickets(root: Path, epic_ref: str) -> DeclaredTickets | None:
    """The plan on `epic_ref`, read with `git show` — None when it has none.

    `git show <ref>:<path>` rather than a file read: the plan lives on the
    epic branch, and the primary checkout that runs the sweep is usually
    on `main`. Issue numbers go through `context.plan_issue_index`, the
    same join `skt status` uses.

    Fails CLOSED. "No plan" is decided by git saying the path is absent,
    never by a read that failed: that raises :class:`PlanUnreadable`, and
    the sweep refuses rather than fall back to history. A plan present
    with no entries is a plan declaring nothing, not "no plan".
    """
    # `ls-tree` answers "absent" as success with no output; `cat-file -e`
    # exits 128 alike for an absent path and an unreadable ref or object.
    listing = _out("ls-tree", "--name-only", epic_ref, "--", TICKET_PLAN, cwd=root)
    if listing is None:
        raise PlanUnreadable(f"git could not list {TICKET_PLAN} on {epic_ref}")
    historical = False
    source = epic_ref
    if not listing:
        # Finalize removes the plan from the tip; the last commit that had it
        # still says what the epic declared. Absent from all history: no plan.
        removed = _out("rev-list", "-1", epic_ref, "--", TICKET_PLAN, cwd=root)
        if removed is None:
            raise PlanUnreadable(f"git could not search {epic_ref}'s history for {TICKET_PLAN}")
        if not removed:
            return None
        source = f"{removed}^"
        if not _out("rev-parse", "--verify", "--quiet", f"{source}^{{commit}}", cwd=root):
            return None
        before = _out("ls-tree", "--name-only", source, "--", TICKET_PLAN, cwd=root)
        if before is None:
            raise PlanUnreadable(f"git could not list {TICKET_PLAN} at {source}")
        if not before:
            return None
        historical = True
    text = _out("show", f"{source}:{TICKET_PLAN}", cwd=root)
    if text is None:
        raise PlanUnreadable(f"git could not read {TICKET_PLAN} on {source}")
    # Only the `tickets:` list declares tickets: `epic_goals:` and other
    # lists also carry `- id:` items, and may carry a `github_issue`.
    items = ctx_mod.plan_outer_items(ctx_mod.plan_tickets_section(text))
    all_tickets = [tid for tid, _ in items]
    issues = {num for _, num in items if num}
    return DeclaredTickets(
        ids=frozenset(all_tickets), issues=frozenset(issues), historical=historical
    )


def resolve_trunks(root: Path) -> list[str]:
    """Every ref that may be the repository's default branch, on any remote.

    `origin/HEAD`'s target plus every conventional name (`main`, `master`,
    `develop`, `trunk`), as the local branch and as that branch on EVERY
    remote — a fork's `upstream/main` is base history as much as its
    `origin/main`. A commit on any of them is not the epic's own work, so
    more bases only ever select fewer worktrees. Refs at the same commit
    are probed once. Never the branch the primary checkout happens to be
    on: that can be a planning branch holding the whole epic.
    """
    head = _out("symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", cwd=root)
    names = [head.split("/", 1)[1]] if head and "/" in head else []
    names += [n for n in ("main", "master", "develop", "trunk") if n not in names]
    patterns = [p for n in names for p in (f"refs/remotes/*/{n}", f"refs/heads/{n}")]
    # FULL refnames: a short `develop` is ambiguous beside a `develop/` directory.
    listing = _out("for-each-ref", "--format=%(objectname) %(refname)", *patterns, cwd=root)
    exact = re.compile(
        r"^refs/(?:heads|remotes/[^/]+)/(?:" + "|".join(re.escape(n) for n in names) + r")$"
    )
    refs: list[str] = []
    seen: set[str] = set()
    for line in (listing or "").splitlines():
        sha, _, ref = line.partition(" ")
        # for-each-ref matches by prefix: `refs/heads/develop` also lists develop/x.
        if not exact.match(ref):
            continue
        if sha and ref and sha not in seen:
            seen.add(sha)
            refs.append(ref)
    return refs


def epic_bases(root: Path, epic_ref: str, trunks: list[str]) -> list[str] | None:
    """The default branch AS IT STOOD before the epic merged into it, per ref.

    Work reachable from any of these is base history every branch shares,
    not the epic's. Per trunk ref: before the epic lands, the ref itself;
    after a `--no-ff` merge (what finalize does), the first parent of the
    first-parent commit that brought the epic in. None — nothing can be
    told apart — with no trunk, a git failure, or an epic fast-forwarded
    onto the default branch.
    """
    if not trunks:
        return None
    bases: list[str] = []
    for trunk in trunks:
        merged = _ancestry(root, epic_ref, trunk)
        if merged is None:
            return None
        if not merged:
            bases.append(trunk)
            continue
        path = _out(
            "rev-list", "--first-parent", "--ancestry-path", "--reverse",
            f"{epic_ref}..{trunk}", cwd=root,
        )
        merge = (path or "").split()[:1]
        before = (
            _out("rev-parse", "--verify", "--quiet", f"{merge[0]}^1", cwd=root) if merge else None
        )
        if not before or _ancestry(root, epic_ref, before) is not False:
            return None
        bases.append(before)
    return bases


@dataclass(frozen=True)
class EpicWork:
    """The commits that are the epic's TICKETS' work, computed once per plan.

    `unique`: reachable from the epic and from none of the bases — work
    the default branch did not already have. `spine`: the epic branch's
    own first-parent chain — the epic's commits, and the tip of any
    worktree merely cut from the epic (or from a branch cut from it).
    A ticket's tip is in `unique` and not on `spine`.
    """

    unique: frozenset[str]
    spine: frozenset[str]

    def holds_ticket_tip(self, sha: str) -> bool:
        return sha in self.unique and sha not in self.spine


def epic_work(root: Path, epic_ref: str, bases: list[str] | None) -> EpicWork | None:
    """None — nothing selects — when there are no bases or git fails."""
    if bases is None:
        return None
    unique = _out("rev-list", epic_ref, "--not", *bases, cwd=root)
    # Only spine commits that are also unique matter, so the walk is bounded
    # by the epic's own size, not the repository's history.
    spine = _out("rev-list", "--first-parent", epic_ref, "--not", *bases, cwd=root)
    if unique is None or spine is None:
        return None
    return EpicWork(frozenset(unique.split()), frozenset(spine.split()))


def _ancestry(root: Path, ancestor: str, descendant: str) -> bool | None:
    """True/False when git decided, None when it could not (timeout, bad ref).

    Tri-state so membership fails CLOSED, and through this module's own
    runner like every other read in the sweep.
    """
    proc = _git("merge-base", "--is-ancestor", ancestor, descendant, cwd=root)
    if proc is None:
        return None
    return {0: True, 1: False}.get(proc.returncode)


# ----------------------------------------------------------------- the status


@dataclass(frozen=True)
class Status:
    """Everything about one worktree that decides whether it may go."""

    dirty: tuple[str, ...] = ()
    stashes: tuple[str, ...] = ()
    upstream: str | None = None
    unpushed: int | None = None
    target: str | None = None
    not_in_target: int | None = None
    #: How the change is known to have reached `target` although its commits
    #: did not; None when it is not. See `landed_by_content`.
    landed_by: str | None = None
    #: The target's own commits are all on a remote, so a landing there
    #: answers `unpushed` too. Without this, GitHub's delete-branch-on-merge
    #: makes every squash-merged ticket read as unpushed.
    landed_on_remote: bool = False
    missing: bool = False
    locked: str | None = None
    prunable: str | None = None
    unmeasured: tuple[str, ...] = ()
    #: False when the repository has NO remote at all. "Unpushed" is then
    #: a question with no meaning — and the branch ref outlives the
    #: worktree either way — so it is reported and not enforced.
    remotes: bool = True
    #: The live integrity recheck (BS-19, #201). None only for a worktree
    #: that was excluded before it was measured.
    integrity: integ.Integrity | None = None
    #: SKILL_GATES=off: integrity findings are reported as warnings and the
    #: pass may continue past them. Removal is still `git worktree remove`
    #: without --force, so git's own refusals still hold.
    integrity_forced: bool = False

    def _integrity_reasons(self) -> list[str]:
        if self.integrity is None:
            return []
        out = list(self.integrity.summary_lines())
        if self.integrity.retained:
            out.append(
                f"integrity: holds {len(self.integrity.retained)} declared retained evidence "
                "file(s) that removing this worktree would delete — move them out and "
                "re-declare, or SKILL_GATES=off to discard them deliberately"
            )
        return out

    @property
    def blockers(self) -> tuple[str, ...]:
        """Ordered most-actionable first; each names what to do about it."""
        out: list[str] = []
        if self.locked is not None:
            reason = f": {self.locked}" if self.locked else ""
            out.append(f"locked{reason} — `git worktree unlock` first")
        if self.dirty:
            shown = ", ".join(self.dirty[:MAX_REASON_ITEMS])
            more = f" +{len(self.dirty) - MAX_REASON_ITEMS} more" if len(self.dirty) > MAX_REASON_ITEMS else ""
            out.append(f"{len(self.dirty)} uncommitted path(s): {shown}{more}")
        if self.stashes:
            out.append(
                f"{len(self.stashes)} stash entr{'y' if len(self.stashes) == 1 else 'ies'} "
                f"made here: {', '.join(self.stashes[:MAX_REASON_ITEMS])}"
            )
        if self.unpushed and self.remotes and not (self.landed_by and self.landed_on_remote):
            where = self.upstream or "any remote"
            out.append(f"{self.unpushed} commit(s) not pushed to {where}")
        if self.not_in_target and not self.landed_by:
            out.append(f"{self.not_in_target} commit(s) not contained in {self.target}")
        # An evidence gap is not a clean bill of health. `_local_state`
        # makes the same call for `unknown`: at a gate whose job is to
        # refuse while work still exists, "could not tell" must never
        # read as "nothing here".
        for probe in self.unmeasured:
            out.append(f"could not determine {probe} — refusing to guess")
        if not self.integrity_forced:
            out += self._integrity_reasons()
        return tuple(out)

    @property
    def warnings(self) -> tuple[str, ...]:
        out: list[str] = []
        if self.target is None:
            out.append(
                "no epic/target branch known, so containment was not checked "
                "(pass --epic <slug> or --target <ref>)"
            )
        if self.not_in_target and self.landed_by:
            out.append(
                f"{self.not_in_target} commit(s) are not ancestors of {self.target}, but the "
                f"change landed there: {self.landed_by}"
            )
        if not self.remotes:
            out.append(
                f"this repository has no remote, so `pushed` has no meaning here — "
                f"{self.unpushed or 0} commit(s) exist only in this clone, and its "
                "branch ref outlives the worktree"
            )
        if self.integrity_forced:
            out += [f"FORCED (SKILL_GATES=off) past {r}" for r in self._integrity_reasons()]
        return tuple(out)

    @property
    def clean(self) -> bool:
        return not self.blockers


def _stash_entries(root: Path, branch: str | None) -> tuple[tuple[str, ...], bool]:
    """Stash entries attributable to `branch`. (entries, measured).

    See `_STASH_SUBJECT`: the stash is shared between worktrees, so the
    branch recorded in each entry's reflog subject is the only thing
    that says which worktree made it.
    """
    if not _out("rev-parse", "--verify", "--quiet", "refs/stash", cwd=root):
        return (), True  # no stash ref at all: nothing to attribute
    proc = _git("log", "-g", "--format=%gd\t%gs", "refs/stash", cwd=root)
    if proc is None or proc.returncode != 0:
        return (), False
    entries: list[str] = []
    for line in proc.stdout.splitlines():
        name, _, subject = line.partition("\t")
        match = _STASH_SUBJECT.match(subject.strip())
        made_on = match.group("branch") if match else None
        if branch is None:
            # A detached worktree can only own an unattributable entry —
            # and cannot prove it does not, so it blocks.
            if made_on is None or made_on == _STASH_NO_BRANCH:
                entries.append(name or subject.strip())
        elif made_on == branch:
            entries.append(name or subject.strip())
    return tuple(entries), True


def inspect(wt: Worktree, *, root: Path, target: str | None) -> Status:
    """Measure one worktree NOW.

    Called for the plan and then AGAIN immediately before that worktree
    is removed, because a pass over a dozen homes takes minutes and the
    first answer describes the past. Every probe is bounded and an
    unbounded-time failure lands in `unmeasured`, which blocks.
    """
    unmeasured: list[str] = []
    dirty: tuple[str, ...] = ()
    # FIRST, and from the live filesystem: the integrity recheck. A receipt
    # from yesterday is history, never an answer to "is it whole now?".
    integrity = integ.check(root, wt.path)
    if not wt.missing:
        # With its `.git` pointer gone, `git -C <wt>` cannot find the repo and
        # may climb into an ENCLOSING one; ask through the admin entry instead.
        status_args: list[str] = []
        if integrity.pointer_missing:
            common = integ.common_dir(root)
            admin = integ.admin_dir(common, wt.path) if common else None
            if admin is not None:
                status_args = ["--git-dir", str(admin), "--work-tree", str(wt.path)]
        porcelain = None
        if status_args or not integrity.pointer_missing:
            # NOT `_out`: it strips, and the leading space of ` D path` is
            # the whole difference between "deleted from disk" and "staged".
            proc = _git(*status_args, "status", "--porcelain", cwd=wt.path)
            porcelain = proc.stdout if proc is not None and proc.returncode == 0 else None
        if porcelain is None:
            unmeasured.append("the working tree state")
        elif porcelain:
            # ` D` (deleted from disk, still in the index) is a missing tracked
            # file: the integrity recheck reports it as `source_missing`, apart
            # from real uncommitted work. A staged `git rm` (`D `) stays here.
            dirty = tuple(
                line.strip()
                for line in porcelain.splitlines()
                if line.strip() and not _is_home_path(line) and not line.startswith(" D ")
            )

    stashes, measured = _stash_entries(root, wt.branch)
    if not measured:
        unmeasured.append("the stash")

    remotes = bool(_out("remote", cwd=root))
    upstream = _out(
        "rev-parse", "--abbrev-ref", "--symbolic-full-name", f"{wt.rev}@{{upstream}}", cwd=root
    ) or None
    if upstream:
        unpushed = _count("rev-list", "--count", f"{upstream}..{wt.rev}", cwd=root)
    else:
        # No upstream is not "nothing to push": ask what this tip holds
        # that no remote-tracking ref does. Cheap, and it is the honest
        # generalisation of the question.
        unpushed = _count("rev-list", "--count", wt.rev, "--not", "--remotes", cwd=root)
    if unpushed is None:
        unmeasured.append("whether its commits are pushed")

    not_in_target = None
    landed_by = None
    landed_on_remote = False
    if target is not None:
        not_in_target = _count("rev-list", "--count", f"{target}..{wt.rev}", cwd=root)
        if not_in_target is None:
            unmeasured.append(f"whether its commits are contained in {target}")
        elif not_in_target:
            landed_by, landing_measured = landed_by_content(root, wt.rev, target)
            if not landing_measured:
                unmeasured.append(f"whether its change landed in {target} by squash or rebase")
            elif landed_by:
                landed_on_remote = (
                    _count("rev-list", "--count", target, "--not", "--remotes", cwd=root) == 0
                )
    else:
        # NO TARGET IS AN EVIDENCE GAP, NOT A CLEAN BILL OF HEALTH, and this is
        # the one branch that used to treat it as the latter. `blockers` says it
        # four lines down -- "could not tell" must never read as "nothing here"
        # -- and `unpushed is None` already obeys it. Containment did not: with
        # target None the question was never ASKED, so it never became a blocker
        # and never appeared in `unmeasured` either.
        #
        # It is reachable in the ordinary case. `discover_epic_slug` returns a
        # slug only when exactly one `epic/*` ref exists (sweep.py:419); this
        # repository has sixteen, so it returns None, `epic_ref` is None, and
        # `resolved_target` is None. Without an explicit --epic the worktree and
        # narrowing exclusions above are also skipped, because both are guarded
        # on `epic` being truthy. A pushed, clean worktree then read
        # "clean -- no blocker", and a sweep planned to retire 23 of them
        # including the epic's own and every in-flight ticket worktree of the
        # wave (SI-20-DF-04, severity data-loss-adjacent).
        #
        # Refusing here costs a flag and nothing else: pass --epic <slug> or
        # --target <ref> and the question becomes answerable again.
        unmeasured.append(
            "whether its commits are contained anywhere — no target could be "
            "resolved; pass --epic <slug> or --target <ref>"
        )

    return Status(
        dirty=dirty,
        stashes=stashes,
        upstream=upstream,
        unpushed=unpushed,
        target=target,
        not_in_target=not_in_target,
        landed_by=landed_by,
        landed_on_remote=landed_on_remote,
        missing=wt.missing,
        locked=wt.locked,
        prunable=wt.prunable,
        unmeasured=tuple(unmeasured),
        remotes=remotes,
        integrity=integrity,
        integrity_forced=gates_off(),
    )


def gates_off() -> bool:
    """The owner's force path: gates warn, and SKILL_GATES=off walks past them."""
    return os.environ.get("SKILL_GATES") == "off"


def _pointerless(trees: list[Worktree]) -> list[Worktree]:
    """Linked worktrees whose directory stands but whose `.git` is gone.

    `git worktree prune` calls these prunable and deletes their admin entry —
    the index and HEAD that `git worktree repair` needs to restore them.
    """
    return [
        t for t in trees
        if not t.primary and not t.bare and t.path.is_dir() and not (t.path / ".git").exists()
    ]


def _is_home_path(porcelain_line: str) -> bool:
    """Does this `status --porcelain` line describe the worktree's home?

    See :data:`HOME_DIR`. Porcelain lines are `XY <path>` with a possible
    `-> <path>` rename tail, and a quoted path when it needs escaping.
    """
    body = porcelain_line[2:].strip().strip('"')
    body = body.split(" -> ")[-1].strip().strip('"')
    return body == HOME_DIR or body.startswith(HOME_DIR + "/")


# ------------------------------------------------------------------- the gate


@dataclass(frozen=True)
class Verdict:
    """What `skill-manager home close-out` established, if anything."""

    ran: bool
    clean: bool
    exit_code: int | None = None
    reason: str = ""
    fix: str = ""
    blockers: tuple[str, ...] = ()
    #: This is OUR fault or a broken home, not a safety skip — see the
    #: module docstring on gate exit 2.
    fault: bool = False
    #: A statement about the DESTINATION, identical for every worktree.
    frozen: bool = False


def _tail(proc: subprocess.CompletedProcess, limit: int = 400) -> str:
    blob = ((proc.stderr or "") + (proc.stdout or "")).strip()
    line = next((ln.strip() for ln in reversed(blob.splitlines()) if ln.strip()), "")
    return line[:limit]


def _render_blockers(payload: dict) -> tuple[str, ...]:
    """The CLI's own remedy strings, verbatim.

    close-change.sh carries the scar that motivates "verbatim": a regex
    over someone else's sentence rewrote the conflicted-file list — where
    `skill-manager.toml`, the most commonly conflicted file, matched the
    token — into a path in a different repository. The CLI owns the
    remedy; a second opinion here is a second thing to keep in step.
    """
    out: list[str] = []
    for entry in payload.get("blockers") or []:
        if not isinstance(entry, dict):
            continue
        line = f"{entry.get('unit', '?')} ({entry.get('status', '?')})"
        detail = entry.get("detail")
        if detail:
            line += f" — {detail}"
        for conflict in (entry.get("conflicts") or [])[:MAX_REASON_ITEMS]:
            line += f"\n    conflict  {conflict}"
        remedy = entry.get("remedy")
        if remedy:
            line += f"\n    run: {remedy}"
        out.append(line)
    for repo in payload.get("repos") or []:
        if not isinstance(repo, dict) or not repo.get("blocked"):
            continue
        line = f"{repo.get('repo', '?')} (mono-repo)"
        if repo.get("detail"):
            line += f" — {repo['detail']}"
        if repo.get("remedy"):
            line += f"\n    run: {repo['remedy']}"
        out.append(line)
    # MRC-23 (skill-manager #508): a cache tree holding a hand edit is a
    # blocker of its own (`trees`), not a unit. Rendered the same way, so a
    # refusal over one names the path and the CLI's remedy, verbatim.
    for entry in payload.get("trees") or []:
        if not isinstance(entry, dict):
            continue
        line = f"{entry.get('path', '?')} (edited cache tree)"
        reason = entry.get("reason")
        if reason:
            line += f" — {reason}"
        remedy = entry.get("remedy")
        if remedy:
            line += f"\n    run: {remedy}"
        out.append(line)
    return tuple(out)


def _verdict_says_unsafe(payload: dict) -> bool:
    """Did the verdict document itself say no?

    Two spellings, measured against the shipped CLI: the live payload
    carries `safe` (with `exitCode`, `units`, `blockers`), and its
    `not_a_home` refusal carries BOTH `safe` and `clean`. `clean` is also
    what git-issue-workflow's `complete.md` documents. Reading only one of
    them would make a refusal from the other spelling read as consent, so
    both are honoured and neither is required.
    """
    return payload.get("clean") is False or payload.get("safe") is False


def cli_has_close_out(cli: Path) -> bool:
    """Does this CLI answer `home close-out --into`?

    Probed the way close-change.sh probes it — on the flag, not on a
    version — because a pin that predates the gate would otherwise
    "succeed" at running it.
    """
    proc = _run(
        [str(cli), "home", "close-out", "--help"],
        timeout=READ_TIMEOUT_SECONDS,
        env=_cli_env(),
    )
    if proc is None:
        return False
    return "--into" in ((proc.stdout or "") + (proc.stderr or ""))


def resolve_gate_cli(destination: Path, *also: Path) -> tuple[Path | None, str]:
    """A skill-manager that can answer the gate. (cli, why-not).

    The destination home's own pin first — it is the home the verdict is
    about — then any other home the caller offers (the primary
    checkout's, which is the destination unless `--into` moved it), then
    whatever is on PATH. Which executable runs the gate does not change
    the verdict: `--home` and `--into` are what the verdict is about.

    A sweep with NO such CLI refuses outright rather than removing
    anything. close-change.sh states the rule and it is the right one: a
    gate that cannot run has established nothing, and "nothing
    established" must never be spent as "safe".
    """
    candidates: list[Path] = []
    pin = _cli(destination)
    for home in (destination, *also):
        candidate = _cli(home)
        if candidate.is_file() and candidate not in candidates:
            candidates.append(candidate)
    on_path = shutil.which("skill-manager")
    if on_path and Path(on_path) not in candidates:
        candidates.append(Path(on_path))
    for candidate in candidates:
        if cli_has_close_out(candidate):
            return candidate, ""
    if not candidates:
        return None, (
            f"no skill-manager CLI found — {pin} does not exist and none is on PATH"
        )
    return None, (
        "no skill-manager with a `home close-out` subcommand was found (tried: "
        + ", ".join(str(c) for c in candidates)
        + ")"
    )


#: The schema id of `skill-manager cache report --json` this reads.
CACHE_REPORT_SCHEMA = "cache-report/v1"


def home_cost(cli: Path, home: Path) -> dict | None:
    """What `cache report` measured this home to cost. None when it did not say.

    Reads only. The answer is the CLI's `home_totals`: `private_bytes`
    is what removing the home frees, and is None with `measured` false
    where the platform has no instrument for it. A CLI that predates
    `cache report`, a home it will not read, or a deadline all give
    None: a size nobody measured is not reported as zero.
    """
    if not home.is_dir():
        return None
    proc = _run(
        [str(cli), "cache", "report", "--home", str(home), "--json"],
        timeout=READ_TIMEOUT_SECONDS,
        env=_cli_env(),
    )
    if proc is None or proc.returncode != 0:
        return None
    try:
        doc = json.loads(proc.stdout)
    except ValueError:
        return None
    if not isinstance(doc, dict) or doc.get("schema") != CACHE_REPORT_SCHEMA:
        return None
    totals = doc.get("home_totals")
    if not isinstance(totals, dict):
        return None
    instrument = doc.get("instrument") if isinstance(doc.get("instrument"), dict) else {}
    private = totals.get("private_bytes")
    return {
        "private_bytes": private if isinstance(private, int) else None,
        "apparent_bytes": totals.get("apparent_bytes"),
        "measured": bool(totals.get("measured")) and isinstance(private, int),
        "instrument": instrument.get("name"),
        "reason": instrument.get("reason"),
    }


def release_command(cli: Path | str, home: Path, *, dry_run: bool = False) -> list[str]:
    """`skill-manager repo release --all --home <home>`: what gives a home's mono-repos back."""
    argv = [str(cli), "repo", "release", "--all", "--home", str(home)]
    return argv + ["--dry-run"] if dry_run else argv


@dataclass
class Release:
    """What releasing a home's mono-repo checkouts did."""

    repos: tuple[str, ...] = ()
    #: None when the home holds no mono-repo and nothing was run.
    command: str | None = None
    exit_code: int | None = None
    ok: bool = True
    reason: str = ""


def release_repos(cli: Path, home: Path, *, dry_run: bool = False) -> Release:
    """Give back every mono-repo checkout a home holds, before the home is deleted.

    A child home holds a mono-repo as a git worktree of the PRIMARY clone
    in its parent. Deleting the home's directory removes that worktree's
    files and leaves the primary naming a worktree that is gone, with the
    home's branch still there (skill-manager DEF-MRC12-001). `repo release
    --all` removes the worktree from the primary (`git worktree remove`,
    then prune) and drops the records; it never touches the primary.

    Run only after the close-out gate accepted the home: release refuses a
    checkout holding uncommitted edits or commits its parent lacks, which
    is the gate's own rule, so a refusal here means the gate was not asked.

    A home that holds no mono-repo runs nothing, so a repository that has
    none pays nothing for this.
    """
    held = tuple(monorepo.names(home))
    if not held:
        return Release()
    argv = release_command(cli, home, dry_run=dry_run)
    command = " ".join(argv)
    proc = _run(argv, timeout=GATE_TIMEOUT_SECONDS, env=_cli_env())
    if proc is None:
        return Release(repos=held, command=command, ok=False,
                       reason=f"`{command}` did not finish inside {GATE_TIMEOUT_SECONDS:.0f}s")
    if proc.returncode != 0:
        return Release(repos=held, command=command, exit_code=proc.returncode, ok=False,
                       reason=f"`repo release --all` exited {proc.returncode} for "
                              f"{', '.join(held)}: {_tail(proc)}".rstrip(": "))
    return Release(repos=held, command=command, exit_code=0)


def close_out(cli: Path, home: Path, destination: Path) -> Verdict:
    """Run the home gate for one worktree. Writes nothing; re-runnable."""
    if not home.is_dir():
        # Nothing to destroy. A worktree made by a bare `git worktree
        # add` has no home, and saying "gate refused" about a directory
        # that does not exist would be a lie in the safe direction that
        # still stops a legitimate sweep.
        return Verdict(ran=False, clean=True, reason=f"no Skill Manager home at {home}")
    argv = [
        str(cli), "home", "close-out",
        "--home", str(home),
        "--into", str(destination),
        "--json",
    ]
    proc = _run(argv, timeout=GATE_TIMEOUT_SECONDS, env=_cli_env())
    if proc is None:
        return Verdict(
            ran=True, clean=False,
            reason=f"the home gate did not finish inside {GATE_TIMEOUT_SECONDS:.0f}s",
            fix=" ".join(argv[:-1]),
        )
    # Decoded BEFORE the exit codes are classified, because the CLI's own
    # `not_a_home` payload carries the best sentence anybody could write
    # about it — including the corrected path. Re-deriving that message
    # here would be a worse copy of one already in hand.
    payload: dict = {}
    if proc.stdout.strip():
        try:
            decoded = json.loads(proc.stdout)
            payload = decoded if isinstance(decoded, dict) else {}
        except json.JSONDecodeError:
            payload = {}
    if proc.returncode == GATE_EXIT_NOT_A_HOME:
        told = str(payload.get("message") or "").strip()
        return Verdict(
            ran=True, clean=False, exit_code=proc.returncode, fault=True,
            reason=(
                f"skill-manager says {home} is not a Skill Manager home (exit 2), so "
                "NOTHING about this worktree was assessed"
                + (f" — {told}" if told else "")
            ),
            fix=(
                "check that path is the home and not the worktree directory — exit 2 is "
                "the one standing between a typo and a silent 'safe' verdict"
            ),
        )
    if proc.returncode == GATE_EXIT_FROZEN:
        return Verdict(
            ran=True, clean=False, exit_code=proc.returncode, frozen=True,
            reason=(
                f"the destination home {destination} has policy `frozen`, so the gate was "
                "refused and nothing was attempted"
            ),
            fix=f"skill-manager home policy live --home {destination}   # or pass --into <home>",
        )
    if not payload:
        # close-change.sh's rule: an empty verdict establishes nothing,
        # whatever the exit code was. `--json` swallowed the reason, so
        # the fix is to re-run it without.
        return Verdict(
            ran=True, clean=False, exit_code=proc.returncode,
            reason=f"the home gate produced no verdict (exit {proc.returncode}); {_tail(proc)}".strip("; "),
            fix=" ".join(argv[:-1]),
        )
    if payload.get("error"):
        return Verdict(
            ran=True, clean=False, exit_code=proc.returncode, fault=True,
            reason=str(payload.get("message") or payload["error"]),
            fix=" ".join(argv[:-1]),
        )
    blockers = _render_blockers(payload)
    clean = proc.returncode == 0 and not _verdict_says_unsafe(payload) and not blockers
    if clean and not permits_removal(payload):
        return Verdict(ran=True, clean=False, exit_code=0, fault=True,
                       reason="expected a home safety verdict, received incompatible JSON",
                       fix=" ".join(argv[:-1]))
    if clean:
        return Verdict(ran=True, clean=True, exit_code=0, reason="home gate clean")
    return Verdict(
        ran=True, clean=False, exit_code=proc.returncode,
        reason=(
            f"the home gate refused: this worktree's home still holds work that removing "
            f"it would destroy ({len(blockers)} blocker(s))"
            if blockers else "the home gate refused"
        ),
        blockers=blockers,
        fix=" ".join(argv[:-1]),
    )


# ------------------------------------------------------------------- the plan


@dataclass
class Candidate:
    worktree: Worktree
    status: Status
    #: Why this worktree is not a candidate at all, if it is not.
    excluded: str | None = None


@dataclass
class Plan:
    root: Path
    destination: Path | None
    target: str | None
    epic: str | None
    current: Path | None
    #: True when `--epic` was passed, so the candidate set was NARROWED.
    #: A discovered epic sets `target` only. See `_epic_exclusion`.
    scoped: bool = False
    candidates: list[Candidate] = field(default_factory=list)
    error: str | None = None
    fix: str = ""

    @property
    def sweepable(self) -> list[Candidate]:
        return [c for c in self.candidates if c.excluded is None]


def _epic_exclusion(
    wt: Worktree,
    slug: str,
    epic_ref: str,
    declared: DeclaredTickets | None,
    root: Path,
    *,
    work: EpicWork | None,
) -> str | None:
    """Why this worktree is NOT one of epic `slug`'s tickets; None if it is.

    There is no single fact in git that says "this worktree belongs to
    that epic", so membership needs positive evidence and fails CLOSED:
    a worktree left standing costs a `skt ticket close`, one removed by
    mistake costs its home.

    1. **A plan on the epic branch is authoritative.** The worktree's
       ticket is declared there — by spec id (`feature/<id>`), or by the
       issue number its `feature/<issue>-<slug>` branch leads with,
       joined through `github_issue`. A plan miss is final. A plan read
       from history (removed from the tip at finalize) declares the same
       way, but a miss falls through to rule 2.
    2. **With no plan,** its tip must be ticket work in `work`: reachable
       from the epic, on none of the bases — the default branch, local
       and remote, as it stood before the epic merged — and not one of
       the epic's own first-parent commits (#390: tickets branched from
       old epic tips and merged back, epic since finalized).

    **Shared ancestry alone never establishes membership (#157).** Every
    commit on the epic's base history is "contained" in the epic; once
    the epic is merged, everything cut from main descends from its tip; a
    worktree cut from the epic with no work of its own sits on the epic's
    spine; and a slug in a branch name is a coincidence of spelling. None
    of those selects a worktree. A git error, or no bases, selects nothing.

    A worktree on another `epic/*` branch is never a ticket; with no
    plan, neither is a `feature/epic-*` planning worktree. The epic's own
    is excluded by `build_plan` before asking.
    """
    if wt.epic_slug is not None:
        return f"another epic's own worktree (epic/{wt.epic_slug}), not a ticket of epic {slug}"
    if declared is not None and declared.declares(wt.ticket):
        return None
    if declared is not None and not declared.historical:
        return (
            f"not part of epic {slug} (not declared in {TICKET_PLAN} on {epic_ref}, "
            "by spec id or github_issue)"
        )
    if wt.owner_of_epic is not None:
        return f"the planning worktree of epic {wt.owner_of_epic}, not a ticket of epic {slug}"
    if work is None:
        return (
            f"not part of epic {slug} (no plan on the epic branch, and its work cannot be "
            "told apart from the default branch's: none of main/master/develop/trunk "
            "resolved, git did not answer, or one of them holds the epic without a "
            "--no-ff merge commit of its own (e.g. fast-forwarded onto it); remove it "
            "with `skt ticket close <ticket>`)"
        )
    # The live tip — the same commit `inspect` judges — not the listing's HEAD.
    tip = _out("rev-parse", "--verify", "--quiet", f"{wt.rev}^{{commit}}", cwd=root)
    if not tip:
        return f"not part of epic {slug} (git could not resolve its tip {wt.rev})"
    if work.holds_ticket_tip(tip):
        return None
    return (
        f"not part of epic {slug} (no plan on the epic branch, and its tip is not ticket "
        f"work merged into epic/{slug}: unmerged, already on the default branch, or "
        "the epic's own commit)"
    )


def build_plan(
    *,
    start: str | Path = ".",
    epic: str | None = None,
    target: str | None = None,
    into: str | Path | None = None,
) -> Plan:
    """Enumerate and measure. Read-only: this is what `list` prints."""
    trees = list_worktrees(start)
    if not trees:
        return Plan(
            root=Path(start).resolve(), destination=None, target=None, epic=epic,
            current=None,
            error="not inside a git repository, or git could not list its worktrees",
            fix="cd into the primary checkout of the repository whose worktrees you want",
        )
    root = trees[0].path
    current = current_worktree(start)

    slug = epic or discover_epic_slug(root)
    epic_ref = resolve_epic_ref(root, slug) if slug else None
    if epic and epic_ref is None:
        return Plan(
            root=root, destination=None, target=None, epic=epic, current=current,
            error=f"no branch epic/{epic} exists locally or on any remote",
            fix=(
                "git fetch origin, then pass --epic <slug> exactly as the branch spells it. "
                "If the epic is finished and its branch deleted, --epic cannot tell its "
                "tickets apart; drop it and run: skt ticket sweep --target origin/main "
                "(removes only worktrees whose work landed there)"
            ),
        )
    resolved_target = target or epic_ref

    if into is not None:
        destination = Path(into).expanduser().resolve()
    else:
        # THE MAIN WORKING TREE'S home, never `homes.find_home(".")` —
        # see the module docstring.
        destination = root / HOME_DIR

    # Only an explicit --epic narrows, so only then is membership computed.
    try:
        declared = epic_declared_tickets(root, epic_ref) if epic and epic_ref else None
    except PlanUnreadable as exc:
        return Plan(
            root=root, destination=destination, target=resolved_target, epic=slug,
            current=current, scoped=True,
            error=f"{exc}; without it epic {epic}'s tickets cannot be told apart, "
                  "so nothing was selected",
            fix="re-run once git answers; check the repository with `git fsck` if it keeps failing",
        )
    work = (
        epic_work(root, epic_ref, epic_bases(root, epic_ref, resolve_trunks(root)))
        if epic and epic_ref and (declared is None or declared.historical) else None
    )
    plan = Plan(
        root=root, destination=destination, target=resolved_target, epic=slug,
        current=current, scoped=epic is not None,
    )
    for wt in trees:
        excluded: str | None = None
        if wt.primary:
            excluded = "the primary checkout — never removed"
        elif wt.bare:
            excluded = "a bare worktree — never removed"
        elif current is not None and wt.path.resolve() == current.resolve():
            excluded = (
                "the worktree this command is running IN — run the sweep from the "
                f"primary checkout instead: git -C {root} … / cd {root}"
            )
        elif epic and wt.owner_of_epic == epic:
            # The worktree the operator runs the epic FROM. Its tip is the
            # epic branch, so it is trivially "contained" — and an --epic
            # sweep is how its tickets are retired, not the epic (#390).
            excluded = (
                f"the epic's own worktree — an --epic sweep retires epic {epic}'s "
                "tickets, never the epic; remove it on its own once the epic is finalized"
            )
        elif epic:
            # Only an EXPLICIT --epic narrows. A DISCOVERED slug sets the
            # containment target and nothing else: silently sweeping a
            # subset because one epic branch happened to exist is the
            # kind of surprise a destructive command must not have.
            excluded = _epic_exclusion(wt, epic, epic_ref, declared, root, work=work)
        status = inspect(wt, root=root, target=resolved_target) if excluded is None else Status(
            missing=wt.missing, locked=wt.locked, prunable=wt.prunable, target=resolved_target
        )
        plan.candidates.append(Candidate(worktree=wt, status=status, excluded=excluded))
    return plan


# ------------------------------------------------------------------ the sweep


@dataclass
class Step:
    ticket: str | None
    path: Path
    branch: str | None
    #: planned | removed | skipped | failed | excluded
    action: str
    reasons: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    fix: str = ""
    #: What the integrity recheck found missing BEFORE this pass touched it.
    integrity_kinds: tuple[str, ...] = ()
    #: `home_cost` of the worktree's home, read just before its removal.
    home_cost: dict | None = None
    #: The mono-repos the worktree's home holds, and the release that gives
    #: their checkouts back before the home goes (planned, or as it ran).
    mono_repos: tuple[str, ...] = ()
    release: str | None = None
    release_exit: int | None = None


@dataclass
class SweepResult:
    plan: Plan
    dry_run: bool
    steps: list[Step] = field(default_factory=list)
    pruned: bool = False
    prune_error: str = ""
    free_before: int | None = None
    free_after: int | None = None
    abandoned: str = ""
    #: Sweepable worktrees the abandoned pass never reached. Reported so a
    #: summary after an abandonment is not silently short.
    not_reached: int = 0
    exit_code: int = EXIT_OK

    @property
    def prior_missing(self) -> list[Step]:
        """Steps whose worktree was ALREADY missing data when the pass reached it."""
        return [s for s in self.steps if s.integrity_kinds]

    @property
    def free_delta(self) -> int | None:
        if self.free_before is None or self.free_after is None:
            return None
        return self.free_after - self.free_before

    def count(self, action: str) -> int:
        return sum(1 for s in self.steps if s.action == action)

    @property
    def homes_private_bytes(self) -> int | None:
        """Measured private bytes of the homes this pass removed; None if none was measured."""
        measured = [
            s.home_cost["private_bytes"] for s in self.steps
            if s.action == "removed" and s.home_cost and s.home_cost["measured"]
        ]
        return sum(measured) if measured else None


def sweep(
    *,
    start: str | Path = ".",
    epic: str | None = None,
    target: str | None = None,
    into: str | Path | None = None,
    yes: bool = False,
) -> SweepResult:
    """Retire every sweepable worktree that passes its own gate.

    Refuses by default: without `yes` this returns the plan with every
    sweepable worktree marked `planned` and nothing touched.
    """
    plan = build_plan(start=start, epic=epic, target=target, into=into)
    result = SweepResult(plan=plan, dry_run=not yes)
    if plan.error:
        result.exit_code = EXIT_FAILED
        return result
    for candidate in plan.candidates:
        if candidate.excluded is not None:
            result.steps.append(
                Step(
                    ticket=candidate.worktree.ticket,
                    path=candidate.worktree.path,
                    branch=candidate.worktree.branch,
                    action="excluded",
                    reasons=(candidate.excluded,),
                )
            )
    if result.dry_run:
        for candidate in plan.sweepable:
            status = candidate.status
            # Read from the home's records: no CLI is started by a dry run.
            held = tuple(monorepo.names(candidate.worktree.home))
            release = (
                " ".join(release_command("skill-manager", candidate.worktree.home)) if held else None
            )
            result.steps.append(
                Step(
                    ticket=candidate.worktree.ticket,
                    path=candidate.worktree.path,
                    branch=candidate.worktree.branch,
                    action="planned" if status.clean else "skipped",
                    reasons=status.blockers,
                    notes=status.warnings + _prunable_note(candidate.worktree)
                    + ((f"holds mono-repo {', '.join(held)} — after the gate accepts and before "
                        f"removal would run: {release}",) if held else ()),
                    fix=_integrity_fix(status),
                    integrity_kinds=_kinds(status),
                    mono_repos=held,
                    release=release,
                )
            )
        return result

    if plan.target is None:
        # A removal pass whose containment question was never asked is a
        # removal pass with one safety property silently missing. The dry
        # run above still lists and warns; the destructive run refuses
        # until somebody names what "merged" means here (#390).
        plan.error = (
            "no epic/target branch is known, so whether each worktree's commits "
            "landed anywhere cannot be checked; nothing was removed"
        )
        plan.fix = (
            "re-run with --epic <slug> or --target <ref> "
            "(e.g. --target origin/main)"
        )
        result.exit_code = EXIT_FAILED
        return result

    if plan.destination is None or not plan.destination.is_dir():
        plan.error = f"the destination home does not exist at {plan.destination}"
        plan.fix = (
            f"the main working tree {plan.root} has no home — bootstrap it, or pass "
            "--into <home>"
        )
        result.exit_code = EXIT_FAILED
        return result
    cli, why_not = resolve_gate_cli(plan.destination, plan.root / HOME_DIR)
    if cli is None:
        # A gate that cannot run has established nothing, and "nothing
        # established" must never be spent as "safe".
        plan.error = f"{why_not}, so the home gate cannot run and nothing was removed"
        plan.fix = "skt sync skill-manager   # then re-run"
        result.exit_code = EXIT_FAILED
        return result

    result.free_before = _free_bytes(plan.root)
    queue = plan.sweepable
    for index, candidate in enumerate(queue):
        wt = candidate.worktree
        step = Step(ticket=wt.ticket, path=wt.path, branch=wt.branch, action="skipped")
        # RE-MEASURED here, immediately before this worktree is removed.
        # The plan above is minutes old by now.
        status = inspect(wt, root=plan.root, target=plan.target)
        candidate.status = status
        if status.integrity is not None:
            # History only: appended, never read back to decide anything.
            integ.record_receipt(plan.root, status.integrity)
        step.notes = status.warnings + _prunable_note(wt)
        step.integrity_kinds = _kinds(status)
        if not status.clean:
            step.reasons = status.blockers
            step.fix = _integrity_fix(status)
            result.steps.append(step)
            continue
        verdict = close_out(cli, wt.home, plan.destination)
        if verdict.frozen:
            step.action = "skipped"
            step.reasons = (verdict.reason,)
            step.fix = verdict.fix
            result.steps.append(step)
            result.abandoned = verdict.reason
            result.not_reached = len(queue) - index - 1
            result.exit_code = EXIT_FROZEN_DESTINATION
            break
        if not verdict.clean:
            step.action = "failed" if verdict.fault else "skipped"
            step.reasons = (verdict.reason, *verdict.blockers)
            step.fix = verdict.fix
            result.steps.append(step)
            continue
        if not verdict.ran:
            step.notes += (verdict.reason,)
        # Read while the home still exists; it is the only moment it can be.
        step.home_cost = home_cost(cli, wt.home)
        # The gate accepted, so nothing of a mono-repo checkout would be
        # lost: give each back to the primary clone before the directory
        # that holds it goes. A refusal stops this removal, never the pass.
        released = release_repos(cli, wt.home)
        step.mono_repos = released.repos
        step.release = released.command
        step.release_exit = released.exit_code
        if not released.ok:
            step.action = "failed"
            step.reasons = (released.reason,)
            step.fix = (
                f"{released.command}   # run it yourself to see why; the worktree was NOT removed"
            )
            result.steps.append(step)
            continue
        if released.repos:
            step.notes += (
                f"released mono-repo {', '.join(released.repos)} from this home "
                "(skill-manager repo release --all): its git worktree is removed from the "
                "primary clone, which is untouched",
            )
        removed = _run(
            ["git", "worktree", "remove", str(wt.path)],
            cwd=plan.root,
            timeout=REMOVE_TIMEOUT_SECONDS,
        )
        if removed is None or removed.returncode != 0:
            step.action = "failed"
            detail = _tail(removed) if removed is not None else "git did not return"
            step.reasons = (f"git worktree remove refused: {detail}",)
            step.fix = (
                f"git -C {plan.root} worktree remove {wt.path}   # run it yourself to see why "
                "— --force is NOT the answer here"
            )
            result.steps.append(step)
            continue
        step.action = "removed"
        kept = (
            f"branch {wt.branch} kept — delete it once the change has landed"
            if wt.branch
            else "detached HEAD; there was no branch to keep"
        )
        step.notes += (kept,)
        result.steps.append(step)

    # NOT when a worktree has lost its `.git` pointer: prune would delete the
    # admin entry that is the only way back (#201). Never forced past.
    pointerless = _pointerless(list_worktrees(plan.root))
    if pointerless:
        result.prune_error = (
            "skipped — " + ", ".join(str(t.path) for t in pointerless[:MAX_REASON_ITEMS])
            + " lost its .git pointer, and prune would delete the admin entry that "
            "`git worktree repair` restores it from"
        )
    else:
        pruned = _run(["git", "worktree", "prune"], cwd=plan.root, timeout=READ_TIMEOUT_SECONDS)
        result.pruned = pruned is not None and pruned.returncode == 0
        if not result.pruned:
            result.prune_error = _tail(pruned) if pruned is not None else "git did not return"
    result.free_after = _free_bytes(plan.root)
    if result.exit_code == EXIT_OK and result.count("failed"):
        result.exit_code = EXIT_FAILED
    return result


def _kinds(status: Status) -> tuple[str, ...]:
    return tuple(status.integrity.kinds()) if status.integrity is not None else ()


def _integrity_fix(status: Status) -> str:
    """The supported recovery commands — never reset, clean or --force."""
    if status.integrity is None:
        return ""
    return "\n         ".join(status.integrity.fixes())


def _prunable_note(wt: Worktree) -> tuple[str, ...]:
    if wt.prunable is not None:
        return (f"prunable: {wt.prunable or 'git says so'} — `git worktree prune` clears the entry",)
    if wt.missing:
        return ("the directory is gone; only git's admin entry remains",)
    return ()


# ---------------------------------------------------------------- rendering


def _label(wt_ticket: str | None) -> str:
    return (wt_ticket or "-")[:16].ljust(16)


def _header(plan: Plan) -> list[str]:
    """The three facts a reader has to check before trusting the rest."""
    if plan.epic is None:
        epic = "epic       none discoverable"
    else:
        scope = "scoped to it" if plan.scoped else "discovered; the candidate set is NOT narrowed"
        epic = f"epic       {plan.epic} ({scope})"
    target = (
        f"target     {plan.target} — commits must be contained in it, or their change landed"
        if plan.target
        else "target     none — containment NOT checked (pass --epic <slug> or --target <ref>)"
    )
    return [epic, target, f"home       close-out destination: {plan.destination}"]


def render_list(plan: Plan) -> str:
    if plan.error:
        lines = [f"error: {plan.error}"]
        if plan.fix:
            lines.append(f"fix:   {plan.fix}")
        return "\n".join(lines)
    lines = [f"skt ticket list — {plan.root}", *_header(plan)]
    linked = [c for c in plan.candidates if not c.worktree.primary]
    if not linked:
        lines.append("  no linked worktrees — nothing to sweep")
        return "\n".join(lines)
    for candidate in plan.candidates:
        wt, status = candidate.worktree, candidate.status
        flags = []
        if wt.primary:
            flags.append("primary")
        if plan.current is not None and wt.path.resolve() == plan.current.resolve():
            flags.append("current")
        if wt.missing:
            flags.append("MISSING")
        if wt.prunable is not None:
            flags.append("prunable")
        if wt.locked is not None:
            flags.append("locked")
        suffix = f"  [{', '.join(flags)}]" if flags else ""
        lines.append(f"  {_label(wt.ticket)} {wt.path}{suffix}")
        lines.append(f"      branch  {wt.branch or '(detached)'} @{(wt.head or '')[:8]}")
        if candidate.excluded is not None:
            lines.append(f"      excluded  {candidate.excluded}")
            continue
        if status.integrity is not None:
            integ_state = status.integrity
            if integ_state.intact:
                held = (f", {len(integ_state.retained)} retained evidence file(s) held"
                        if integ_state.retained else "")
                lines.append(
                    f"      integrity  intact {integ_state.handle} (measured now"
                    f"{'' if integ_state.manifest else ', no manifest declared'}{held})"
                )
            else:
                lines.append(
                    f"      integrity  {integ_state.handle}: {', '.join(integ_state.kinds()) or 'unmeasured'}"
                    " — measured now; an earlier receipt does not answer this"
                )
            for fix in integ_state.fixes():
                lines.append(f"      recover {fix}")
        if status.clean:
            lines.append("      clean   no blocker — this worktree may be retired")
        for blocker in status.blockers:
            lines.append(f"      BLOCKED {blocker}")
        for warning in status.warnings:
            lines.append(f"      note    {warning}")
        for note in _prunable_note(wt):
            lines.append(f"      note    {note}")
    sweepable = plan.sweepable
    lines.append("")
    lines.append(
        f"{len(sweepable)} sweepable, {sum(1 for c in sweepable if c.status.clean)} with no "
        f"blocker, {len(plan.candidates) - len(sweepable)} excluded"
    )
    lines.append("next       skt ticket sweep            # the plan, nothing removed")
    lines.append("           skt ticket sweep --yes      # retire the unblocked ones")
    return "\n".join(lines)


def render_sweep(result: SweepResult) -> str:
    plan = result.plan
    if plan.error:
        lines = [f"error: {plan.error}"]
        if plan.fix:
            lines.append(f"fix:   {plan.fix}")
        return "\n".join(lines)
    lines = [
        f"skt ticket sweep{' (dry run)' if result.dry_run else ''} — {plan.root}",
        *_header(plan),
    ]
    mark = {
        "planned": "would remove",
        "removed": "removed     ",
        "skipped": "SKIPPED     ",
        "failed": "FAILED      ",
        "excluded": "excluded    ",
    }
    for step in result.steps:
        lines.append(f"  {mark.get(step.action, step.action)} {_label(step.ticket)} {step.path}")
        for reason in step.reasons:
            # A gate blocker is multi-line by construction (its conflict
            # list and its remedy), and the CLI's own indentation inside
            # it is preserved rather than re-flowed.
            lines.extend(f"      {part}" for part in reason.splitlines())
        if step.fix:
            lines.append(f"      fix: {step.fix}")
        for note in step.notes:
            lines.append(f"      note: {note}")
        cost = step.home_cost
        if step.action == "removed" and cost and cost["measured"]:
            lines.append(
                f"      home: held {human_bytes(cost['private_bytes'])} of its own "
                "(skill-manager cache report)"
            )
    lines.append("")
    if result.dry_run:
        planned = result.count("planned")
        lines.append(
            f"{planned} would be removed, {result.count('skipped')} skipped for safety, "
            f"{result.count('excluded')} excluded"
        )
        lines.append(
            "dry run — NOTHING was removed. Re-run with --yes to retire the "
            f"{planned} worktree(s) marked `would remove`; every check above is re-run "
            "immediately before each removal."
        )
        # Said out loud, because `would remove` otherwise reads as a
        # promise the dry run has not actually established. The gate is
        # the slow half (a full compare of two homes, per worktree) and a
        # dry run that paid for it would not be one people ran.
        lines.append(
            "The `skill-manager home close-out` gate is NOT run by a dry run, so a "
            "`would remove` row can still be skipped for unpublished skill work in its home."
        )
        return "\n".join(lines)
    lines.append(
        f"{result.count('removed')} removed, {result.count('skipped')} skipped for safety, "
        f"{result.count('failed')} failed, {result.count('excluded')} excluded"
    )
    if result.prior_missing:
        lines.append(
            f"{len(result.prior_missing)} worktree(s) were ALREADY missing data before this "
            "pass reached them (integrity findings above) — that is not something this "
            "sweep removed"
        )
    if not result.pruned:
        lines.append(f"git worktree prune did not run cleanly: {result.prune_error}")
    lines.append(
        f"free space {human_bytes(result.free_delta)} "
        f"({human_bytes(result.free_before)} -> {human_bytes(result.free_after)} on {plan.root})"
    )
    if result.homes_private_bytes is not None:
        lines.append(
            f"the removed homes held {human_bytes(result.homes_private_bytes)} of their own, "
            "measured per home by `skill-manager cache report` before its removal"
        )
    lines.append(
        "No size here comes from `du`, deliberately: these homes are cloned "
        "copy-on-write, so `du` bills every shared block to every copy and over-reports "
        "by ~30x (a home `du` called 1.1 GB cost 33.7 MB of real space)."
    )
    if result.abandoned:
        lines.append(
            f"pass ABANDONED: {result.abandoned}"
            + (f" — {result.not_reached} further worktree(s) were never assessed"
               if result.not_reached else "")
        )
    if result.count("skipped"):
        lines.append(
            "Skipped is a normal outcome, not an error: clear each blocker above and "
            "re-run. `--force` is never passed here and is not the remedy."
        )
    return "\n".join(lines)


def _status_json(status: Status) -> dict:
    return {
        "clean": status.clean,
        "dirty": list(status.dirty),
        "stashes": list(status.stashes),
        "upstream": status.upstream,
        "unpushed": status.unpushed,
        "target": status.target,
        "not_in_target": status.not_in_target,
        "landed_by": status.landed_by,
        "missing": status.missing,
        "locked": status.locked,
        "prunable": status.prunable,
        "unmeasured": list(status.unmeasured),
        "remotes": status.remotes,
        "blockers": list(status.blockers),
        "warnings": list(status.warnings),
        "integrity": status.integrity.to_json() if status.integrity is not None else None,
        "integrity_forced": status.integrity_forced,
    }


def list_json(plan: Plan) -> dict:
    return {
        "schema": 1,
        "root": str(plan.root),
        "destination_home": str(plan.destination) if plan.destination else None,
        "epic": plan.epic,
        "epic_scoped": plan.scoped,
        "target": plan.target,
        "current": str(plan.current) if plan.current else None,
        "error": plan.error,
        "fix": plan.fix or None,
        "worktrees": [
            {
                "path": str(c.worktree.path),
                "ticket": c.worktree.ticket,
                "branch": c.worktree.branch,
                "head": c.worktree.head,
                "primary": c.worktree.primary,
                "excluded": c.excluded,
                "status": _status_json(c.status),
            }
            for c in plan.candidates
        ],
    }


def sweep_json(result: SweepResult) -> dict:
    return {
        "schema": 1,
        "root": str(result.plan.root),
        "destination_home": (
            str(result.plan.destination) if result.plan.destination else None
        ),
        "epic": result.plan.epic,
        "epic_scoped": result.plan.scoped,
        "target": result.plan.target,
        "dry_run": result.dry_run,
        "error": result.plan.error,
        "fix": result.plan.fix or None,
        "abandoned": result.abandoned or None,
        "not_reached": result.not_reached,
        "exit_code": result.exit_code,
        "summary": {
            "planned": result.count("planned"),
            "removed": result.count("removed"),
            "skipped": result.count("skipped"),
            "failed": result.count("failed"),
            "excluded": result.count("excluded"),
        },
        "missing_before_sweep": len(result.prior_missing),
        "pruned": result.pruned,
        "free_bytes_before": result.free_before,
        "free_bytes_after": result.free_after,
        "free_bytes_delta": result.free_delta,
        "homes_private_bytes": result.homes_private_bytes,
        "size_note": (
            "no size comes from `du`: the homes are cloned copy-on-write, so `du` "
            "over-reports by ~30x. free_bytes_delta is real space over the whole pass; "
            "steps[].home is what `skill-manager cache report --json` measured that home "
            "to hold of its own before it was removed, or null where it was not measured."
        ),
        "steps": [
            {
                "ticket": s.ticket,
                "path": str(s.path),
                "branch": s.branch,
                "action": s.action,
                "reasons": list(s.reasons),
                "notes": list(s.notes),
                "fix": s.fix or None,
                "missing_before_sweep": list(s.integrity_kinds),
                "home": s.home_cost,
                "mono_repos": list(s.mono_repos),
                "release": (
                    {"command": s.release, "exit_code": s.release_exit} if s.release else None
                ),
            }
            for s in result.steps
        ],
    }


# ------------------------------------------------------------------ the verbs


def run_list(
    *,
    start: str | Path = ".",
    epic: str | None = None,
    target: str | None = None,
    into: str | Path | None = None,
    as_json: bool = False,
) -> int:
    plan = build_plan(start=start, epic=epic, target=target, into=into)
    print(json.dumps(list_json(plan), indent=2) if as_json else render_list(plan))
    return EXIT_FAILED if plan.error else EXIT_OK


def run_sweep(
    *,
    start: str | Path = ".",
    epic: str | None = None,
    target: str | None = None,
    into: str | Path | None = None,
    yes: bool = False,
    as_json: bool = False,
) -> int:
    result = sweep(start=start, epic=epic, target=target, into=into, yes=yes)
    print(json.dumps(sweep_json(result), indent=2) if as_json else render_sweep(result))
    return result.exit_code
