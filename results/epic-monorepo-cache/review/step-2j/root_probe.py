"""Read the current root installation shape and compare legacy custody with a WTA preview."""

from pathlib import Path
import json
import os
import subprocess
import tempfile
import time

sm = Path.cwd()
wta = Path(os.environ.get("REVIEW_WTA", sm / "wta/.venv/bin/wta"))
with tempfile.TemporaryDirectory() as td:
    root = Path(td).resolve()
    user = root / "user"
    user.mkdir()
    home = user / ".skill-manager"
    child = root / "project/.skill-manager"
    home.mkdir()
    child.parent.mkdir()
    src = root / "source"
    src.mkdir()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("SKT_", "SKILL_MANAGER_", "GIT_", "CLAUDE_", "CODEX_", "GEMINI_", "XDG_")
        )
    }
    env.update(
        HOME=str(user),
        JAVA_TOOL_OPTIONS=f"-Duser.home={user} -Dskill-manager.harness-cli.disabled=true",
        JBANG_OFFLINE="true",
        JBANG_DIR=os.environ.get("JBANG_DIR", str(Path.home() / ".jbang")),
        JBANG_REPO=os.environ.get("JBANG_REPO", str(Path.home() / ".m2/repository")),
        UV_OFFLINE="1",
        SKILL_MANAGER_HOME=str(home),
        SKILL_MANAGER_SHARED_STORE=str(root / "shared"),
        CLAUDE_HOME=str(user / ".claude"),
        CODEX_HOME=str(user / ".codex"),
        GEMINI_HOME=str(user / ".gemini"),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="fixture",
        GIT_AUTHOR_EMAIL="test@example.org",
        GIT_COMMITTER_NAME="fixture",
        GIT_COMMITTER_EMAIL="test@example.org",
    )

    def run(*cmd, cwd=root, code=0):
        r = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=90, env=env
        )
        if r.returncode != code:
            raise RuntimeError((cmd, r.returncode, r.stdout[-950:], r.stderr[-950:]))
        return r.stdout.strip()

    def git(path, *args):
        return run("git", *args, cwd=path)

    def cli(*args):
        return run(sm / "skill-manager", *args)

    git(src, "init", "-qb", "main")
    (src / "SKILL.md").write_text(
        "---\nname: review-unit\ndescription: scratch check\n---\n# Review\n"
    )
    (src / "skill-manager.toml").write_text(
        '[skill]\nname="review-unit"\nversion="0.1.0"\n'
    )
    (src / "data").write_bytes(bytes(range(256)) * 4096)
    git(src, "add", ".")
    git(src, "commit", "-qm", "base")
    remote = root / "remote.git"
    git(root, "clone", "-q", "--bare", src, remote)
    cli("install", "git+" + remote.as_uri(), "--yes", "--no-bind-default")
    cli("home", "clone", "--from", home, "--to", child)

    def measure(h):
        unit = h / "skills/review-unit"
        assert (unit / "data").read_bytes() == (src / "data").read_bytes()
        common = Path(
            git(unit, "rev-parse", "--path-format=absolute", "--git-common-dir")
        )
        assert git(unit, "rev-parse", "--show-toplevel") == str(unit)
        print(
            h.parent.name if h in (home, child) else "replacement",
            "gitdir" if (unit / ".git").is_dir() else "gitfile",
            "branch",
            git(unit, "branch", "--show-current"),
            "files",
            sum(
                p.stat().st_size
                for p in unit.rglob("*")
                if p.is_file() and not p.is_symlink() and ".git" not in p.parts
            ),
            "git bytes",
            sum(
                p.stat().st_size
                for p in common.rglob("*")
                if p.is_file() and not p.is_symlink()
            ),
            flush=True,
        )
        return common

    print("same common dir", measure(home).samefile(measure(child)))
    gate = [
        sm / "skill-manager",
        "home",
        "close-out",
        "--home",
        child,
        "--into",
        home,
        "--json",
    ]
    assert json.loads(run(*gate))["safe"] is True
    edit = child / "skills/review-unit/SKILL.md"
    edit.write_text(edit.read_text() + "\nedited in project\n")
    assert json.loads(run(*gate, code=1))["safe"] is False
    print("legacy clean exit 0, edited exit 1, safe=false", flush=True)
    start = time.monotonic()
    preview = json.loads(run(wta, "close-out", "--home", child))
    print(
        "WTA",
        preview["outcome"],
        "exit",
        preview["exit_code"],
        "elapsed",
        round(time.monotonic() - start, 3),
        "seconds",
        flush=True,
    )
    assert preview["outcome"] == "announced" and edit.read_text().endswith(
        "edited in project\n"
    )

    print("dry run preserved edited bytes")

    # Rehearse the additive part of migration independently of the installer.
    old = edit.parent
    git(old, "switch", "-qc", "topic/local")
    (old / "local").write_text("only on this branch")
    git(old, "add", "local")
    git(old, "commit", "-qm", "local branch only")
    store = root / "migrated.git"
    git(root, "init", "--bare", "-q", store)
    git(store, "remote", "add", "origin", remote.as_uri())
    git(store, "fetch", "origin")
    git(store, "fetch", "--no-tags", old, "refs/heads/*:refs/migration/project/*")
    for branch in git(
        old, "for-each-ref", "--format=%(refname:short)", "refs/heads"
    ).splitlines():
        assert git(store, "rev-parse", "refs/migration/project/" + branch) == git(
            old, "rev-parse", "refs/heads/" + branch
        )
    replacement = root / "replacement"
    checkout = replacement / "skills/review-unit"
    run(
        wta,
        "add",
        "--store",
        store,
        "--shared",
        "--home-id",
        "replacement",
        "--path",
        checkout,
        "--home",
        replacement,
        "--from",
        git(old, "rev-parse", "HEAD"),
    )
    assert (checkout / "local").read_text() == "only on this branch"
    assert (checkout / "SKILL.md").read_text() != (old / "SKILL.md").read_text()
    assert measure(replacement).samefile(store)
    assert git(store, "rev-parse", "origin/main") == git(src, "rev-parse", "HEAD")
    after = json.loads(run(wta, "close-out", "--home", child))
    assert (
        after["outcome"] == "announced"
        and after["result"]["plan"] != preview["result"]["plan"]
    )
    assert edit.read_text().endswith("edited in project\n") and checkout.is_dir()
    print(
        "branches retained, upstream unchanged, dirty edit remains only in original, no confirmation"
    )
