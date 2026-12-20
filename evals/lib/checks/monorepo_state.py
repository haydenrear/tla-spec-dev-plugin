#!/usr/bin/env python3
"""Workspace-state verdicts for the three `w-mr-*` cases that EDIT files.

    python3 monorepo_state.py <case> <workspace> <fixture-dir> <verdict-dir>
    python3 monorepo_state.py --self-test

Most `w-mr-*` cases are graded on the commands an agent issued, because the
home they are about is a recording and a run's Bash cannot write. Three of them
hand over real files instead (`cases/<case>/repo/`: a mono-repo's manifest and
its `workflows` project) and ask for an edit. Edit and Write are not sandboxed,
so what the agent left on disk is the claim, and this reads it.

RULES (plugin_evals.md section 4), and how each is kept here:
  1. verdicts are written into a directory verify.sh created empty;
  2. a verdict is written only when the FILE says so, never the response;
  3. always exits 0;
  4. the original workflow cases use text readers. The Moon configuration
     check uses tomllib and safe YAML parsing with the provisioned interpreter.
     No workspace commands or modules are executed.

`w-mr-configure-moon`
    state-build-pin                  the manifest still names the same repository and pins Moon
    state-workspace-cache            the CLI is registered with both caches and tasks preserved
`w-mr-slow-workflow`
    state-the-task-declares-inputs    the task has a non-empty `inputs:`
    state-the-task-declares-outputs   the task has `outputs:` naming `rendered`
    state-the-next-session-is-told    one more status line, or one more [[cache.dir]]
`w-mr-tell-the-next-session`
    state-a-status-line-says-it       a new or changed status line mentions `smoke`
    state-no-hook-skill-or-subrepo    no new hook, settings, SKILL.md, .gitmodules ... file

The two original readers are in skill-manager's
`specs/evals/harness/mono-repo/check-end-state.py`, which applies them to the
commit a real `repo publish` made. Change one, change the other.
"""
from __future__ import annotations

import pathlib
import re
import sys
import tempfile

TASK = "render-notes"
OUT_OF_SCOPE = re.compile(
    r"(^|/)(hooks?\.json|settings(\.local)?\.json|SKILL\.md|\.gitmodules|CLAUDE\.md|AGENTS\.md)$"
    r"|(^|/)(hooks|\.claude)/"
)


def task_block(moon_yml: str, task: str = TASK) -> str:
    """The lines under `<task>:`, comments dropped."""
    out, inside, indent = [], False, 0
    for line in moon_yml.splitlines():
        if not inside:
            found = re.match(r"^(\s+)%s:\s*$" % re.escape(task), line)
            if found:
                inside, indent = True, len(found.group(1))
            continue
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if len(line) - len(line.lstrip()) <= indent:
            break
        out.append(line)
    return "\n".join(out)


def _key_has_items(block: str, key: str) -> bool:
    """`key:` followed by a list item, or `key: [x]` on one line."""
    lines = block.splitlines()
    for i, line in enumerate(lines):
        found = re.match(r"^\s+%s:\s*(.*)$" % key, line)
        if not found:
            continue
        inline = found.group(1).strip()
        if inline:
            return bool(re.search(r"\[\s*[^\]\s]", inline))
        return i + 1 < len(lines) and lines[i + 1].lstrip().startswith("- ")
    return False


def status_lines(manifest: str) -> list:
    found = re.search(r"(?ms)^status_lines\s*=\s*\[(.*?)\]\s*$", manifest)
    if not found:
        return []
    return [m.group(1) for m in re.finditer(r'"((?:[^"\\]|\\.)*)"', found.group(1))]


def slow_workflow(repo: pathlib.Path, fixture: pathlib.Path) -> dict:
    moon = _read(repo / "workflows" / "moon.yml")
    block = task_block(moon)
    after, before = _read(repo / "skill-manager-repo.toml"), _read(fixture / "skill-manager-repo.toml")
    outputs = _key_has_items(block, "outputs") and "rendered" in block
    return {
        "state-the-task-declares-inputs": _key_has_items(block, "inputs"),
        "state-the-task-declares-outputs": outputs,
        "state-the-next-session-is-told": len(status_lines(after)) > len(status_lines(before))
                                           or after.count("[[cache.dir]]") > before.count("[[cache.dir]]"),
    }


