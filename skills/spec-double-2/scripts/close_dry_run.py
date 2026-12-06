"""`close ticket --dry-run`: run the real close against a scratch copy.

A dry run is only worth trusting when it is the same code path as the real
command. The close writes in many places (the history entry, the desired carry,
the deferred-ledger marks, receipt amendments, staged TLC reports), and a
``dry_run`` flag threaded through each of them would drift from the real path
the first time someone added a write and forgot the flag. So this module does
not simulate the close. It runs it, unchanged, in a throwaway checkout of the
same commit with the same working-tree changes, and reports the exit code and
every file the close wrote there.

What the scratch copy holds:

- a ``git clone --shared`` of the repository at ``HEAD``: the history is there
  (the close looks seeds up with ``git log --all``) and the objects are borrowed,
  not copied;
- every tracked file that differs from ``HEAD`` and every untracked file git
  does not ignore, copied over it, and every tracked file deleted since ``HEAD``
  removed;
- the whole spec root, ignored files included (``specs/tickets``,
  ``specs/current`` and ``desired_program_model`` are untracked on main), copied
  with copy-on-write where the filesystem has it;
- each ``--result``, ``--tlc-report`` and ``--closure`` file the scratch copy
  does not already hold, at the same relative place.

What it does not hold, stated so a reader does not assume it: the index (a
seed staged but never committed is looked up from the index by the real close;
the scratch clone's index is ``HEAD``'s), and ignored files outside the spec
root other than the ones named above.

Exit status is the real close's, so ``--dry-run`` exits 0 exactly when the
close would succeed on this tree (Goal 1 of #301).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PATH_OPTIONS = ("--result", "--tlc-report", "--closure")
DROP_FLAGS = ("--dry-run",)
DROP_VALUED = ("--repo-root", "--dry-run-report")


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=check)


def _lines_z(output: bytes) -> list[str]:
    return [item for item in output.decode("utf-8", "surrogateescape").split("\0") if item]


def _copy_file(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)
    if source.is_symlink():
        os.symlink(os.readlink(source), target)
    else:
        shutil.copy2(source, target)


def _copy_tree(source: Path, target: Path) -> None:
    """Copy a directory, copy-on-write where the filesystem supports it."""
    target.parent.mkdir(parents=True, exist_ok=True)
    commands = (["cp", "-Rc", str(source), str(target)] if sys.platform == "darwin"
                else ["cp", "-a", "--reflink=auto", str(source), str(target)])
    try:
        if subprocess.run(commands, capture_output=True).returncode == 0:
            return
    except OSError:
        pass
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target, symlinks=True)


def _snapshot(root: Path) -> dict[str, tuple[int, int]]:
    state: dict[str, tuple[int, int]] = {}
    for directory, dirs, files in os.walk(root):
        if directory == str(root):
            dirs[:] = [d for d in dirs if d != ".git"]
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            path = Path(directory) / name
            try:
                info = path.lstat()
            except OSError:
                continue
            state[path.relative_to(root).as_posix()] = (info.st_size, info.st_mtime_ns)
    return state


def _same_bytes(left: Path, right: Path) -> bool:
    try:
        return left.read_bytes() == right.read_bytes()
    except OSError:
        return False


def _inside(path: Path, root: Path) -> Path | None:
    try:
        return path.resolve().relative_to(root)
    except ValueError:
        return None


def child_arguments(argv: list[str], cwd: Path, toplevel: Path, clone: Path, clone_cwd: Path) -> list[str]:
    """The same command line, without --dry-run, with its paths moved into the clone.

    A relative path option keeps its spelling: the child runs from the matching
    directory in the clone, and the file is copied there if the clone lacks it
    (a graph report under an ignored ``build/``, say). An absolute path inside
    the repository is rewritten to the clone; one outside it is left alone.
    """
    out: list[str] = []
    items = list(argv)
    index = 0
    while index < len(items):
        item = items[index]
        name, eq, inline = item.partition("=")
        if item in DROP_FLAGS:
            index += 1
            continue
        if name in DROP_VALUED:
            index += 1 if eq else 2
            continue
        if name in PATH_OPTIONS or name == "--spec-root":
            if eq:
                value = inline
            elif index + 1 < len(items):
                value = items[index + 1]
                index += 1
            else:
                out.append(item)
                index += 1
                continue
            out.extend([name, _move_path(value, cwd, toplevel, clone, clone_cwd, copy=name != "--spec-root")])
            index += 1
            continue
        out.append(item)
        index += 1
    return out


def _move_path(value: str, cwd: Path, toplevel: Path, clone: Path, clone_cwd: Path, *, copy: bool) -> str:
    path = Path(value)
    source = path if path.is_absolute() else cwd / path
    relative = _inside(source, toplevel)
    if relative is None:
        return value
    target = clone / relative
    if copy and source.exists() and not target.exists():
        _copy_tree(source, target) if source.is_dir() else _copy_file(source, target)
    if path.is_absolute():
        return str(target)
    return value if (clone_cwd / path).resolve() == target.resolve() else str(target)


def build_scratch(toplevel: Path, specs_dir: Path, scratch: Path) -> Path:
    clone = scratch / "tree"
    head = _git(toplevel, "rev-parse", "--verify", "-q", "HEAD", check=False)
    if head.returncode == 0:
        _git(scratch, "clone", "--quiet", "--shared", "--no-checkout", str(toplevel), str(clone))
        _git(clone, "-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach",
             head.stdout.decode().strip())
        changed = _lines_z(_git(toplevel, "diff", "--name-only", "-z", "--no-renames", "HEAD").stdout)
    else:   # an unborn branch: nothing to clone, every file is "changed"
        clone.mkdir()
        _git(clone, "init", "--quiet")
        changed = []
    changed += _lines_z(_git(toplevel, "ls-files", "-z", "--others", "--exclude-standard").stdout)
    for name in dict.fromkeys(changed):
        source, target = toplevel / name, clone / name
        if source.exists() or source.is_symlink():
            _copy_file(source, target)
        elif target.exists() or target.is_symlink():
            target.unlink() if not target.is_dir() else shutil.rmtree(target)
    relative_specs = _inside(specs_dir, toplevel)
    if relative_specs is not None and specs_dir.is_dir():
        target = clone / relative_specs
        if target.exists():
            shutil.rmtree(target)
        _copy_tree(specs_dir, target)
    return clone


def rehearse(argv: list[str], *, repo_root: Path, specs_dir: Path, report: Path | None) -> int:
    """Run ``close ticket`` (argv without --dry-run) in a scratch copy; return its exit."""
    cwd = Path.cwd().resolve()
    top = _git(repo_root, "rev-parse", "--show-toplevel", check=False)
    if top.returncode != 0:
        print("ERROR: close ticket --dry-run needs a git checkout: it rehearses the close in a "
              "scratch clone of this repository", file=sys.stderr)
        return 2
    toplevel = Path(top.stdout.decode().strip()).resolve()
    scratch = Path(tempfile.mkdtemp(prefix="tla-spec-dev-close-dry-run-"))
    try:
        clone = build_scratch(toplevel, specs_dir.resolve(), scratch)
        root_in_clone = clone / (_inside(repo_root, toplevel) or Path())
        cwd_relative = _inside(cwd, toplevel)
        clone_cwd = clone / cwd_relative if cwd_relative is not None else root_in_clone
        clone_cwd.mkdir(parents=True, exist_ok=True)
        arguments = child_arguments(argv, cwd, toplevel, clone, clone_cwd)
        before = _snapshot(clone)
        script = Path(__file__).resolve().parent / "tla_spec_dev.py"
        done = subprocess.run([sys.executable, str(script), "--repo-root", str(root_in_clone), *arguments],
                              cwd=clone_cwd, capture_output=True, text=True)
        after = _snapshot(clone)
        # Say the paths the reader has, not the scratch copy's.
        for stream, text in ((sys.stdout, done.stdout), (sys.stderr, done.stderr)):
            stream.write(text.replace(str(clone), str(toplevel)))
        created = sorted(set(after) - set(before))
        deleted = sorted(set(before) - set(after))
        # A rewrite with the same bytes (promotion copies desired over current) is not a change.
        modified = sorted(p for p in set(before) & set(after)
                          if before[p] != after[p] and not _same_bytes(clone / p, toplevel / p))
        verdict = "would succeed" if done.returncode == 0 else f"would REFUSE (exit {done.returncode})"
        print(f"DRY RUN: the close {verdict}. It ran against a scratch copy of {toplevel}; "
              "nothing there changed.")
        if done.returncode == 0:
            for label, paths in (("create", created), ("modify", modified), ("delete", deleted)):
                for path in paths:
                    print(f"  would {label}: {path}")
        if report is not None:
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(json.dumps({
                "command": "tla-spec-dev close ticket", "argv": arguments, "exit": done.returncode,
                "repository": str(toplevel), "head": _git(toplevel, "rev-parse", "-q", "--verify", "HEAD",
                                                         check=False).stdout.decode().strip() or None,
                "writes": {"create": created, "modify": modified, "delete": deleted},
                "stdout": done.stdout.replace(str(clone), str(toplevel)),
                "stderr": done.stderr.replace(str(clone), str(toplevel)),
            }, indent=2) + "\n", encoding="utf-8")
        return done.returncode
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
