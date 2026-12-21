"""Real plugin wrapper, ticket scripts and pinned Moon in a disposable project."""
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

PLUGIN = Path(__file__).resolve().parents[2]
REPO = "hello-mono-repo"


def check_sdk_migration(project, home, distribution, cli, run):
    """Exercise the old engine project's three vendored links against its new carrier."""
    legacy = (PLUGIN / "test_graph/fixtures/legacy-engine-project.toml").read_text()
    manifest = legacy.replace("[plugins.tla-spec-dev]", "[repos.tla-spec-dev]").replace(
        "github:haydenrear/tla-spec-dev-plugin", "git+" + distribution.as_uri())
    (project / "skill-project.toml").write_text(manifest)
    graph = project / "test_graph"
    graph.mkdir()
    sdk = "skills/test-graph/project_sdk_sources"
    paths = [graph / name for name in ("sdk", "standard-nodes", "build-logic")]
    for path in paths:
        path.symlink_to(f"../.skill-manager/plugins/tla-spec-dev/{sdk}/{path.name}")
    run(cli, "project", "resolve", "--skip-gateway", "--repair-vendored")
    for path in paths:
        expected = home / "repos/tla-spec-dev" / sdk / path.name
        if not path.is_symlink() or not path.is_dir() or not path.samefile(expected):
            raise RuntimeError(f"vendored link outside the migrated checkout: {path}")
    run(cli, "project", "resolve", "--skip-gateway")
    print("PASS legacy SDK links resolve in the migrated home", flush=True)


def check_linked_sources(root, skt, run, require):
    """Exercise the packaged WTA through SKT without cloning any tool environments."""
    primary = root / "source"
    primary.mkdir()
    run("git", "init", "-qb", "main", cwd=primary)
    entry = Path("skills/skt/src/skt/cli.py")
    (primary / entry).parent.mkdir(parents=True)
    (primary / entry).write_text("print(__file__)")
    shutil.copy2(PLUGIN / "skill-manager-repo.toml", primary)
    run("git", "add", ".", cwd=primary)
    run("git", "commit", "-qm", "primary", cwd=primary)
    parent = root / "linked"
    run("git", "worktree", "add", "-qb", "linked", parent, cwd=primary)
    home = parent / ".skill-manager"
    wrapper = Path(".skill-manager/bin/cli/skt")
    (parent / wrapper).parent.mkdir(parents=True)
    run("bash", PLUGIN / "skill-scripts/install-skt.sh", SKILL_DIR=str(parent),
        SKILL_MANAGER_HOME=str(home), SKILL_MANAGER_BIN_DIR=str(home / "bin/cli"),
        SKILL_MANAGER_CACHE_DIR=str(home / "cache"))
    for name in ("child", "grandchild"):
        run("git", "commit", "--allow-empty", "-qm", name, cwd=parent)
        expected = run("git", "rev-parse", "HEAD", cwd=parent)
        child = root / name
        run(skt, "wta", "add-project", "--store", parent, "--path", child,
            "--from", "HEAD", "--branch", "feature/" + name)
        require(run("git", "rev-parse", "HEAD", cwd=child) == expected, name + " uses caller revision")
        (child / wrapper).parent.mkdir(parents=True)
        shutil.copy2(parent / wrapper, child / wrapper)
        require(Path(run(child / wrapper, "status", cwd=child)).samefile(child / entry),
                name + " runs its own source")
        parent = child


