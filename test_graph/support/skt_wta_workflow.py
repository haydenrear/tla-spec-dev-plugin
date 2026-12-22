"""Stage a submodule change outside the removed checkout and try stale confirmation."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def exercise(root, wrapper, engine):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SKT_", "SKILL_MANAGER_"))}
    env.update(HOME=str(root), SKT_WTA=str(engine / "wta"), GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="fixture", GIT_AUTHOR_EMAIL="fixture@example.org",
               GIT_COMMITTER_NAME="fixture", GIT_COMMITTER_EMAIL="fixture@example.org")

    def run(*argv, cwd=root, code=0):
        proc = subprocess.run(argv, cwd=cwd, env=env, text=True, capture_output=True, timeout=60)
        if proc.returncode != code:
            raise RuntimeError(f"{argv}: {proc.returncode} {proc.stderr[-2000:]}")
        return proc

    parent, upstream, side = (root / name for name in ("parent", "upstream", "side"))
    for path in (parent, upstream):
        run("git", "init", "-qb", "main", path)
        (path / "a").write_text("original")
        run("git", "add", "a", cwd=path)
        run("git", "commit", "-qm", "seed", cwd=path)
    run("git", "-c", "protocol.file.allow=always", "submodule", "add", "-q", upstream, "sub", cwd=parent)
    run("git", "commit", "-qm", "submodule", cwd=parent)
    run("git", "worktree", "add", "-qb", "topic", side, cwd=parent / "sub")
    argv = (wrapper, "wta", "remove", "--checkout", parent)
    before = json.loads(run(*argv).stdout)["result"]["plan"]
    (side / "a").write_text("staged")
    run("git", "add", "a", cwd=side)
    (side / "a").write_text("original")
    preview = run(*argv)
    rows = json.loads(preview.stdout)["result"]["store_states"][0]["module_indexes"]
    admin = run("git", "rev-parse", "--absolute-git-dir", cwd=side).stdout.strip()
    row, = [r for r in rows if r["gitdir"] == admin]
    if row["staged"] != 1 or any(s not in preview.stderr for s in (admin, "1 STAGED", row["index"])):
        raise RuntimeError("skt omitted staged submodule data: " + preview.stderr[-1600:])
    print("PASS installed skt reports the external submodule index and staged count")
    stale = run(*argv, "--yes", "--plan", before, code=20)
    if ("WTA-PLAN-CHANGED" not in {c["id"] for c in json.loads(stale.stdout)["cases"]}
            or run("git", "show", ":a", cwd=side).stdout != "staged"):
        raise RuntimeError("stale confirmation failed to preserve the staged bytes")
    print("PASS stale confirmation refused and index still readable")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp).resolve(), sys.argv[1], Path(os.environ.get("MRC_SKILL_MANAGER_ROOT", Path(__file__).resolve().parents[2] / "engine/skill-manager")).resolve())
