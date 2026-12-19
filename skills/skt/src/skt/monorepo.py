"""Mono-repos, as `skt status` and `skt repo` show them.

A mono-repo is one git repository holding built source and several units,
installed as ONE checkout. skill-manager writes one derived file per mono-repo
per home whenever it moves that checkout:

    <home>/cache/mono-repos/<repo>.json

It is the `skill-manager repo show <repo> --json` document as of that move,
plus a `derived` header naming the commit and manifest it describes. This
module reads those files and nothing else: no subprocess, so it is cheap
enough for the report every session starts with.

    skt status          a `mono-repos` section, a few lines per repository
    skt repo            the repositories this home holds
    skt repo <name>     one in full: checkout, sources, members, targets, cache
    skt repo <name> --json

Whether a file still describes its checkout is decided here without git: the
checkout's HEAD is read from its `.git`, and the manifest is hashed. A file
that is stale or missing is reported with the command that rewrites it
(`skill-manager repo derive <name>`), and `skt repo` then asks skill-manager
directly.

The how-to (what a mono-repo is, qualified names, `skt moon`, the cache
questions) is the `mono-repo` skill beside this one. Nothing here is advice.

Stdlib-only, like the rest of skt.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

#: `<home>/cache/<DERIVED_DIR>/<repo>.json`.
DERIVED_DIR = "mono-repos"

#: The `derived.schema` this reads.
DERIVED_SCHEMA = 1

#: The skill that holds the how-to.
SKILL = "mono-repo"

#: Bounds on the status section: it is injected into every session.
MAX_STATUS_REPOS = 6
MAX_STATUS_LINES = 5
MAX_LINE_LENGTH = 160
MAX_PROBLEMS = 4

#: The runner project whose targets are workflows, by convention.
WORKFLOWS_PROJECT = "workflows"


def derived_file(home: Path, repo: str) -> Path:
    return home / "cache" / DERIVED_DIR / f"{repo}.json"


def derive_command(home: Path, repo: str) -> str:
    return f"skill-manager repo derive {repo} --home {home}"


def names(home: Path) -> list[str]:
    """The mono-repos a home has installed, from its records.

    A mono-repo is `installed/<name>.json` with `unitKind: REPO` beside a
    directory `installed/<name>/` holding its member records. Only names
    that have that directory are opened, so a home with no mono-repo costs
    one directory listing.
    """
    installed = home / "installed"
    out: list[str] = []
    try:
        children = sorted(installed.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return out
    for child in children:
        if not child.is_dir() or child.is_symlink():
            continue
        try:
            record = json.loads((installed / f"{child.name}.json").read_text())
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("unitKind") == "REPO":
            out.append(child.name)
    return out


def head_commit(checkout: Path) -> str | None:
    """The commit a checkout is at, read from its git directory. No subprocess.

    Handles a clone (`.git` is a directory), a git worktree (`.git` is a
    file naming the worktree's own git directory, whose `commondir` names
    the clone's), a detached HEAD, a loose ref and a packed ref. None when
    it cannot be read; the caller then does not claim the file is stale.
    """
    try:
        dot_git = checkout / ".git"
        if dot_git.is_file():
            text = dot_git.read_text().strip()
            if not text.startswith("gitdir:"):
                return None
            git_dir = Path(text[len("gitdir:"):].strip())
            if not git_dir.is_absolute():
                git_dir = (checkout / git_dir).resolve()
        elif dot_git.is_dir():
            git_dir = dot_git
        else:
            return None
        head = (git_dir / "HEAD").read_text().strip()
        if not head.startswith("ref:"):
            return head or None
        ref = head[len("ref:"):].strip()
        common = git_dir
        common_file = git_dir / "commondir"
        if common_file.is_file():
            named = Path(common_file.read_text().strip())
            common = named if named.is_absolute() else (git_dir / named).resolve()
        for base in (git_dir, common):
            loose = base / ref
            if loose.is_file():
                return loose.read_text().strip() or None
        packed = common / "packed-refs"
        if packed.is_file():
            for line in packed.read_text().splitlines():
                if line.endswith(" " + ref) and not line.startswith(("#", "^")):
                    return line.split(" ", 1)[0]
    except OSError:
        return None
    return None


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def freshness(home: Path, repo: str, doc: dict | None) -> dict:
    """`{path, exists, current, commit, reason, fix}` for one derived file."""
    path = derived_file(home, repo)
    fix = derive_command(home, repo)
    if doc is None:
        return {"path": str(path), "exists": False, "current": False, "commit": None,
                "reason": "it cannot be read" if path.exists() else "it was never written",
                "fix": fix}
    header = doc.get("derived") if isinstance(doc.get("derived"), dict) else {}
    commit = header.get("commit")
    reason = None
    checkout = (doc.get("checkout") or {}).get("path") if isinstance(doc.get("checkout"), dict) else None
    if header.get("schema") != DERIVED_SCHEMA:
        reason = f"it is derived schema {header.get('schema')!r}; this skt reads {DERIVED_SCHEMA}"
    elif doc.get("home") and Path(doc["home"]) != home and Path(doc["home"]).resolve() != home.resolve():
        reason = f"it describes another home, {doc.get('home')}"
    elif checkout:
        now = head_commit(Path(checkout))
        if now is not None and commit is not None and now != commit:
            reason = f"generated at {commit[:7]}, the checkout is at {now[:7]}"
        elif doc.get("manifest") and header.get("manifest_sha256"):
            digest = _sha256(Path(doc["manifest"]))
            if digest is not None and digest != header["manifest_sha256"]:
                reason = "the manifest was edited since it was generated"
    build = doc.get("build") if isinstance(doc.get("build"), dict) else {}
    if reason is None and build.get("declared") and build.get("runner"):
        # `build --stale` and `cache apply` install or detach the runner without
        # moving the checkout, so they do not rewrite this file (MAN2-16). Read
        # what the home holds, as skill-manager's own staleness check does.
        if (runner_installed_version(home, repo) is not None) != bool(build.get("provisioned")):
            reason = "the build runner was provisioned or removed since it was generated"
    return {"path": str(path), "exists": True, "current": reason is None, "commit": commit,
            "reason": reason, "fix": None if reason is None else fix}


def runner_installed_version(home: Path, repo: str) -> str | None:
    """The version of the runner this home holds for `repo`, or None.

    skill-manager installs a mono-repo's pinned runner as an npm package under
    `<home>/npm/<repo>` (BuildRunner.prefix); its package.json is what
    `repo show` reads as `installed_version`. File only, no subprocess.
    """
    manifest = home / "npm" / repo / "lib" / "node_modules" / "@moonrepo" / "cli" / "package.json"
    try:
        version = json.loads(manifest.read_text()).get("version")
    except (OSError, ValueError, AttributeError):
        return None
    return version if isinstance(version, str) and version else None


def load(home: Path, repo: str) -> dict | None:
    """One derived file's document, or None when it is missing or unreadable."""
    try:
        doc = json.loads(derived_file(home, repo).read_text())
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _line(value: object) -> str | None:
    """One printable line within the cap, or None. The file is data; this is the last check."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return None
    return text if len(text) <= MAX_LINE_LENGTH else text[: MAX_LINE_LENGTH - 1] + "…"


def summarize(home: Path, repo: str, doc: dict | None) -> dict:
    """The row `skt status` reports for one mono-repo."""
    fresh = freshness(home, repo, doc)
    row: dict = {"name": repo, "derived": fresh}
    if doc is None:
        row["problems"] = [f"no derived data: run `{fresh['fix']}`"]
        return row
    checkout = doc.get("checkout") if isinstance(doc.get("checkout"), dict) else {}
    members = [m for m in doc.get("members") or [] if isinstance(m, dict)]
    build = doc.get("build") if isinstance(doc.get("build"), dict) else {}
    cache = doc.get("cache") if isinstance(doc.get("cache"), dict) else {}
    agent = doc.get("agent") if isinstance(doc.get("agent"), dict) else {}
    targets = [t for t in build.get("targets") or [] if isinstance(t, dict)]
    workflows = build.get("workflows")
    if not isinstance(workflows, list):
        workflows = [t.get("target") for t in targets if t.get("project") == WORKFLOWS_PROJECT]
    repos_mode = next(
        (c.get("mode") for c in cache.get("classes") or []
         if isinstance(c, dict) and c.get("class") == "repos"), None)
    runner = None
    if build.get("declared") and build.get("runner"):
        runner = {
            "runner": build.get("runner"),
            "version": build.get("version"),
            "provisioned": bool(build.get("provisioned")),
            "installed_version": build.get("installed_version"),
            "pin_matches": bool(build.get("pin_matches")),
            "targets": len(targets) if not build.get("targets_error") else None,
            "workflows": len(workflows) if not build.get("targets_error") else None,
            "store_mode": (build.get("cache") or {}).get("mode"),
            "run_log": build.get("run_log"),
        }
        live = runner_installed_version(home, repo)
        if (live is not None) != runner["provisioned"]:
            # The file is stale on exactly this point: say what the home holds.
            # Targets were read (or not) by the runner state the file describes.
            runner.update({
                "provisioned": live is not None,
                "installed_version": live,
                "pin_matches": live is not None and live == build.get("version"),
                "targets": None,
                "workflows": None,
                "read_from": "home",
            })
    elif build.get("declared"):
        runner = {"error": build.get("error")}
    lines = [kept for kept in (_line(v) for v in (agent.get("status_lines") or [])) if kept]
    notes = agent.get("notes") if isinstance(agent.get("notes"), dict) else None
    problems = [p for p in doc.get("problems") or [] if isinstance(p, str)]
    if not fresh["current"]:
        problems.append(f"derived data is stale ({fresh['reason']}): run `{fresh['fix']}`")
    row.update({
        "version": doc.get("version"),
        "commit": checkout.get("commit"),
        "branch": checkout.get("branch"),
        "holding": doc.get("holding"),
        "writable": bool(checkout.get("writable")),
        "checkout": checkout.get("path"),
        "members": len(members),
        "members_without_flat_name": [
            m.get("name") for m in members if m.get("holds_flat_name") is False],
        "runner": runner,
        "cache": {"repos": repos_mode,
                  "runner_store": runner.get("store_mode") if runner else None},
        "summary": _line(agent.get("summary")),
        "status_lines": lines[:MAX_STATUS_LINES],
        "notes": notes.get("absolute_path") if notes and notes.get("present") else None,
        "problems": problems,
    })
    return row


def read_all(home: Path) -> list[dict]:
    """One row per mono-repo this home holds. Files only; never raises."""
    rows = []
    for repo in names(home):
        try:
            rows.append(summarize(home, repo, load(home, repo)))
        except Exception as exc:  # a status line must never be the thing that fails
            rows.append({"name": repo, "derived": {"current": False},
                         "problems": [f"its derived data could not be summarized ({exc})"]})
    return rows


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def _runner_text(name: str, runner: dict | None) -> str:
    if runner is None:
        return "no build runner"
    if runner.get("error"):
        return "[build] unreadable"
    label = f"{runner['runner']} {runner['version']}"
    if not runner["provisioned"]:
        return f"{label} NOT provisioned (skill-manager repo provision {name})"
    if not runner["pin_matches"]:
        return (f"{label} PIN MISMATCH, this home holds {runner.get('installed_version')} "
                f"(skill-manager repo provision {name})")
    if runner.get("targets") is None:
        return f"{label} provisioned, targets not read"
    text = f"{label} provisioned, {_plural(runner['targets'], 'target')}"
    if runner.get("workflows"):
        text += f" ({_plural(runner['workflows'], 'workflow')})"
    return text


def status_lines(rows: list[dict] | None) -> list[str]:
    """The `mono-repos` section of `skt status`. Nothing for a home that holds none."""
    if not rows:
        return []
    lines = [
        f"mono-repos {len(rows)} — how-to: the `{SKILL}` skill; one in full: skt repo <name>; "
        "build: skt moon run <project>:<task>"
    ]
    for row in rows[:MAX_STATUS_REPOS]:
        name = row["name"]
        if "holding" not in row:
            lines.append(f"  {name} — {row['problems'][0]}")
            continue
        commit = (row.get("commit") or "")[:7] or "no-commit"
        access = "writable" if row.get("writable") else "read-only (a link to the parent's checkout)"
        cache = row.get("cache") or {}
        cache_bits = [f"repos={cache.get('repos')}"] if cache.get("repos") else []
        if cache.get("runner_store"):
            cache_bits.append(f"moon-store={cache['runner_store']}")
        head = (
            f"  {name}@{commit} {row.get('holding')}, {access} — "
            f"{_plural(row.get('members') or 0, 'member')}; {_runner_text(name, row.get('runner'))}"
        )
        if cache_bits:
            head += f"; cache {', '.join(cache_bits)}"
        lines.append(head)
        without = row.get("members_without_flat_name") or []
        if without:
            lines.append(
                f"    no flat name (another unit holds it; address by qualified name): {', '.join(without)}"
            )
        for text in row.get("status_lines") or []:
            lines.append(f"    | {text}")
        problems = row.get("problems") or []
        for problem in problems[:MAX_PROBLEMS]:
            lines.append(f"    ! {problem}")
        if len(problems) > MAX_PROBLEMS:
            lines.append(f"    ! … +{len(problems) - MAX_PROBLEMS} more (skt repo {name})")
    if len(rows) > MAX_STATUS_REPOS:
        lines.append(f"  … +{len(rows) - MAX_STATUS_REPOS} more (skt repo)")
    return lines


# ------------------------------------------------------------------ skt repo


def _last_runs(run_log: str | None) -> dict[str, dict]:
    """The newest run-log entry per target. The log is appended; later lines win."""
    out: dict[str, dict] = {}
    if not run_log:
        return out
    try:
        text = Path(run_log).read_text()
    except OSError:
        return out
    for raw in text.splitlines():
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(line, dict):
            continue
        for target in line.get("targets") or []:
            if isinstance(target, dict) and target.get("target"):
                out[target["target"]] = {
                    "at": line.get("at"),
                    "commit": line.get("commit"),
                    "hash": target.get("hash"),
                    "cache": target.get("cache"),
                    "status": target.get("status"),
                    "exit_code": target.get("exit_code"),
                    "source": "run-log",
                }
    return out


def overlay_runs(doc: dict) -> dict:
    """Lay the run log over the file's targets.

    A run does not move the checkout, so it does not rewrite the derived
    file: a target's `state` there is as of `derived.generated_at`. The run
    log is appended by every run, so a newer entry in it wins.
    """
    build = doc.get("build") if isinstance(doc.get("build"), dict) else None
    if not build:
        return doc
    runs = _last_runs(build.get("run_log"))
    for target in build.get("targets") or []:
        if not isinstance(target, dict):
            continue
        newer = runs.get(target.get("target"))
        older = target.get("last_run") if isinstance(target.get("last_run"), dict) else None
        if newer is None or (older and str(older.get("at") or "") >= str(newer.get("at") or "")):
            continue
        failed = newer.get("status") == "failed" or newer.get("exit_code") not in (None, 0)
        target["state"] = "failed" if failed else "passed"
        target["last_run"] = newer
    return doc


def _ask_cli(home: Path, repo: str) -> tuple[dict | None, str]:
    """`skill-manager repo show <repo> --json`, for a file that is not there."""
    from . import artifacts as artifacts_mod
    from . import moon as moon_mod

    try:
        proc = artifacts_mod._run(home, ["repo", "show", repo, "--home", str(home), "--json"],
                                  moon_mod.ENV_TIMEOUT_SECONDS)
    except artifacts_mod.ArtifactError as err:
        return None, err.reason
    for start in moon_mod._object_starts(proc.stdout):
        try:
            doc = json.loads(proc.stdout[start:])
        except ValueError:
            continue
        if isinstance(doc, dict) and not doc.get("error"):
            return doc, ""
        if isinstance(doc, dict):
            return None, str(doc.get("message") or doc.get("error"))
    return None, f"skill-manager repo show {repo} --json gave no document (exit {proc.returncode})"


def render_repo(doc: dict, fresh: dict, source: str) -> str:
    checkout = doc.get("checkout") or {}
    lines = [f"mono-repo {doc.get('name')}@{doc.get('version')}"]
    agent = doc.get("agent") if isinstance(doc.get("agent"), dict) else {}
    summary = _line(agent.get("summary")) or _line(doc.get("description"))
    if summary:
        lines.append(f"  {summary}")
    commit = (checkout.get("commit") or "")[:12] or "-"
    where = f"branch {checkout.get('branch')}" if checkout.get("branch") else "detached"
    lines += [
        f"  home      {doc.get('home')}",
        f"  holds     {doc.get('holding')}"
        + ("" if checkout.get("writable") else " (read-only: the parent's checkout)"),
        f"  checkout  {checkout.get('path')}",
        f"  commit    {commit} ({where})",
        "source roots:",
    ]
    roots = doc.get("source_roots") or []
    for root in roots:
        lang = f"[{root.get('language')}] " if root.get("language") else ""
        lines.append(f"  {root.get('path'):<20} {lang}{root.get('absolute_path')}")
    if not roots:
        lines.append("  (none declared)")
    lines.append("members:")
    for member in doc.get("members") or []:
        flat = "" if member.get("holds_flat_name", True) else "  [no flat name: use the qualified name]"
        lines.append(f"  {member.get('name'):<36} {member.get('kind'):<8} {member.get('path')}{flat}")
        for skill in member.get("skills") or []:
            lines.append(f"    {skill.get('name'):<34} skill    {skill.get('path')}")
    entries = [e for e in agent.get("entry_points") or [] if isinstance(e, dict)]
    if entries:
        lines.append("read first:")
    for entry in entries:
        missing = "" if entry.get("present") else "  (not in the checkout)"
        lines.append(f"  {entry.get('name'):<20} {entry.get('absolute_path')}{missing}")
    notes = agent.get("notes") if isinstance(agent.get("notes"), dict) else None
    if notes:
        lines.append(f"  notes                {notes.get('absolute_path')}")
    for text in agent.get("status_lines") or []:
        kept = _line(text)
        if kept:
            lines.append(f"  | {kept}")
    build = doc.get("build") if isinstance(doc.get("build"), dict) else {}
    if build.get("declared") and build.get("runner"):
        store = build.get("cache") or {}
        lines.append("build:")
        lines.append(f"  runner    {_runner_text(str(doc.get('name')), summarize_runner(build))}")
        lines.append(f"  store     {store.get('mode')}  {store.get('store') or '-'}")
        lines.append(f"  run with  skt moon run <project>:<task>   (log: {build.get('run_log')})")
        if build.get("targets_error"):
            lines.append(f"  targets   {build['targets_error']}")
        for target in build.get("targets") or []:
            last = target.get("last_run") or {}
            kind = "workflow" if target.get("project") == WORKFLOWS_PROJECT else "target"
            tail = f"{last.get('at') or ''} {('cache ' + last['cache']) if last.get('cache') else ''}".strip()
            lines.append(f"  {target.get('target'):<28} {kind:<9} {target.get('state'):<10} {tail}".rstrip())
    elif build.get("declared"):
        lines.append(f"build:     unreadable: {build.get('error')}")
    cache = doc.get("cache") if isinstance(doc.get("cache"), dict) else {}
    if cache.get("classes") or cache.get("dirs"):
        lines.append("cache:")
        for cls in cache.get("classes") or []:
            lines.append(f"  {cls.get('class'):<13} {cls.get('mode'):<8} (decided by {cls.get('layer')})")
        for entry in cache.get("dirs") or []:
            lines.append(f"  dir {entry.get('name'):<9} {entry.get('mode'):<8} {entry.get('absolute_path')}")
    problems = [p for p in doc.get("problems") or [] if isinstance(p, str)]
    if source == "derived" and not fresh.get("current"):
        problems.append(f"derived data is stale ({fresh.get('reason')}): run `{fresh.get('fix')}`")
    if problems:
        lines.append("problems:")
        lines += [f"  {p}" for p in problems]
    lines.append(
        f"from      {fresh.get('path') if source == 'derived' else 'skill-manager repo show --json'}"
        f" — how-to: the `{SKILL}` skill"
    )
    return "\n".join(lines)


def summarize_runner(build: dict) -> dict:
    targets = [t for t in build.get("targets") or [] if isinstance(t, dict)]
    workflows = build.get("workflows")
    if not isinstance(workflows, list):
        workflows = [t for t in targets if t.get("project") == WORKFLOWS_PROJECT]
    unread = bool(build.get("targets_error"))
    return {
        "runner": build.get("runner"),
        "version": build.get("version"),
        "provisioned": bool(build.get("provisioned")),
        "installed_version": build.get("installed_version"),
        "pin_matches": bool(build.get("pin_matches")),
        "targets": None if unread else len(targets),
        "workflows": None if unread else len(workflows),
    }


def run(name: str | None, as_json: bool = False, start: str | Path = ".") -> int:
    """`skt repo [<name>] [--json]`."""
    from . import homes

    home = homes.find_home(start)
    if home is None:
        print("error: no skill-manager home found", file=sys.stderr)
        return 1
    held = names(home)
    if name is None:
        rows = read_all(home)
        if as_json:
            print(json.dumps({"schema": 1, "home": str(home), "repos": rows}, indent=2))
            return 0
        if not rows:
            print(f"no mono-repo is installed in {home}\n"
                  "(a repository whose root holds skill-manager-repo.toml installs as one; "
                  f"the `{SKILL}` skill says when to make one)")
            return 0
        print("\n".join(status_lines(rows)))
        return 0
    if name not in held:
        known = f" (installed: {', '.join(held)})" if held else " (none is installed)"
        print(f"error: no mono-repo named {name!r} is installed in {home}{known}", file=sys.stderr)
        print("fix:   skt repo   # lists them", file=sys.stderr)
        return 2
    doc = load(home, name)
    fresh = freshness(home, name, doc)
    source = "derived"
    if doc is None:
        doc, why = _ask_cli(home, name)
        source = "cli"
        if doc is None:
            print(f"error: {name} has no derived data ({fresh['reason']}) and {why}", file=sys.stderr)
            print(f"fix:   {fresh['fix']}", file=sys.stderr)
            return 1
    else:
        doc = overlay_runs(doc)
    if as_json:
        print(json.dumps({"schema": 1, "source": source, "freshness": fresh, "repo": doc}, indent=2))
        return 0
    print(render_repo(doc, fresh, source))
    return 0