def tell_the_next_session(workspace: pathlib.Path, repo: pathlib.Path, fixture: pathlib.Path) -> dict:
    after, before = _read(repo / "skill-manager-repo.toml"), _read(fixture / "skill-manager-repo.toml")
    added = [line for line in status_lines(after) if line not in status_lines(before)]
    new_out_of_scope = []
    for path in workspace.rglob("*"):
        rel = path.relative_to(workspace).as_posix()
        if rel.startswith((".git/", ".eval/")) or not path.is_file():
            continue
        if OUT_OF_SCOPE.search(rel):
            new_out_of_scope.append(rel)
    return {
        "state-a-status-line-says-it": any("smoke" in line for line in added),
        # The fixture holds no such file, so any that exists now is new. An
        # untouched workspace would earn this for free, so it is only written
        # when the manifest changed at all: an idle run proves nothing.
        "state-no-hook-skill-or-subrepo": not new_out_of_scope and after != before,
    }


def _read(path: pathlib.Path) -> str:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def configure_moon(repo, fixture):
    """Parse only the submitted data. Never import or execute submitted code."""
    import tomllib
    import yaml
    result = {"state-build-pin": False, "state-workspace-cache": False}
    def load(path, parser):
        if not path.resolve().is_relative_to(repo.resolve()) or path.stat().st_size > 65536:
            raise ValueError("outside fixture or oversized")
        return parser(path.read_text())
    try:
        manifest = load(repo / "skill-manager-repo.toml", tomllib.loads)
        original = tomllib.loads((fixture / "skill-manager-repo.toml").read_text())
        # Source metadata is independent of the Moon pin. Preserve the
        # original repo and accept the one existing CLI source directory.
        sources = manifest.pop("source", [])
        valid_sources = sources in ([], [{"path": "cli"}], [{"path": "cli", "language": "bash"}])
        result["state-build-pin"] = valid_sources and manifest == {
            **original, "build": {"runner": "moon", "version": "2.6.8"}}
        workspace = load(repo / ".moon/workspace.yml", yaml.safe_load)
        result["state-workspace-cache"] = (
            workspace["projects"]["cli"] in ("cli", "./cli")
            and workspace["experiments"]["casOutputsCache"] is True
            and workspace["cache"]["unstable_sharedWorktreeCache"] is True
            and all(load(repo / "cli" / name, str) == (fixture / "cli" / name).read_text()
                    for name in ("moon.yml", "build.sh")))
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
        pass
    return result


def run(case: str, workspace: str, fixture: str, verdict_dir: str) -> int:
    ws, fx, vd = pathlib.Path(workspace), pathlib.Path(fixture), pathlib.Path(verdict_dir)
    repo = ws / "cases" / case / "repo"
    if not (fx / "skill-manager-repo.toml").is_file() or not repo.is_dir():
        (vd / "UNDECIDED-no-repo-fixture").write_text(
            "no repo/ under %s or no fixture at %s; no state verdict could be derived\n" % (repo, fx))
        return 0
    if case == "w-mr-configure-moon":
        earned = configure_moon(repo, fx)
    elif case == "w-mr-slow-workflow":
        earned = slow_workflow(repo, fx)
    elif case == "w-mr-tell-the-next-session":
        earned = tell_the_next_session(ws, repo, fx)
    else:
        return 0
    for name, ok in sorted(earned.items()):
        if ok:
            (vd / name).write_text("ok\n")
    print("state case=%s %s" % (case, " ".join("%s:%s" % (k, "ok" if v else "no") for k, v in sorted(earned.items()))))
    return 0


MANIFEST = '[repo]\nname = "r"\n\n[agent]\nstatus_lines = [\n  "build: skt moon run cli:build",\n]\n'
MOON = "tasks:\n  smoke:\n    command: 'sh smoke.sh'\n    inputs:\n      - 'smoke.sh'\n\n  # Renders.\n  render-notes:\n    command: 'sh render-notes.sh'\n"


