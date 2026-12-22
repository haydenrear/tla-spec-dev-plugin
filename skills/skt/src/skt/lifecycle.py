"""A project plugin's ``lifecycle/worktree-pre-remove``: found here, run around a removal.

A plugin may own state whose lifetime is a worktree's (a daemon, a server-side
binding). Neither the home gate nor wta can see it, so the plugin ships one
executable and every path that removes a worktree calls it:

* ``check`` (read only) before anything is announced or deleted;
* ``release`` immediately before the worktree is removed, once the deletion set
  is known to be the reviewed one.

A callback that fails or times out refuses the removal, always. ``release`` must
be repeatable: a removal refused after it runs it again on the next attempt.

The project home is the authority. It holds a plugin in one of two places:

    <home>/plugins/<plugin>/                a plugin installed on its own
    <checkout>/<subpath>/                   a member of an installed mono-repo

where a mono-repo's checkout is ``<home>/repos/<repo>``, or the project itself
when its record says ``"checkout": "project"``. The member records under
``<home>/installed/<repo>/`` name the members. A record that cannot be read, or
names a plugin that is not there, is a problem and not an empty answer: it may
be the plugin that holds the state.

Stdlib only and runnable as a file: git-issue-workflow's ``close-change.sh``
asks ``lifecycle.py list --project-home <home>`` for the same answer.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import signal
import subprocess
import sys
from pathlib import Path

RELATIVE = Path("lifecycle") / "worktree-pre-remove"
TIMEOUT_SECONDS = 30
OUTPUT_LIMIT = 16 * 1024
#: close-change.sh's REFUSED exit, and ``skt ticket close``'s.
REFUSED_EXIT = 4


class Unreadable(Exception):
    """Which callbacks the project home holds cannot be established."""


def _record(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Unreadable(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise Unreadable(f"{path} is not a JSON object")
    return data


def _member_plugins(home: Path) -> list[tuple[str, Path]]:
    """``(qualified name, directory)`` of every plugin that is a mono-repo member."""
    installed = home / "installed"
    if not installed.is_dir():
        return []
    out = []
    for members in sorted(p for p in installed.iterdir() if p.is_dir()):
        record = installed / f"{members.name}.json"
        if not record.exists():
            continue  # leftovers of an uninstalled repository
        repo = _record(record)
        if repo.get("unitKind") != "REPO":
            continue
        checkout = home.parent if repo.get("checkout") == "project" else home / "repos" / members.name
        for path in sorted(members.glob("*.json")):
            if path.name.endswith(".projections.json"):
                continue
            member = _record(path)
            if member.get("unitKind") != "PLUGIN":
                continue
            name = f"{members.name}/{path.stem}"
            subpath = member.get("subpath")
            if not isinstance(subpath, str) or not subpath:
                raise Unreadable(f"{path} names no subpath for the plugin {name}")
            plugin = checkout / subpath
            if not plugin.resolve().is_relative_to(checkout.resolve()):
                raise Unreadable(f"{path} places the plugin {name} outside its checkout")
            if not plugin.is_dir():
                raise Unreadable(f"{path} records the plugin {name} at {plugin}, which does not exist")
            out.append((name, plugin))
    return out


def callbacks(home: Path) -> list[tuple[str, Path]]:
    """``(plugin, executable)`` in bytewise name order; :class:`Unreadable` when unknown."""
    try:
        plugins = home / "plugins"
        found = [(p.name, p) for p in plugins.iterdir()] if plugins.is_dir() else []
        found += _member_plugins(home)
    except OSError as exc:
        raise Unreadable(f"cannot read {home}: {exc}") from exc
    out = [(name, root / RELATIVE) for name, root in found]
    return sorted(((n, c) for n, c in out if c.is_file() and os.access(c, os.X_OK)),
                  key=lambda item: os.fsencode(item[0]))


def _invoke(argv: list[str]) -> tuple[int, str]:
    """The callback's exit code and its bounded diagnostics, inside one deadline."""
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as exc:
        return 126, str(exc)
    code = None
    try:
        output, _ = proc.communicate(timeout=TIMEOUT_SECONDS)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        output, _ = proc.communicate()
    text = output[:OUTPUT_LIMIT].decode("utf-8", "replace").strip()
    if len(output) > OUTPUT_LIMIT:
        text += "\n[callback output truncated]"
    if code is None:
        return 124, f"{text}\nlifecycle callback exceeded {TIMEOUT_SECONDS} seconds and was terminated".strip()
    return code, text


class Gate:
    """The callbacks that bracket the removal of one worktree."""

    def __init__(self, worktree: str | Path):
        self.worktree = Path(worktree).resolve()
        self.root = _main_checkout(self.worktree)
        self.found: list[tuple[str, Path]] = []
        self.problem = ""
        if self.root is None or self.root == self.worktree:
            return  # not a linked worktree: wta judges the request
        try:
            self.found = callbacks(self.root / ".skill-manager")
        except Unreadable as exc:
            self.problem = str(exc)

    def __bool__(self) -> bool:
        return bool(self.found or self.problem)

    def run(self, operation: str) -> list[str]:
        """Run ``operation`` in every callback: [] when all accept, else why it is refused."""
        if self.problem:
            return [f"refusing to remove {self.worktree}: cannot establish which plugins hold state for it",
                    f"  {self.problem}",
                    f"fix: skill-manager project resolve   # in {self.root}, to restate its records"]
        home = self.root / ".skill-manager"
        for name, callback in self.found:
            argv = [str(callback), operation, "--worktree", str(self.worktree), "--project-root", str(self.root),
                    "--project-home", str(home), "--worktree-home", str(self.worktree / ".skill-manager")]
            code, output = _invoke(argv)
            if code:
                return [f"refusing to remove {self.worktree}: plugin {name} refused lifecycle {operation} (exit {code})",
                        *(f"  {line}" for line in output.splitlines()),
                        f"fix: {shlex.join(argv)}   # then close again"]
        return []


def _main_checkout(worktree: Path) -> Path | None:
    """The main working tree of ``worktree``'s repository, or None when git names none."""
    try:
        done = subprocess.run(["git", "-C", str(worktree), "worktree", "list", "--porcelain", "-z"],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    first = done.stdout.split("\0", 1)[0]
    if done.returncode or not first.startswith("worktree "):
        return None
    return Path(first[len("worktree "):]).resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lifecycle.py")
    parser.add_argument("verb", choices=("list",))
    parser.add_argument("--project-home", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        found = callbacks(args.project_home)
    except Unreadable as exc:
        print(exc, file=sys.stderr)
        return REFUSED_EXIT
    for name, callback in found:
        print(f"{name}\t{callback}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