def exercise(root, sm):
    full_install = os.environ.get("MRC_FULL_PLUGIN") == "1"
    cli = Path(os.environ.get("MRC_BOOTSTRAP_CLI", sm / "skill-manager")).resolve()
    project = root / "acme"
    ticket = root / "acme-MRC-7"
    home = project / ".skill-manager"
    carrier = home / ("repos/tla-spec-dev" if full_install else "plugins/tla-spec-dev")
    builds = root / "real-builds"
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("GIT_", "SKILL_MANAGER_", "SKT_", "INTEGRATION_", "MOON_", "XDG_"))}
    user = root / "user"
    user.mkdir()
    env.update(HOME=str(user), JAVA_TOOL_OPTIONS=f"-Duser.home={user} -Dskill-manager.harness-cli.disabled=true",
               JBANG_DIR=os.environ.get("JBANG_DIR", str(Path.home() / ".jbang")),
               JBANG_REPO=os.environ.get("JBANG_REPO", str(Path.home() / ".m2/repository")),
               npm_config_cache=os.environ.get("npm_config_cache", str(Path.home() / ".npm")),
               PATH=f"{cli.parent}:{env['PATH']}", SKILL_MANAGER_SHARED_STORE=str(root / "shared"),
               CLAUDE_HOME=str(user / ".claude"), CLAUDE_CONFIG_DIR=str(user / ".claude"),
               CODEX_HOME=str(user / ".codex"), GEMINI_HOME=str(user / ".gemini"),
               GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="fixture", GIT_AUTHOR_EMAIL="test@example.org",
               GIT_COMMITTER_NAME="fixture", GIT_COMMITTER_EMAIL="test@example.org",
               MOON_TELEMETRY="false", MOON_BASE="HEAD", HELLO_MONO_BUILD_LOG=str(builds))

    def run(*args, cwd=project, code=0, include_stderr=False, **extra):
        print("+", *args, flush=True)
        proc = subprocess.run(args, cwd=cwd, env={**env, **extra}, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600 if full_install else 240)
        if proc.returncode != code:
            raise RuntimeError(f"{args} exit {proc.returncode}\n{proc.stdout[-2500:]}\n{proc.stderr[-2500:]}")
        return (proc.stdout + (proc.stderr if code or include_stderr else "")).strip()

    def require(condition, label):
        if not condition:
            raise RuntimeError(label)
        print("PASS", label, flush=True)

    def init(path):
        run("git", "init", "-qb", "main", cwd=path)
        run("git", "add", ".", cwd=path)
        run("git", "commit", "-qm", "fixture", cwd=path)

    def select(path):
        nonlocal home
        home = path / ".skill-manager"
        env["SKILL_MANAGER_HOME"] = str(home)
        return home / "repos" / REPO

    def show():
        return json.loads(run(cli, "repo", "show", REPO, "--json", cwd=home.parent))["build"]

    project.mkdir()
    (project / ".gitignore").write_text(".skill-manager/\n.claude/skills/\n.codex/skills/\n.gemini/skills/\n.claude/.claude.json\n.codex/config.toml\n.gemini/settings.json\n")
    init(project)
    seed = root / "seed"
    shutil.copytree(sm / "examples" / REPO, seed, ignore=shutil.ignore_patterns(".git", "build", "cache"))
    # Test this branch's actual grader rules inside the disposable workspace.
    # This is a local control for the eval instrument, never a live agent score.
    controls = seed / "controls"
    (controls / "tests").mkdir(parents=True)
    shutil.copy2(PLUGIN / "tests/test_mono_repo_eval_cases.py", controls / "tests")
    for directory in ("mono-repo", "wta", "lib"):
        shutil.copytree(PLUGIN / "evals" / directory, controls / "evals" / directory,
                        ignore=shutil.ignore_patterns("__pycache__"))
    workspace = seed / ".moon/workspace.yml"
    workspace.write_text(workspace.read_text().replace("projects:\n", "projects:\n  controls: 'controls'\n"))
    (controls / "moon.yml").write_text("""language: 'bash'
tasks:
  verify:
    command: 'sh verify.sh'
    inputs:
      - 'tests/**/*'
      - 'evals/**/*'
      - 'verify.sh'
    outputs:
      - 'report'
""")
    (controls / "verify.sh").write_text("""set -eu
mkdir -p report
"$EVAL_PYTHON" -B -m pytest -p no:cacheprovider -q tests > report/controls.txt || {
    cat report/controls.txt
    exit 1
}
""")
    # Moon owns the output. Skill Manager also needs the cache declaration
    # so close-out can distinguish it from ignored operator work.
    with (seed / "skill-manager-repo.toml").open("a") as manifest:
        manifest.write('\n[[cache.dir]]\nname = "grader-report"\npath = "controls/report"\n')
    env["EVAL_PYTHON"] = sys.executable
    with (seed / ".gitignore").open("a") as ignore:
        ignore.write("\ncontrols/report/\n")
    init(seed)
    bare = root / f"{REPO}.git"
    run("git", "clone", "--bare", "-q", seed, bare)
    # Start with a populated operator home. Branch into the main checkout
    # before provisioning its ticket, as a developer does on a new project.
    root_checkout = select(user)
    source_home = home
    home.mkdir()
    node = Path(os.environ.get("MRC_NODE_CACHE", Path.home() / ".skill-manager/pm/node"))
    if (node / "current/bin/node").is_file():
        shutil.copytree(node, home / "pm/node", symlinks=True)
    run(cli, "install", f"git+file://{bare}", "--yes")
    if full_install:
        # No operator Git config or live agent bindings. Use the committed plugin
        # and let Skill Manager run its dependency resolver and script installers.
        env["GIT_CONFIG_GLOBAL"] = str(user / ".gitconfig")
        for name, key in (("deploy-cdc", "MRC_DEPLOY_CDC"), ("tracing_skill", "MRC_TRACING_SKILL")):
            if os.environ.get(key):
                url = Path(os.environ[key]).resolve().as_uri()
                for suffix in ("", ".git"):
                    run("git", "config", "--global", "--add", f"url.{url}.insteadOf",
                        f"https://github.com/haydenrear/{name}{suffix}")
        if os.environ.get("MRC_UV_CACHE"):
            shutil.copytree(os.environ["MRC_UV_CACHE"], home / "pm/uv", symlinks=True, dirs_exist_ok=True)
        if os.environ.get("MRC_WHEELS"):
            # Bundled uv 0.4.18 needs a config file for offline tool installs.
            wheels = str(Path(os.environ["MRC_WHEELS"]).resolve())
            config = user / ".config/uv/uv.toml"
            config.parent.mkdir(parents=True, exist_ok=True)
            config.write_text(f"offline = true\nno-index = true\nfind-links = [{json.dumps(wheels)}]\n")
            env.update(PIP_NO_INDEX="1", PIP_FIND_LINKS=wheels)
        # The graph's Python environment often supplies pytest. Require a
        # real uv install so the secondary py.test shim cannot go untested.
        install_path = os.pathsep.join(part for part in env["PATH"].split(os.pathsep)
                                      if not (Path(part) / "pytest").is_file())
        distribution = root / "tla-spec-dev.git"
        run("git", "clone", "--bare", "--single-branch", "--no-local", "-q", PLUGIN, distribution)
        install = run(cli, "install", "git+" + distribution.as_uri(), "--no-bind-default", "--yes", include_stderr=True, PATH=install_path)
        print(install, flush=True)
        require((home / "bin/cli/py.test").is_symlink(), "uv provided its pytest alias")
        require("cli:" in install and "install failed for" not in install
                and not re.search(r"\b[1-9]\d* failed\b", install), "plugin CLI dependencies installed")
        root_carrier = home / "repos/tla-spec-dev"
        require(run("git", "rev-parse", "HEAD", cwd=root_carrier) == run("git", "rev-parse", "HEAD", cwd=distribution),
                "installed plugin matches this commit")
        require((root_carrier / ".git").exists() and (home / "bin/cli/skt").is_file(),
                "root plugin installed its wrapper")
        # Resolve this bundle's external skill references in the owning home
        # before creating a ticket. A child should inherit those exact checkouts.
        run(cli, "sync", "--skip-mcp", "--home", home)
        for dependency in ("deploy-helm", "tracing-observability"):
            require((home / "skills" / dependency / ".git").is_file(),
                    f"{dependency} available to child homes")
        run(cli, "home", "shims", "--home", home)
        cold = root / "cold/.skill-manager"
        cold.parent.mkdir()
        run(cli, "home", "clone", "--from", source_home, "--to", cold,
            "--cache", "uv-tools=lazy", "--cache", "skill-script=lazy")
        run(cli, "home", "verify", "--home", cold, "--against", source_home)
        for command in ("pytest", "py.test"):
            require("cli-shim:pip/pytest" in (cold / "bin/cli" / command).read_text(),
                    command + " offers the canonical rebuild")
    marker = root_checkout / "skill-manager-repo.toml"
    root_manifest = marker.read_bytes()
    run("bash", (root_carrier if full_install else PLUGIN) / "skills/git-issue-workflow/scripts/bootstrap-home.sh",
        "--root", project, "--source", source_home, "--cache", "skill-script=lazy", SKILL_MANAGER_CLI=str(cli))
    checkout = select(project)
    require((home / "home.runtime.json").is_file() and
            (checkout / marker.name).read_bytes() == root_manifest and
            not (checkout / marker.name).samefile(marker),
            "bootstrapped project owns its manifest and home descriptor")
    run(cli, "repo", "provision", REPO)
    run(cli, "home", "shims", "--home", home)
    if full_install:
        require((carrier / ".git").is_file() and (home / "bin/cli/skt").is_file() and
                run("git", "rev-parse", "HEAD", cwd=carrier) == run("git", "rev-parse", "HEAD", cwd=root_carrier),
                "project branched the installed root plugin and owns its wrapper")
    else:
        for skill in ("skt", "git-issue-workflow", "git-integration-repo"):
            shutil.copytree(PLUGIN / "skills" / skill, carrier / "skills" / skill,
                            ignore=shutil.ignore_patterns(".venv", ".git", "__pycache__", ".pytest_cache"))
        run("bash", PLUGIN / "skill-scripts/install-skt.sh", SKILL_DIR=str(carrier),
            SKILL_MANAGER_BIN_DIR=str(home / "bin/cli"), SKILL_MANAGER_CACHE_DIR=str(home / "cache"))
    skt = home / "bin/cli/skt"
    require(REPO in run(skt, "status"), "project status names installed mono-repo")
    if full_install:
        run(cli, "repo", "provision", "tla-spec-dev")
        run(skt, "moon", "run", "discovery:test", cwd=carrier)
        run(skt, "moon", "run", "discovery:test", cwd=carrier)
        engine_version = (carrier / "engine/skill-manager/version.txt").read_text().strip()
        jar = Path("engine/skill-manager/dist/skill-manager.jar")
        require(run(skt, "engine", "--version").splitlines()[0] == f"skill-manager {engine_version}",
                "installed skt runs the embedded CLI")
        digest = hashlib.sha256((carrier / jar).read_bytes()).digest()
    check_linked_sources(root, skt, run, require)
    run(skt, "moon", "run", "cli:build", cwd=checkout)
    output = Path("cli/build/hello-mono")
    first = show()
    require((checkout / output).is_file() and builds.read_text().splitlines() == ["built cli"], "one cold build")
    report = Path("controls/report/controls.txt")
    run(skt, "moon", "run", "controls:verify", cwd=checkout)
    require("passed" in (checkout / report).read_text(), "plugin eval grader controls passed through Moon")
    require(not run("git", "status", "--porcelain"), "project clean before ticket creation")
    run(skt, "ticket", "new", "MRC-7", "--base", "HEAD", "--cache", "skill-script=lazy")
    child = select(ticket)
    require((child / ".git").is_file() and not (child / output).exists(), "ticket has a clean linked checkout")
    require((home / "bin/cli/skt").is_file(), "ticket owns its skt wrapper")
    skt = home / "bin/cli/skt"
    if full_install:
        # Both repositories provision Moon. A warm link must resolve and
        # a deferred command must name an actual Moon artifact in this home.
        ledger = (home / "artifacts.lock.toml").read_text()
        for command in ("moon", "moonx"):
            shim = home / "bin/cli" / command
            require(shim.is_file() and os.access(shim, os.X_OK),
                    command + " resolves before provisioning")
            if not shim.is_symlink() and "skill-manager:cold-artifact" in shim.read_text():
                ids = re.findall(r'cli-shim:npm/[^/\s]+/@moonrepo/cli', shim.read_text())
                require(bool(ids) and all(f'id = "{key}"' in ledger for key in ids),
                        command + " offers a declared Moon rebuild")
        run(cli, "home", "verify", "--home", home, "--against", project / ".skill-manager")
    status = run(skt, "status", cwd=ticket)
    require(REPO in status, "ticket status lists the repository")
    require("skill-manager cache report" in status, "ticket status points to the disk measurement")
    disk = json.loads(run(home / "bin/cli/skill-manager", "cache", "report", "--home", home, "--json", cwd=ticket))
    totals = disk["home_totals"]
    require(Path(disk["home"]).resolve() == home.resolve()
            and all((type(totals[key]) is int and totals[key] >= 0)
                    if disk["instrument"]["measured"] else totals[key] is None
                    for key in ("private_bytes", "would_free_bytes")),
            "cache report measures the ticket or explicitly leaves unavailable bytes unknown")
    for agent in (".claude", ".codex", ".gemini"):
        link = ticket / agent / "skills/hello-mono-skill"
        require(link.resolve() == child / "skills/hello-mono-skill", f"{agent} loads the ticket member")
    if not (home / "pm/node/current/bin/node").is_file() and (node / "current/bin/node").is_file():
        shutil.copytree(node, home / "pm/node", symlinks=True, dirs_exist_ok=True)
    run(home / "bin/cli/skill-manager", "repo", "provision", REPO, cwd=ticket)
    if full_install:
        installed = home / "repos/tla-spec-dev"
        require(not (installed / jar).exists(), "new ticket has no pre-copied engine JAR")
        run(home / "bin/cli/skill-manager", "repo", "provision", "tla-spec-dev", cwd=ticket)
        require(run(skt, "engine", "--version", cwd=ticket).splitlines()[0] == f"skill-manager {engine_version}",
                "ticket executes matching CLI through skt")
        require(hashlib.sha256((installed / jar).read_bytes()).digest() == digest,
                "engine JAR matches the parent byte for byte")
        description = json.loads(run(home / "bin/cli/skill-manager", "repo", "env", "tla-spec-dev",
                                     "--dir", str(installed), "--json", cwd=ticket))
        events = Path(description["build"]["run_log"]).read_text().splitlines()
        event = next(e for e in map(json.loads, reversed(events)) if e["args"] == ["run", "engine-cli:build"])
        require(any(t["target"] == "engine-cli:build" and t["cache"] == "hit" for t in event["targets"]),
                "Moon restored the embedded CLI in the ticket")
    run(skt, "moon", "run", "cli:build", cwd=child)
    second = show()
    def build_result(build, expected):
        events = [json.loads(line) for line in Path(build["run_log"]).read_text().splitlines()]
        event = next(e for e in reversed(events) if e["args"] == ["run", "cli:build"])
        target, = [t for t in event["targets"] if t["target"] == "cli:build"]
        require(event["runner_version"] == "2.6.8" and event["door"] == "skt moon"
                and target["cache"] == expected and target["hash"], f"Moon 2.6.8 recorded {expected}")
        return target["hash"]

    original = build_result(first, "miss")
    manifest = Path(first["cache"]["store"]) / "manifests" / original[:2] / original[2:]
    require(manifest.is_file() and manifest.resolve().is_relative_to((root / "shared").resolve()),
            "Moon wrote the build manifest into the reported external store")
    require(build_result(second, "hit") == original, "ticket hit uses the cold build hash")
    require(first["cache"]["store"] == second["cache"]["store"] and first["run_log"] != second["run_log"],
            "distinct logs and one shared output store")
    require((child / output).read_bytes() == (checkout / output).read_bytes()
            and len(builds.read_text().splitlines()) == 1, "ticket restores output without rebuilding")
    require(not (child / report).exists(), "ticket starts without a grader report")
    run(skt, "moon", "run", "controls:verify", cwd=child)
    event = json.loads(Path(second["run_log"]).read_text().splitlines()[-1])
    require(any(t["target"] == "controls:verify" and t["cache"] == "hit" for t in event["targets"])
            and (child / report).read_bytes() == (checkout / report).read_bytes(),
            "ticket restores the plugin grader report from the Moon cache")
    run(skt, "moon", "run", "workflows:smoke", cwd=child)
    source = child / "cli/hello_mono/__init__.py"
    before = source.read_bytes()
    source.write_text(source.read_text() + "\n# changed in ticket\n")
    run(skt, "moon", "run", "cli:build", cwd=child)
    require(len(builds.read_text().splitlines()) == 2 and source.read_bytes() != (checkout / source.relative_to(child)).read_bytes(),
            "ticket input change rebuilds once and leaves parent unchanged")

    require(build_result(second, "miss") != original, "changed input has a new task hash")
    select(project)
    skt = home / "bin/cli/skt"
    def preview():
        text = run(skt, "ticket", "close", "MRC-7", "--dry-run", include_stderr=True)
        digest = re.search(r"--yes --plan ([^\s]+)", text)
        require(digest and "nothing was deleted" in text, "ticket close provides a reviewable plan")
        return digest.group(1), text

    dirty_plan, refusal = preview()
    require(source.read_bytes() != before and REPO in refusal, "dirty ticket retains edits during preview")
    source.write_bytes(before)
    if full_install:
        sync = run(cli, "home", "sync", "--from", ticket / ".skill-manager", "--to", home)
        require("reconciled" in sync and "0 conflicted" in sync, "ticket reconciles with the project")
    # The checkout and ticket are distinct deletion boundaries (R2J-27).
    exclude = Path(run("git", "rev-parse", "--path-format=absolute", "--git-path", "info/exclude", cwd=child))
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with exclude.open("a") as rules:
        rules.write("\n/scratch/\n")
    note = child / "scratch/notes.txt"
    note.parent.mkdir()
    note.write_bytes(b"ticket only")
    stale = run(skt, "ticket", "close", "MRC-7", "--yes", "--plan", dirty_plan, code=20)
    require("WTA-PLAN-CHANGED" in stale and note.read_bytes() == b"ticket only",
            "a stale confirmation cannot remove an ignored note")
    backup = root / "preserved-notes"
    shutil.copyfile(note, backup)
    require(backup.read_bytes() == note.read_bytes() and not backup.resolve().is_relative_to(ticket.resolve()),
            "verified backup outside ticket")
    note.unlink()
    note.parent.rmdir()  # Git still reports the empty ignored directory.
    home_plan, _ = preview()
    run(skt, "ticket", "close", "MRC-7", "--yes", "--plan", home_plan)
    require(ticket.exists() and not (ticket / ".skill-manager").exists(), "only the approved home was removed")
    checkout_plan, text = preview()
    require("feature/MRC-7" in text and checkout_plan != home_plan, "branch has a distinct reviewed plan")
    run(skt, "ticket", "close", "MRC-7", "--yes", "--plan", checkout_plan)
    require(not ticket.exists() and str(child) not in run("git", "worktree", "list", "--porcelain", cwd=checkout),
            "clean close removes ticket and linked registration")
    run("git", "show-ref", "--verify", "--quiet", "refs/heads/feature/MRC-7", code=1)
    require(backup.read_bytes() == b"ticket only", "verified notes survive full ticket removal")
    print("PASS announced ticket branch removed")
    require(marker.read_bytes() == root_manifest and not (root_checkout / output).exists(),
            "project and ticket builds left root sources and outputs alone")

    if full_install:
        run(cli, "home", "verify", "--home", home, "--against", source_home)
        # Use the operator as parent here. Only it has a warm uv environment.
        cheap = root / "readonly/.skill-manager"
        cheap.parent.mkdir()
        run(cli, "home", "clone", "--from", source_home, "--to", cheap, "--cache-profile", "cheap")
        run(cli, "home", "verify", "--home", cheap, "--against", source_home)
        require((cheap / "venvs").is_symlink() and (cheap / "venvs").samefile(source_home / "venvs"),
                "cheap clone links the operator tool cache and passes leak checks")

        check_sdk_migration(project, home, distribution, cli, run)

    # DEF-MRC53-003. Measure an installed home, including its CLI environments.
    # Only preview. A zero exit here cannot replace the ticket safety gate.
    started = time.monotonic()
    preview = json.loads(run(skt, "wta", "close-out", "--home", home))
    seconds = time.monotonic() - started
    require(preview["outcome"] == "announced" and preview["result"]["plan"]
            and str(home) in preview["result"]["delete"]["directories"]
            and skt.is_file() and (checkout / output).is_file(),
            "home preview announces deletion and preserves the installed project")
    print(f"home preview: {seconds:.3f}s, {sum(1 for _ in os.walk(home))} directories, full={full_install}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp).resolve(), Path(os.environ.get("MRC_SKILL_MANAGER_ROOT", PLUGIN / "engine/skill-manager")).resolve())