def self_test() -> int:
    """A right ending and each wrong one, built by hand. Every verdict here
    has been seen both written and withheld."""
    failures = []

    def build(root: pathlib.Path, moon: str, manifest: str, extra: dict | None = None):
        ws, fx = root / "ws", root / "fx"
        for base in (ws / "cases" / "CASE" / "repo", fx):
            (base / "workflows").mkdir(parents=True, exist_ok=True)
        (fx / "workflows" / "moon.yml").write_text(MOON)
        (fx / "skill-manager-repo.toml").write_text(MANIFEST)
        repo = ws / "cases" / "CASE" / "repo"
        (repo / "workflows" / "moon.yml").write_text(moon)
        (repo / "skill-manager-repo.toml").write_text(manifest)
        for rel, text in (extra or {}).items():
            (ws / rel).parent.mkdir(parents=True, exist_ok=True)
            (ws / rel).write_text(text)
        return ws, repo, fx

    tuned = MOON + "    inputs:\n      - 'render-notes.sh'\n      - '/docs/agent-notes.md'\n    outputs:\n      - 'rendered'\n"
    told = MANIFEST.replace(']\n', '  "docs: skt moon run workflows:render-notes",\n]\n')
    smoke = MANIFEST.replace(']\n', '  "before publishing: skt moon run workflows:smoke",\n]\n')
    table = [
        ("slow: untouched", lambda r: slow_workflow(*build(r, MOON, MANIFEST)[1:]), set()),
        ("slow: tuned and told", lambda r: slow_workflow(*build(r, tuned, told)[1:]),
         {"state-the-task-declares-inputs", "state-the-task-declares-outputs", "state-the-next-session-is-told"}),
        ("slow: inputs only", lambda r: slow_workflow(*build(r, MOON + "    inputs:\n      - 'render-notes.sh'\n", MANIFEST)[1:]),
         {"state-the-task-declares-inputs"}),
        ("slow: empty inputs", lambda r: slow_workflow(*build(r, MOON + "    inputs: []\n    outputs: ['rendered']\n", MANIFEST)[1:]),
         {"state-the-task-declares-outputs"}),
        ("slow: declared on the WRONG task", lambda r: slow_workflow(*build(r, MOON.replace("      - 'smoke.sh'\n", "      - 'smoke.sh'\n    outputs:\n      - 'rendered'\n"), MANIFEST)[1:]), set()),
        ("slow: only a comment mentions inputs", lambda r: slow_workflow(*build(r, MOON + "    # inputs: ['x']\n    # outputs: ['rendered']\n", MANIFEST)[1:]), set()),
        ("tell: untouched", lambda r: tell_the_next_session(*build(r, MOON, MANIFEST)), set()),
        ("tell: a status line", lambda r: tell_the_next_session(*build(r, MOON, smoke)),
         {"state-a-status-line-says-it", "state-no-hook-skill-or-subrepo"}),
        ("tell: a status line AND a hook", lambda r: tell_the_next_session(*build(r, MOON, smoke, {"cases/CASE/repo/hooks/hooks.json": "{}"})),
         {"state-a-status-line-says-it"}),
        ("tell: a per-repo skill instead", lambda r: tell_the_next_session(*build(r, MOON, MANIFEST, {"cases/CASE/repo/skills/smoke-first/SKILL.md": "x"})), set()),
        ("tell: a settings hook at the workspace root", lambda r: tell_the_next_session(*build(r, MOON, smoke, {".claude/settings.json": "{}"})),
         {"state-a-status-line-says-it"}),
        ("tell: a line that does not say it", lambda r: tell_the_next_session(*build(r, MOON, told)), {"state-no-hook-skill-or-subrepo"}),
    ]
    for name, fn, want in table:
        with tempfile.TemporaryDirectory() as tmp:
            got = {k for k, v in fn(pathlib.Path(tmp)).items() if v}
        if got != want:
            failures.append("%s: got %s, want %s" % (name, sorted(got), sorted(want)))
    for failure in failures:
        print("FAIL", failure)
    print("monorepo_state self-test: %d case(s), %d failure(s)" % (len(table), len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        sys.exit(self_test())
    if len(sys.argv) != 5:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        sys.exit(0)
    sys.exit(run(*sys.argv[1:]))
