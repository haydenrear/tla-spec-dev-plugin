"""Black-box graph fixture. Every repository and every destructive command stays in a fresh directory."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]


def run(*args, cwd=None, code=0):
    result = subprocess.run(args, cwd=cwd, text=True, capture_output=True, timeout=60)
    if result.returncode != code:
        raise RuntimeError(f"{args} returned {result.returncode}, expected {code}: {result.stdout} {result.stderr}")
    return result.stdout.strip()


def git(path, *args):
    return run("git", *args, cwd=path)


def wta(*args, code=0):
    doc = json.loads(run(sys.executable, "-m", "wta", *args, code=code))
    if doc["exit_code"] != code:
        raise RuntimeError(doc)
    return doc


def check(condition, message):
    if not condition:
        raise RuntimeError(message)
    print("PASS", message, flush=True)


def apply(*args):
    plan = wta(*args)["result"]
    check(not plan["delete"]["stores"], "home retirement leaves the shared store")
    wta(*args, "--yes", "--plan", plan["plan"])


def hierarchy(remote):
    store = remote.parent / "shared.git"
    homes = [remote.parent / name for name in ("root", "project", "epic", "ticket")]
    units = [home / "skills" / "example" for home in homes]
    for i, (home, unit) in enumerate(zip(homes, units)):
        start = ["--parent-checkout", units[i-1]] if i else ["--url", remote, "--shared"]
        wta("add", "--store", store, "--home", home, "--home-id", home.name, "--path", unit, *start)
        check(Path(git(unit, "rev-parse", "--git-common-dir")).samefile(store), f"{home.name} shares objects")
        check(git(unit, "branch", "--show-current") == f"home/{home.name}/main", f"{home.name} owns its branch")
        if i:
            check(git(unit, "rev-parse", "HEAD") == git(units[i-1], "rev-parse", "HEAD")
                  and not (unit / "dirty").exists(), "inherits only immediate parent commit")
        (unit / home.name).write_text(home.name)
        git(unit, "add", home.name)
        git(unit, "commit", "-qm", home.name)
        (unit / "dirty").write_text("local scratch")
    for unit in units:
        (unit / "dirty").unlink()
    records = wta("list", "--store", store)["result"]["records"]
    check({r["home_id"]: r["parent_home_id"] for r in records} ==
          {"root": None, "project": "root", "epic": "project", "ticket": "epic"}, "persistent ancestry")
    for args in [("release", "--checkout", units[1]), ("close-out", "--home", homes[1]),
                 ("close-out", "--worktree", units[2]), ("remove", "--checkout", units[1])]:
        check("reparent" in str(wta(*args, code=20)["cases"]), f"{args[0]} protects live children")
    check("cyclic" in str(wta("reparent", "--checkout", units[1], "--parent-checkout", units[3],
                              code=20)["cases"]), "rejects ancestry cycles")
    check("immediate parent" in str(wta("sync", "--source", units[3], "--checkout", units[0], code=20)),
          "no skipping the project and epic")
    for i in range(3, 0, -1):
        before = git(units[i-1], "rev-parse", "HEAD")
        args = ("sync", "--source", units[i], "--checkout", units[i-1])
        check(wta(*args, "--check")["result"]["status"] == "UPDATED"
              and git(units[i-1], "rev-parse", "HEAD") == before, "dry run preserves destination")
        wta(*args)
    check((units[0] / "ticket").read_text() == "ticket", "ticket changes reached root through each parent")
    wta("reparent", "--checkout", units[3], "--parent-checkout", units[1])
    apply("release", "--checkout", units[2])
    check(git(units[3], "status", "--porcelain") == "" and (units[3] / "ticket").exists(),
          "ticket survives intermediate retirement")
    for i in (3, 1, 0):
        apply("close-out", "--home", homes[i])
    check(store.exists() and not wta("list", "--store", store)["result"]["records"], "empty shared store retained")


def collision(remote):
    store = remote.parent / "shared.git"
    parent, child = (remote.parent / name / "unit" for name in ("parent", "child"))
    for unit in (parent, child):
        start = ["--shared", "--url", remote] if unit == parent else ["--parent-checkout", parent]
        wta("add", "--store", store, "--home", unit.parent, "--home-id", unit.parent.name,
            "--path", unit, *start)
    (store / "info").mkdir(exist_ok=True)
    (store / "info/exclude").write_text("private\n")
    (parent / "private").write_text("local only")
    (child / "private").write_text("incoming")
    git(child, "add", "-f", "private")
    git(child, "commit", "-qm", "track private")
    for mode in ("fast-forward", "merge"):
        if mode == "merge":
            git(parent, "commit", "--allow-empty", "-qm", "diverge")
        before = git(parent, "rev-parse", "HEAD")
        for extra in (["--check"], []):
            answer = wta("sync", "--source", child, "--checkout", parent, "--merge", *extra)
            check(answer["result"]["status"] == "HELD_BACK" and
                  git(parent, "rev-parse", "HEAD") == before and
                  (parent / "private").read_text() == "local only",
                  f"{mode} {'preview' if extra else 'act'} preserves ignored data")


def deletion(remote):
    main, side = remote.parent / "primary", remote.parent / "side"
    git(remote.parent, "clone", "-q", remote, main)
    git(main, "worktree", "add", "-qb", "side", side)
    def stage(value):
        (side / "a").write_text(value)
        git(side, "add", "a")
        (side / "a").write_text("unchanged working copy")
    stage("first index")
    args = ("remove", "--checkout", main)
    plan = wta(*args)["result"]
    stage("second index")
    refused = wta(*args, "--yes", "--plan", plan["plan"], code=20)
    check("WTA-PLAN-CHANGED" in str(refused["cases"]) and git(side, "show", ":a") == "second index",
          "R2I-E9 changing only another checkout's index invalidates confirmation")
    store = remote.parent / "branches.git"
    for name in ("A", "B"):
        wta("add", "--store", store, "--url", remote, "--home-id", name, "--path", remote.parent / name)
    a = remote.parent / "A"
    git(a, "commit", "--allow-empty", "-qm", "reflog only")
    sha = git(a, "rev-parse", "HEAD")
    git(a, "reset", "--hard", "HEAD^")
    git(store, "reflog", "delete", "refs/heads/home/A/main@{1}")
    apply("remove", "--checkout", a)
    release = wta("release", "--store", store, "--home-id", "A")["result"]
    check(sha in json.dumps(release["delete"]["branches"]), "R2I-E5 release names commit retained only on the old side of a reflog entry")


def skill_manager(remote):
    home = remote.parent
    os.environ.update(SKILL_MANAGER_WTA=str(Path(sys.executable).parent / "wta"),
                      SKILL_MANAGER_INSTALL_DIR=str(ROOT), SKILL_MANAGER_HOME=str(home / "tool"),
                      CLAUDE_HOME=str(home / ".claude"), CLAUDE_CONFIG_DIR=str(home / ".claude"),
                      CODEX_HOME=str(home / ".codex"), GEMINI_HOME=str(home / ".gemini"),
                      JAVA_TOOL_OPTIONS=f"-Duser.home={home}", JBANG_DIR=str(JBANG_DIR), JBANG_REPO=str(MAVEN))
    (home / "tool").mkdir()
    layers = [home / name / ".skill-manager" for name in ("root", "project", "epic", "ticket")]
    (layers[0] / "installed").mkdir(parents=True)
    store = home / "shared.git"
    units = [layer / "skills/example" for layer in layers]
    wta("add", "--shared", "--store", store, "--home-id", "root", "--url", remote,
        "--home", layers[0], "--path", units[0])
    second = home / "second.git"
    git(home, "clone", "--bare", "-q", remote, "second-remote.git")
    wta("add", "--shared", "--store", second, "--home-id", "root", "--url", home / "second-remote.git",
        "--home", layers[0], "--path", layers[0] / "skills/second")

    def cli(verb, source, dest, *args):
        run("jbang", str(ROOT / "SkillManager.java"), "home", verb, "--from", source, "--to", dest, *args,
            cwd=ROOT)
    for i in range(1, 4):
        cli("clone", layers[i-1], layers[i])
        check(Path(git(units[i], "rev-parse", "--git-common-dir")).samefile(store)
              and git(units[i], "branch", "--show-current") != git(units[i-1], "branch", "--show-current"),
              "home clone creates an independent shared checkout")
        other = layers[i] / "skills/second"
        check(Path(git(other, "rev-parse", "--git-common-dir")).samefile(second)
              and git(other, "branch", "--show-current") == git(units[i], "branch", "--show-current"),
              "two repositories share a home id but keep distinct object stores")
    private = home / "private" / ".skill-manager"
    cli("clone", layers[0], private, "--cache", "units=private")
    check((private / "skills/example/.git").is_dir() and not (private / ".wta-home.json").exists(),
          "explicit private clone has its own Git directory and no shared identity")
    (units[3] / "a").write_text("ticket edit")
    promote = ("sync", "--source", units[3], "--checkout", units[2], "--merge")
    parent_tip = git(units[2], "rev-parse", "HEAD")
    check(wta(*promote)["result"]["status"] == "HELD_BACK"
          and git(units[2], "rev-parse", "HEAD") == parent_tip
          and (units[3] / "a").read_text() == "ticket edit", "dirty edits cannot silently cross homes")
    git(units[3], "commit", "-qam", "ticket edit")
    for i in range(3, 0, -1):
        cli("sync", layers[i], layers[i-1], "--unit", "example")
        check((units[i-1] / "a").read_text() == "ticket edit"
              and git(units[i-1], "rev-parse", "HEAD") == git(units[3], "rev-parse", "HEAD"),
              "home sync promotes the actual ticket commit")
    run("jbang", str(ROOT / "SkillManager.java"), "home", "close-out",
        "--home", layers[3], "--into", layers[2], cwd=ROOT)
    check(units[3].is_dir(), "Java close-out approves a fully synced leaf without deleting it")
    # Exercise the sibling-ticket race with real branches and separate indexes.
    sibling_home = home / "sibling" / ".skill-manager"
    cli("clone", layers[2], sibling_home)
    sibling = sibling_home / "skills/example"
    for checkout, value in ((sibling, "sibling change"), (units[3], "ticket change")):
        (checkout / "a").write_text(value)
        git(checkout, "commit", "-qam", value)
    cli("sync", sibling_home, layers[2], "--unit", "example")
    tips = [git(u, "rev-parse", "HEAD") for u in (units[2], units[3])]
    check(wta(*promote)["result"]["status"] == "CONFLICTED"
          and [git(u, "rev-parse", "HEAD") for u in (units[2], units[3])] == tips
          and all(not git(u, "status", "--porcelain") for u in (units[2], units[3])),
          "conflicting ticket preserves both branches and indexes")
    (units[3] / "a").write_text("sibling change")
    git(units[3], "commit", "-qam", "resolve sibling conflict")
    check(wta(*promote)["result"]["status"] == "MERGED", "resolved tickets can merge")
    wta("sync", "--source", units[2], "--checkout", units[3])
    git(units[3], "commit", "-qm", "reflog-only", "--allow-empty")
    git(units[3], "reset", "--hard", "HEAD^")
    run("jbang", str(ROOT / "SkillManager.java"), "home", "close-out",
        "--home", layers[3], "--into", layers[2], cwd=ROOT, code=1)
    check("reflog-only" in git(units[3], "reflog"), "Java close-out preserves reflog-only work")


if __name__ == "__main__":
    JBANG_DIR = Path(os.environ.get("JBANG_DIR", Path.home() / ".jbang"))
    MAVEN = Path(os.environ.get("JBANG_REPO", Path.home() / ".m2/repository"))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        os.chdir(root)
        for key in list(os.environ):
            if key.startswith(("GIT_", "SKILL_MANAGER_", "XDG_")):
                del os.environ[key]
        os.environ.update(HOME=str(root), GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="fixture",
                          GIT_AUTHOR_EMAIL="fixture@example.org", GIT_COMMITTER_NAME="fixture",
                          GIT_COMMITTER_EMAIL="fixture@example.org", PYTHONPATH=str(ROOT / "wta/src"))
        git(root, "init", "-qb", "main", "seed")
        (root / "seed/a").write_text("base")
        (root / "seed/SKILL.md").write_text("---\nname: example\ndescription: Example\n---\nExample\n")
        git(root / "seed", "add", "a", "SKILL.md")
        git(root / "seed", "commit", "-qm", "base")
        git(root, "clone", "--bare", "-q", "seed", "remote.git")
        {"collision": collision, "hierarchy": hierarchy, "deletion": deletion, "cli": skill_manager}[sys.argv[1]](root / "remote.git")
