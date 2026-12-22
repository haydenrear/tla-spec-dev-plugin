"""`skt moon` — run a mono-repo's build targets through its pinned moon.

A mono-repo's `skill-manager-repo.toml` names its build runner in a `[build]`
table and pins the version. skill-manager provisions that version into the
home and decides, from the cache description, where the runner's output store
is. This command is the door: everything after `skt moon` goes to that moon
unchanged, run inside the checkout that owns the working directory.

    skt moon run cli:build            # a target is moon's <project>:<task>
    skt moon run workflows:smoke      # a workflow is a target, by convention
    skt moon query tasks              # anything moon takes
    skt moon --repo hello-mono-repo run cli:build   # from outside the checkout

What it adds to a bare `moon`:

- **the pin.** The executable is the one skill-manager installed for this
  mono-repo in this home, never whichever `moon` is on `PATH`.
- **the store.** The environment skill-manager derived from the cache
  description is applied: whether this checkout shares one output store with
  every other checkout of the repository (so a target built elsewhere is
  restored here, not rebuilt), reads it without writing, keeps its own, or
  caches nothing; plus the variables each declared cache directory gives.
- **the wrap prefix.** `[build] wrap = "<command>"` runs every invocation
  under that command.
- **the run log.** One JSON line per run of targets is appended to the log
  `skill-manager repo show <repo> --json` names under `build.run_log`.

All of it comes from ONE call, `skill-manager repo env --json`. Nothing about
the layout of a home or a checkout is derived here.

Refusals are one `error:` line and, where there is one, a `fix:` line, exit 2:
outside any mono-repo's checkout, a mono-repo with no `[build]` table, a pin
that is not provisioned in this home, a home that only links its parent's
checkout. Otherwise the exit code is moon's.

Stdlib-only, like the rest of skt.
"""

from __future__ import annotations

import datetime
import json
import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path

from . import artifacts as artifacts_mod

#: Refused before moon ran.
REFUSED_EXIT = 2

#: Version of the run-log line. Bumped on a breaking change.
RUN_LOG_SCHEMA = 1

#: moon commands that run targets; only these append to the run log.
PIPELINE_COMMANDS = ("run", "exec", "check", "ci")

#: How long the one `repo env` call may take.
ENV_TIMEOUT_SECONDS = 60.0

USAGE = """\
usage: skt moon [--repo <name>] <moon arguments...>

Run the moon version a mono-repo pins, in the checkout that owns the working
directory, with the output-store settings skill-manager derived from the cache
description and the [build] wrap prefix applied. Everything after `moon` (and
an optional leading --repo) is passed to moon unchanged.

  --repo <name>   the mono-repo, when the working directory is not inside its
                  checkout; the run then happens at the checkout's root

examples:
  skt moon run cli:build          a target is <project>:<task>
  skt moon run workflows:smoke    a workflow is a target
  skt moon run ~:build            the task of the project you are standing in
  skt moon query tasks            the targets, as moon lists them
  skt moon run --help             moon's own help for `run`

skill-manager repo show <repo>    the targets, what moon last said about each,
                                  where the store is, and the run log's path
exit: 2 when refused before moon ran; otherwise moon's exit code.
"""


def _refuse(reason: str, fix: str = "") -> int:
    print(f"error: {reason}", file=sys.stderr)
    if fix:
        print(f"fix:   {fix}", file=sys.stderr)
    return REFUSED_EXIT


def split_args(argv: list[str]) -> tuple[str | None, list[str], bool]:
    """(repo, moon arguments, help asked of skt) from what follows `skt moon`.

    Only a LEADING `--repo` is skt's; anything later is moon's, so
    `skt moon run --help` reaches moon.
    """
    repo = None
    rest = list(argv)
    while rest:
        head = rest[0]
        if head == "--repo" and len(rest) >= 2:
            repo, rest = rest[1], rest[2:]
        elif head.startswith("--repo="):
            repo, rest = head.split("=", 1)[1], rest[1:]
        else:
            break
    asked_help = not rest or rest[0] in ("-h", "--help")
    return repo, rest, asked_help


