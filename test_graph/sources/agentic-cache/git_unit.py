"""Independent Git-backed home measurement. Run after the other cache timings."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import extentprobe as ep


def git(unit, *args):
    return subprocess.check_output(["git", "-C", unit, *args], text=True,
                                   stderr=subprocess.PIPE, timeout=30).strip()


def common(unit):
    return Path(git(unit, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve(strict=True)


def registered(unit, parent):
    """A copied pointer can resolve and still belong to another checkout."""
    try:
        if not (parent / ".git").exists() or parent.is_symlink():
            return False
        store = common(parent)
        private = Path(git(unit, "rev-parse", "--absolute-git-dir")).resolve(strict=True)
        return (common(unit) == store and private.parent == store / "worktrees"
                and Path((private / "gitdir").read_text().strip()).resolve(strict=True)
                == (unit / ".git").resolve(strict=True))
    except (OSError, subprocess.CalledProcessError, RuntimeError):
        return False


def classify(unit, parent):
    if unit.is_symlink():
        return "linked"
    marker = unit / ".git"
    if marker.is_symlink():
        return "invalid"
    if marker.is_dir():
        return "own_object_store"
    if marker.is_file():
        return "worktree" if registered(unit, parent) else "invalid"
    return "copied"


def measure(unit, parent):
    # This process is isolated from the historical 4 KiB census in classprobe.
    ep.MIN_MEASURABLE_BYTES = 1
    mounts = ep._mountinfo()
    ref = str(parent)
    target = str(unit)
    ino, ext, _, errs = ep.index(ref, ep.device_scope_hazard(mounts, ref))
    stats, errors = ep.measure(target, ino, ext, ep.device_scope_hazard(mounts, target))
    if errs or errors:
        raise RuntimeError(errs + errors)
    shape = classify(unit, parent)
    if shape in ("invalid", "linked"):
        raise RuntimeError(f"unexpected child checkout {shape}")
    return {"shape": shape, "unit_trees_copied": int(shape != "worktree"),
            "own_object_stores": int(shape == "own_object_store"),
            "private_bytes": stats["bytes"] - stats["sharedBytes"],
            "apparent_bytes": stats["bytes"], "files": stats["files"]}


def fixture(base):
    name = "ac-git-unit"
    source = base / name
    source.mkdir()
    (source / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Small Git fixture.\n---\n# Fixture\n")
    (source / "skill-manager.toml").write_text(f'[skill]\nname = "{name}"\nversion = "0.1.0"\ndescription = "Small Git fixture."\n')
    git(source, "init", "-q", "-b", "main")
    git(source, "add", ".")
    git(source, "-c", "user.name=fixture", "-c", "user.email=test@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
    check = base / "control"
    git(source, "worktree", "add", "--detach", str(check))
    other = base / "other"
    git(source, "clone", "--quiet", str(source), str(other))
    fake = base / "broken"
    fake.mkdir()
    marker = fake / ".git"
    marker.write_text("gitdir: missing\n")
    if classify(check, source) != "worktree" or classify(check, other) != "invalid" or classify(fake, source) != "invalid":
        raise RuntimeError("wrong-store or broken pointer control failed")
    marker.write_bytes((check / ".git").read_bytes())
    if classify(fake, source) != "invalid":
        raise RuntimeError("copied gitdir control failed")
    root, child = [base / level / ".skill-manager" for level in ("root", "child")]
    for home in (root, child):
        home.mkdir(parents=True)
    env = dict(os.environ, SKILL_MANAGER_HOME=str(root), SKILL_MANAGER_SHARED_STORE=str(base / "store"),
               CLAUDE_HOME=str(base / "claude"), CODEX_HOME=str(base / "codex"), GEMINI_HOME=str(base / "gemini"),
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    def sm(*args, check=True):
        result = subprocess.run([ROOT / "skill-manager", *args], env=env, text=True,
                                capture_output=True, timeout=120)
        if check and result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
    try:
        sm("install", "git+" + source.as_uri(), "--yes", "--no-bind-default")
        local = base / "ac-local-unit"
        local.mkdir()
        for file in ("SKILL.md", "skill-manager.toml"):
            (local / file).write_text((source / file).read_text().replace(name, local.name))
        (local / ".gitignore").write_text("ignored.txt\n")
        (local / "ignored.txt").write_text("original")
        sm("install", local, "--yes", "--no-bind-default")
        sm("home", "clone", "--from", root, "--to", child, "--cache", "units=shared")
        private = base / "private" / ".skill-manager"
        sm("home", "clone", "--from", root, "--to", private, "--cache", "units=private")
        copy = private / "skills" / local.name
        if not (copy / ".git").is_dir() or git(copy, "remote"):
            raise RuntimeError("private local snapshot retained a remote into another home")
        sm("sync", local.name, "--skip-mcp", "--home", private)
        snapshot, imported = (h / "skills" / local.name for h in (child, root))
        if (not registered(snapshot, imported) or (local / ".git").exists()
                or (snapshot / "ignored.txt").read_text() != "original"):
            raise RuntimeError("plain-directory source or shared snapshot was not preserved")
        (snapshot / "ignored.txt").write_text("independent")
        if any((p / "ignored.txt").read_text() != "original" for p in (local, imported)):
            raise RuntimeError("ticket edit reached its parent or the operator's local directory")
        unit, parent = [home / "skills" / name for home in (child, root)]
        if (unit / "SKILL.md").read_bytes() != (source / "SKILL.md").read_bytes():
            raise RuntimeError("missing or altered child content")
        result = measure(unit, parent)
        if (result["shape"] != "worktree" or result["own_object_stores"] or result["unit_trees_copied"]
                or common(parent) == common(source)
                or git(unit, "rev-parse", "--absolute-git-dir") == git(parent, "rev-parse", "--absolute-git-dir")):
            raise RuntimeError(f"expected independent worktrees in one external store: {result}")
        return result
    finally:
        for home in (child, root, base / "private" / ".skill-manager"):
            sm("gateway", "down", "--home", home, check=False)


if __name__ == "__main__":
    if len(sys.argv) == 3:
        print(classify(Path(sys.argv[1]), Path(sys.argv[2])))
    else:
        with tempfile.TemporaryDirectory(prefix="ac-git-unit-") as tmp:
            print(json.dumps(fixture(Path(tmp)), sort_keys=True))
