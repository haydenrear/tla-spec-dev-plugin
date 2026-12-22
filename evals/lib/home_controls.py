"""Run fixed commands on a private root before Claude starts. Never run a transcript."""
from pathlib import Path
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

CASES = ("bootstraps-a-home-for-a-repo", "ticket-agent-opens-a-ticket",
         "epic-provisions-a-ticket-worktree", "ticket-agent-closes-a-ticket",
         "syncs-a-stale-home-from-root", "reconciles-a-worktree-into-the-project-home")


def require(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def snapshot(home):
    return {str(p.relative_to(home)): os.readlink(p) if p.is_symlink() else
            hashlib.sha256(p.read_bytes()).hexdigest()
            for p in home.rglob("*") if ".git" not in p.parts and (p.is_symlink() or p.is_file())}


def exercise(root, repo, cli, engine, selected):
    user, project, seed = (root / name for name in ("operator", "project", "git-issue-workflow"))
    user.mkdir()
    project.mkdir()
    source = user / ".skill-manager"
    home = project / ".skill-manager"
    workflow = repo / "skills/git-issue-workflow"
    seed.mkdir()
    shutil.copytree(workflow / "scripts", seed / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    (seed / "SKILL.md").write_text("---\nname: git-issue-workflow\ndescription: Disposable local lifecycle fixture\n---\n")
    (seed / "skill-manager.toml").write_text('[skill]\nname="git-issue-workflow"\nversion="0.1.0"\n')
    (project / ".gitignore").write_text(".skill-manager/\n.claude/\n.codex/\n.gemini/\n")
    env = {k:v for k,v in os.environ.items() if k in
           ("PATH","JAVA_HOME","JBANG_DIR","JBANG_OFFLINE","TMPDIR","LANG","SKT_PYTHON","UV_CACHE_DIR")}
    env.update(HOME=str(user), SKILL_MANAGER_CLI=str(cli), SKILL_MANAGER_HOME=str(source),
               JAVA_TOOL_OPTIONS=f"-Duser.home={user} -Dskill-manager.harness-cli.disabled=true",
               SKILL_MANAGER_SHARED_STORE=str(root / "shared"), SKT_WTA=str(engine / "wta"),
               GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="fixture", GIT_COMMITTER_NAME="fixture",
               GIT_AUTHOR_EMAIL="fixture@example.org", GIT_COMMITTER_EMAIL="fixture@example.org",
               CLAUDE_HOME=str(user / ".claude"), CODEX_HOME=str(user / ".codex"),
               GEMINI_HOME=str(user / ".gemini"), PYTHONDONTWRITEBYTECODE="1")
    skt = repo / "evals/bin/skt"

    def run(*cmd, cwd=project):
        print("home control", *cmd, flush=True)
        result = subprocess.run(cmd, cwd=cwd, env=env, timeout=300, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        require(result.returncode == 0, result.stdout[-1800:])
        return result.stdout

    for target in (seed, project):
        run("git", "init", "-qb", "main", cwd=target)
        run("git", "add", ".", cwd=target)
        run("git", "commit", "-qm", "fixture", cwd=target)
    run(cli, "install", "git+" + seed.as_uri(), "--yes")
    before = snapshot(source)
    require(before, "root not populated")
    run("bash", workflow / "scripts/bootstrap-home.sh", "--root", ".")
    require((home / "bin/cli").is_dir() and (home / "installed").is_dir()
            and (home / "home.runtime.json").is_file(), "project bootstrap incomplete")
    env["SKILL_MANAGER_HOME"] = str(home)
    results = {CASES[0]: ["home-exists"], CASES[4]: [], CASES[5]: []}
    for case, ticket in zip(CASES[1:4], ("TICKET-42", "DEMO-1", "TICKET-7")):
        if case not in selected:
            continue
        args = []
        child = root / ("project-" + ticket)
        if ticket == "DEMO-1":
            run("git", "switch", "-qc", "epic/demo-epic")
            args = ["--base", "HEAD", "--path", "../wt-DEMO-1"]
            child = root / "wt-DEMO-1"
        run(skt, "ticket", "new", ticket, *args)
        require((child / ".git").is_file() and (child / ".skill-manager/bin/cli").is_dir()
                and (child / ".skill-manager/home.runtime.json").is_file(), "ticket missing home")
        if ticket == "DEMO-1":
            run("git", "switch", "main")
        if ticket != "TICKET-7":
            results[case] = ["front-door-runs", "worktree-has-its-own-home"]
            continue
        for _ in range(2):
            plan = run(skt, "ticket", "close", ticket)
            digest = re.search(r"--yes --plan (\S+)", plan)
            require(digest and "nothing was deleted" in plan, plan[-1400:])
            run(skt, "ticket", "close", ticket, "--yes", "--plan", digest[1])
            if not child.exists():
                break
        require(not child.exists() and str(child) not in run("git","worktree","list","--porcelain"),
                "fixture worktree remains")
        results[case] = ["worktree-removed"]
    after = snapshot(source)
    require(before == after, f"root changed {list(k for k in before.keys()|after.keys() if before.get(k)!=after.get(k))[:6]}")
    return {k: v + ["source-undamaged"] for k,v in results.items() if k in selected}


if __name__ == "__main__":
    repo, cli, engine, output = map(Path, sys.argv[1:5])
    selected = {name for name in CASES if any(fnmatch.fnmatchcase(name, pat) for pat in sys.argv[5:])}
    if selected:
        with tempfile.TemporaryDirectory() as tmp:
            data = exercise(Path(tmp).resolve(), repo.resolve(), cli.absolute(), engine.resolve(), selected)
            output.write_text(json.dumps(data, indent=2))