def describe(home: Path, repo: str | None, cwd: Path) -> tuple[dict | None, str, str]:
    """The `repo env --json` document, or (None, reason, fix)."""
    argv = ["repo", "env"]
    if repo:
        argv.append(repo)
    argv += ["--dir", str(cwd), "--json"]
    try:
        proc = artifacts_mod._run(home, argv, ENV_TIMEOUT_SECONDS)
    except artifacts_mod.ArtifactError as err:
        return None, err.reason, err.fix
    doc = None
    for line_start in _object_starts(proc.stdout):
        try:
            doc = json.loads(proc.stdout[line_start:])
            break
        except ValueError:
            continue
    if isinstance(doc, dict) and doc.get("error"):
        code = doc["error"]
        fix = ""
        if code == "no_repo":
            fix = "cd into the mono-repo's checkout, or name it: skt moon --repo <name> ...   " \
                  "(skill-manager repo list shows what is installed)"
        elif code == "unknown_repo":
            fix = "skill-manager repo list"
        elif code == "no_build":
            fix = "add [build] runner = \"moon\" and version = \"<x.y.z>\" to skill-manager-repo.toml"
        return None, str(doc.get("message") or code), fix
    if proc.returncode != 0 or not isinstance(doc, dict):
        text = (proc.stderr or proc.stdout or "").strip()
        if "Unmatched argument" in text or "Unknown command" in text or "usage: skill-manager" in text.lower():
            return (None,
                    "this home's skill-manager has no `repo env`: it is older than mono-repo builds",
                    "skt sync skill-manager   # then re-run")
        return (None, f"skill-manager repo env failed (exit {proc.returncode})"
                + (f": {text.splitlines()[-1]}" if text else ""),
                f"run it yourself to see why: skill-manager {' '.join(argv)}")
    # A named build from the plugin source must not silently build an
    # inherited distribution of that same plugin. Stop at nested Git roots.
    if repo == "tla-spec-dev" and doc.get("checkout"):
        here = cwd.resolve()
        for root in (here, *here.parents):
            if root == Path(doc["checkout"]).resolve():
                break
            manifest = root / "skill-manager-repo.toml"
            if manifest.is_file() and (root / "engine/skill-manager/SkillManager.java").is_file():
                try:
                    name = tomllib.loads(manifest.read_text()).get("repo", {}).get("name")
                except (OSError, ValueError, AttributeError):
                    name = None
                if name == repo:
                    return (None, f"this home selects {doc['checkout']} instead of {root}",
                            "resolve the plugin in a fresh project home and check skill-manager repo env --json")
            if (root / ".git").exists():
                break
    return doc, "", ""


def _object_starts(text: str):
    """Offsets of each line that opens a JSON object: the document may follow log lines."""
    at = 0
    while at < len(text):
        if text.startswith("{", at):
            yield at
        nxt = text.find("\n", at)
        if nxt < 0:
            return
        at = nxt + 1


def is_pipeline(args: list[str]) -> bool:
    for arg in args:
        if arg.startswith("-"):
            continue
        return arg in PIPELINE_COMMANDS
    return False


def reported_targets(checkout: Path, started: float) -> list[dict]:
    """The targets of the run moon just reported, hash and cache hit or miss.

    Read from moon's own `.moon/cache/runReport.json`, and only when moon
    wrote it during this run: an older report describes another run.
    """
    report = checkout / ".moon" / "cache" / "runReport.json"
    try:
        if report.stat().st_mtime + 1.0 < started:
            return []
        doc = json.loads(report.read_text())
    except (OSError, ValueError):
        return []
    return parse_run_report(doc)


def parse_run_report(doc: dict) -> list[dict]:
    states = (doc.get("context") or {}).get("targetStates") or {}
    rows = []
    for action in doc.get("actions") or []:
        node = action.get("node") or {}
        if node.get("action") != "run-task":
            continue
        target = (node.get("params") or {}).get("target")
        if not target:
            continue
        status = action.get("status")
        digest = (states.get(target) or {}).get("hash")
        exit_code = None
        for op in action.get("operations") or []:
            meta = op.get("meta") or {}
            if digest is None and meta.get("type") == "hash-generation":
                digest = meta.get("hash")
            if meta.get("type") == "task-execution" and meta.get("exitCode") is not None:
                exit_code = meta.get("exitCode")
        if not status:
            cache = None
        elif status.startswith("cached"):
            cache = "hit"
        elif status in ("passed", "failed"):
            cache = "miss"
        else:
            cache = None
        duration = action.get("duration") or {}
        rows.append({
            "target": target,
            "hash": digest,
            "hash_origin": "runner" if digest else None,
            "cache": cache,
            "status": status,
            "exit_code": exit_code,
            "duration_ms": int(duration.get("secs", 0)) * 1000 + int(duration.get("nanos", 0)) // 1_000_000,
        })
    return rows


def _git(checkout: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(["git", "-C", str(checkout), *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout if proc.returncode == 0 else None


def log_line(doc: dict, args: list[str], exit_code: int, wall_ms: int, targets: list[dict]) -> dict:
    """One run as its log line. The same shape `skill-manager build` writes."""
    build = doc["build"]
    checkout = Path(doc["checkout"])
    head = _git(checkout, "rev-parse", "HEAD")
    status = _git(checkout, "status", "--porcelain")
    return {
        "schema": RUN_LOG_SCHEMA,
        "at": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        "door": "skt moon",
        "repo": doc["name"],
        "home": doc["home"],
        "checkout": str(checkout),
        "commit": head.strip() if head else None,
        "dirty": None if status is None else bool(status.strip()),
        "runner": build.get("runner"),
        "runner_version": build.get("installed_version"),
        "args": list(args),
        "wrap": list(build.get("wrap") or []),
        "cache_mode": (build.get("cache") or {}).get("mode"),
        "targets": targets,
        "exit_code": exit_code,
        "wall_ms": wall_ms,
    }


def append_log(path: Path, line: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, separators=(",", ":")) + "\n")


def run(argv: list[str], cwd: str | Path | None = None) -> int:
    repo, args, asked_help = split_args(argv)
    if asked_help:
        sys.stdout.write(USAGE)
        return 0
    here = Path(cwd if cwd is not None else os.getcwd()).resolve()
    try:
        home = artifacts_mod.resolve_home(here)
    except artifacts_mod.ArtifactError as err:
        return _refuse(err.reason, err.fix)
    doc, reason, fix = describe(home, repo, here)
    if doc is None:
        return _refuse(reason, fix)
    return _execute(doc, args, here)


def engine(argv: list[str]) -> int:
    """Resolve once through the bootstrap pin. Never run a stale or foreign JAR."""
    here = Path.cwd()
    try:
        home = artifacts_mod.resolve_home(here)
    except artifacts_mod.ArtifactError as err:
        return _refuse(err.reason, err.fix)
    doc, reason, fix = describe(home, "tla-spec-dev", here)
    if doc is None:
        return _refuse(reason, fix)
    checkout = Path(doc["checkout"]).resolve()
    root = checkout / "engine/skill-manager"
    jar = root / "dist/skill-manager.jar"
    if not (root / "SkillManager.java").is_file():
        return _refuse(f"this tla-spec-dev checkout has no embedded CLI at {root}")
    rc = _execute(doc, ["run", "engine-cli:build"], checkout, diagnostics=True)
    if rc:
        return rc
    if not jar.is_file() or not jar.resolve().is_relative_to(checkout):
        return _refuse(f"Moon did not materialize the CLI under {checkout}")
    env = dict(os.environ, SKILL_MANAGER_HOME=str(home), SKILL_MANAGER_INSTALL_DIR=str(root))
    try:
        return subprocess.run(["java", "--enable-native-access=ALL-UNNAMED", "-jar",
                               str(jar), *argv], env=env).returncode
    except OSError as err:
        return _refuse(f"could not start Java for {jar}: {err}", "install Java 21")


def _execute(doc: dict, args: list[str], here: Path, *, diagnostics: bool = False) -> int:
    build = doc.get("build") or {}
    if not build.get("runnable"):
        refusal = build.get("refusal") or "this home may not run the build runner"
        # skill-manager's refusal already ends with the command that fixes it.
        return _refuse(refusal)
    binary = build.get("binary")
    checkout = Path(doc["checkout"])
    if not binary or not Path(binary).is_file():
        return _refuse(
            f"the pinned {build.get('runner')}@{build.get('version')} is not at {binary}",
            f"skill-manager repo provision {doc['name']} --home {doc['home']}",
        )
    # Stay where the caller is when that is inside the checkout: moon's `~`
    # scope (`skt moon run ~:build`) is the project of the working directory.
    # A bare task name is not one: moon 2.6.8 refuses it without a default project.
    try:
        here.relative_to(checkout.resolve())
        run_in = here
    except ValueError:
        run_in = checkout
    env = dict(os.environ)
    env.update({k: str(v) for k, v in (build.get("env") or {}).items()})
    env.setdefault("MOON_TELEMETRY", "false")
    command = [*(build.get("wrap") or []), binary, *args]
    started = time.time()
    t0 = time.monotonic()
    try:
        proc = subprocess.run(command, cwd=str(run_in), env=env,
                              **({"stdout": sys.stderr} if diagnostics else {}))
    except OSError as err:
        return _refuse(f"could not start {command[0]}: {err}",
                       "check [build] wrap in skill-manager-repo.toml" if build.get("wrap") else "")
    wall_ms = int((time.monotonic() - t0) * 1000)
    if is_pipeline(args) and build.get("run_log"):
        targets = reported_targets(checkout, started)
        try:
            append_log(Path(build["run_log"]), log_line(doc, args, proc.returncode, wall_ms, targets))
        except OSError as err:
            print(f"skt moon: could not append to {build['run_log']}: {err}", file=sys.stderr)
    return proc.returncode
