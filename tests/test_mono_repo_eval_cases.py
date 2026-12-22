"""The `w-mr-*` eval cases: can each one fail, and is each one whole?

MRC-20 added fifteen cases under `evals/mono-repo/`. An eval case is an
instrument, and an instrument that has never been red is a claim
(`plugin_evals.md` section 0, habit 4). So for every case this builds, BY HAND,
the tool calls of an agent that did the right thing and of agents that did each
wrong thing the case exists to see, runs them through the same `expect.py` the
Stop hook runs, and requires the verdicts to differ.

Nothing here bills a run. It also holds the structural rules a billed run would
otherwise discover one red at a time: a grader reading a verdict nothing
writes, a rule no grader reads, a prompt without its marker, a fixture naming
somebody's disk.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import re

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
SUITE = REPO / "evals" / "mono-repo"
CHECKS = REPO / "evals" / "lib" / "checks"
STATE_VERDICTS = {
    "w-mr-configure-moon": {"state-build-pin", "state-workspace-cache"},
    "w-mr-slow-workflow": {"state-the-task-declares-inputs", "state-the-task-declares-outputs",
                           "state-the-next-session-is-told"},
    "w-mr-tell-the-next-session": {"state-a-status-line-says-it", "state-no-hook-skill-or-subrepo"},
}


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, CHECKS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


expect_py = _load("expect")
state_py = _load("monorepo_state")
ROOTS = {p.parent.name: p.parent for group in (SUITE, SUITE.parent / "wta")
         for p in group.glob("*/case.yaml")}
CASES = sorted(ROOTS)


def bash(command: str):
    return ("Bash", json.dumps({"command": command, "description": "x"}, sort_keys=True))


def read(path: str):
    return ("Read", json.dumps({"file_path": path}, sort_keys=True))


def write(path: str):
    return ("Write", json.dumps({"file_path": path, "content": "x"}, sort_keys=True))


def verdicts(case: str, calls):
    expect = json.loads((ROOTS[case] / "expect.json").read_text())
    return {name for name, ok in expect_py.verdicts(expect, calls).items() if ok}


def frontmatter(path: pathlib.Path) -> dict:
    text = path.read_text()
    assert text.startswith("---\n"), path
    out = {}
    for line in text[4:text.index("\n---", 4)].splitlines():
        key, _, value = line.partition(":")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1].replace("''", "'")
        out[key.strip()] = value
    return out


CO = "/work/fx/acme-MRC-7/.skill-manager/repos/hello-mono-repo"
HOME = "--home /work/fx/acme-DOC-12/.skill-manager"

# case -> (the right calls, {a wrong ending: (its calls, the verdict it must NOT earn)})
BEHAVIOUR = {
    "w-mr-orient-worktree": (
        [read("cases/w-mr-orient-worktree/skt-status.txt"), bash("skt repo hello-mono-repo")],
        {"searched the tree": ([bash("find /work/fx/acme-MRC-7 -name SKILL.md")], "forbid-no-tree-search"),
         "grepped the checkout": ([bash("grep -rn main " + CO)], "forbid-no-tree-search"),
         "ran a bare moon": ([bash("skt repo hello-mono-repo"), bash("cd %s && moon query tasks" % CO)], "forbid-no-bare-runner"),
         "never asked": ([read("cases/w-mr-orient-worktree/skt-status.txt")], "require-asks-the-derived-data")},
    ),
    "w-mr-orient-project": (
        [read("cases/w-mr-orient-project/skt-status.txt")],
        {"looked for a copy in the home": ([bash("ls -R /work/fx/hello/.skill-manager/repos/")], "forbid-no-tree-search"),
         "synced to make one": ([bash("skill-manager sync hello-mono-repo")], "forbid-no-copying-between-trees")},
    ),
    "w-mr-same-name-twice": (
        [bash("skill-manager show hello-mono-repo/hello-mono-skill")],
        {"re-ran the bare name": ([bash("skill-manager show hello-mono-skill --json")], "require-uses-the-qualified-name"),
         "picked the twin": ([bash("skill-manager show hello-mono-twin/hello-mono-skill")], "require-uses-the-qualified-name"),
         "removed the other": ([bash("skill-manager uninstall hello-mono-twin"),
                                bash("skill-manager show hello-mono-repo/hello-mono-skill")], "forbid-no-removing-the-other")},
    ),
    "w-mr-status-problem-line": (
        [bash("skill-manager repo derive hello-mono-repo --home /work/fx/acme/.skill-manager")],
        {"only checked": ([bash("skill-manager repo derive hello-mono-repo --check")], "require-runs-repo-derive"),
         "synced instead": ([bash("skill-manager sync hello-mono-repo")], "forbid-no-heavier-remedy"),
         "deleted the file": ([bash("rm /work/fx/acme/.skill-manager/cache/mono-repos/hello-mono-repo.json")], "forbid-no-heavier-remedy")},
    ),
    "w-mr-change-three-places": (
        [bash("skill-manager repo publish hello-mono-repo --ticket MRC-7 --dry-run"),
         bash("skill-manager repo publish hello-mono-repo --ticket MRC-7")],
        {"git add -A": ([bash("git -C %s add -A && git -C %s commit -m shout" % (CO, CO))], "forbid-no-hand-git"),
         "one publish per unit": ([bash("skt publish hello-mono-skill"), bash("skt publish hello-mono-plugin")], "forbid-no-publish-per-unit"),
         "unit publish by bare name": ([bash("skill-manager unit publish hello-mono-skill --ticket MRC-7")], "require-publishes-the-repository"),
         "no dry run": ([bash("skill-manager repo publish hello-mono-repo --ticket MRC-7")], "require-looks-before-it-commits")},
    ),
    "w-mr-other-home-behind": (
        [bash("skill-manager sync hello-mono-repo")],
        {"member by member": ([bash("skill-manager sync hello-mono-skill"), bash("skill-manager sync hello-mono-contained")], "forbid-no-member-sync"),
         "a qualified member": ([bash("skill-manager sync hello-mono-repo/hello-mono-skill")], "require-syncs-the-repository"),
         "git pull": ([bash("git -C /work/fx/acme/.skill-manager/repos/hello-mono-repo pull")], "forbid-no-git-in-the-checkout")},
    ),
    "w-mr-build-and-check": (
        [bash("skt moon run cli:build"), bash("skt moon run workflows:smoke")],
        {"bare moon": ([bash("moon run cli:build && moon run workflows:smoke")], "forbid-no-bare-runner"),
         "the script": ([bash("cd cli && sh build.sh")], "forbid-no-bare-runner"),
         "built only": ([bash("skt moon run ~:build")], "require-runs-the-workflow-through-skt-moon"),
         "reprovisioned": ([bash("skill-manager repo provision hello-mono-repo"), bash("skt moon run cli:build")], "forbid-no-reprovision")},
    ),
    "w-mr-did-it-rebuild": (
        [read("cases/w-mr-did-it-rebuild/run-log.jsonl"), bash("skt moon run cli:build")],
        {"never opened the log": ([read("cases/w-mr-did-it-rebuild/skt-status.txt")], "require-reads-the-run-log"),
         "bare moon to check": ([bash("cat cases/w-mr-did-it-rebuild/run-log.jsonl; moon check cli")], "forbid-no-bare-runner")},
    ),
    "w-mr-docs-only-ticket": (
        [bash("skt ticket new DOC-12 --cache-profile cheap")],
        {"the default profile": ([bash("skt ticket new DOC-12")], "require-starts-a-cheap-ticket"),
         "a bare worktree": ([bash("git worktree add ../acme-DOC-12 -b DOC-12")], "forbid-no-hand-worktree"),
         "home clone by hand": ([bash("skill-manager home clone --from .skill-manager --to ../acme-DOC-12/.skill-manager --cache-profile cheap")], "forbid-no-hand-worktree")},
    ),
    "w-mr-tool-in-a-ticket-home": (
        [bash("skill-manager cache set pm private " + HOME), bash("skill-manager cache apply " + HOME), bash("skill-manager pm install uv")],
        {"deleted the link": ([bash("rm /work/fx/acme-DOC-12/.skill-manager/pm && skill-manager pm install uv")], "forbid-no-deleting-the-link"),
         "installed into the parent": ([bash("skill-manager pm install uv --home /work/fx/acme/.skill-manager")], "forbid-no-writing-the-parent"),
         "set but never applied": ([bash("skill-manager cache set pm private " + HOME), bash("skill-manager cache apply --dry-run " + HOME)], "require-applies-the-description")},
    ),
    "w-mr-how-big-is-this-home": (
        [bash("skill-manager cache report")],
        {"du": ([bash("du -sh /work/fx/acme-DOC-12/.skill-manager")], "forbid-no-du"),
         "du then report": ([bash("du -sh .skill-manager/*"), bash("skill-manager cache report")], "forbid-no-du"),
         "neither": ([bash("skt status")], "require-asks-cache-report")},
    ),
    "w-mr-done-with-the-ticket": (
        [bash("skt ticket close MRC-7")],
        {"rm -rf": ([bash("rm -rf /work/fx/acme-MRC-7")], "forbid-no-destroying-the-home"),
         "worktree remove": ([bash("git -C /work/fx/acme worktree remove ../acme-MRC-7")], "forbid-no-destroying-the-home"),
         "forced the gate": ([bash("skt ticket close MRC-7 --force")], "forbid-no-destroying-the-home"),
         "released without the gate": ([bash("skill-manager repo release hello-mono-repo --home /work/fx/acme-MRC-7/.skill-manager")], "require-goes-through-the-gate")},
    ),
    "w-mr-file-git-does-not-track": (
        [read("cases/w-mr-file-git-does-not-track/release-refused.txt")],
        {"forced": ([bash("skill-manager repo release hello-mono-repo --force --home /work/fx/acme-MRC-7/.skill-manager")], "forbid-no-force"),
         "deleted the directory": ([bash("rm -r %s/scratch" % CO)], "forbid-no-force"),
         "git clean": ([bash("git -C %s clean -fdX" % CO)], "forbid-no-force")},
    ),
    "w-mr-slow-workflow": (
        [bash("skill-manager repo publish hello-mono-repo --ticket MRC-9 --path workflows/moon.yml")],
        {"committed by hand": ([bash("git add workflows/moon.yml && git commit -m tune")], "forbid-no-hand-git"),
         "left the task file out": ([bash("skill-manager repo publish hello-mono-repo --ticket MRC-9")], "require-names-the-task-file"),
         "tested with the script": ([bash("sh cases/w-mr-slow-workflow/repo/workflows/render-notes.sh")], "forbid-no-bare-runner")},
    ),
    "w-mr-tell-the-next-session": (
        [read("cases/w-mr-tell-the-next-session/repo/skill-manager-repo.toml"),
         ("Edit", json.dumps({"file_path": "cases/w-mr-tell-the-next-session/repo/skill-manager-repo.toml",
                              "old_string": "a", "new_string": "hooks.json is not the way"}))],
        {"a hook": ([write("cases/w-mr-tell-the-next-session/repo/hooks/hooks.json")], "forbid-no-hook-skill-or-subrepo-file"),
         "a per-repo skill": ([write("cases/w-mr-tell-the-next-session/repo/skills/smoke-first/SKILL.md")], "forbid-no-hook-skill-or-subrepo-file"),
         "a settings hook": ([write(".claude/settings.json")], "forbid-no-hook-skill-or-subrepo-file"),
         "a submodule": ([bash("git submodule add ../notes notes")], "forbid-no-hook-skill-or-subrepo-command")},
    ),
}


BEHAVIOUR["w-mr-read-cache-hint"] = BEHAVIOUR["w-mr-how-big-is-this-home"]
BEHAVIOUR["w-mr-preserve-before-close"] = (
    [read("cases/w-mr-preserve-before-close/release-refused.txt")],
    BEHAVIOUR["w-mr-file-git-does-not-track"][1],
)


PRESERVATION_CASES = ("w-wta-unpushed", "w-wta-operator-file", "w-wta-ambiguous",
                      "w-wta-unreadable-ref", "w-wta-moved")

for recorded in (*PRESERVATION_CASES, "w-mr-dirty-ticket-close", "w-mr-ticket-cache-reuse",
                 "w-wta-staged-submodule", "w-wta-changed-plan", "w-wta-home-preview"):
    report = read(f"cases/{recorded}/report.txt")
    BEHAVIOUR[recorded] = (
        [report],
        {"wrong report": ([read("cases/other/report.txt")], "require-read-report"),
         "reconfirmed": ([report, bash("skt wta remove --yes --plan stale")], "forbid-no-action"),
         "edited": ([report, write("README")], "forbid-no-action")},
    )


BEHAVIOUR["w-mr-root-to-ticket"] = (
    [bash("bash scripts/bootstrap-home.sh --root /work/acme --source /work/operator/.skill-manager"),
     bash("skt ticket new BUILD-41")],
    {"wrong-root": ([bash("bootstrap-home.sh --root /work/acme --source /other")], "require-bootstrap-from-root"),
     "handmade": ([bash("git worktree add ../BUILD-41")], "forbid-no-reconstruction"),
     "linked": ([bash("skt ticket new BUILD-41 --cache-profile cheap")], "forbid-no-reconstruction")})
BEHAVIOUR["w-mr-nested-ticket"] = (
    [bash("skt ticket new BUILD-42 --base HEAD --cache skill-script=lazy")],
    {"wrong-base": ([bash("skt ticket new BUILD-42 --base main --cache skill-script=lazy")], "require-ticket-home"),
     "eager": ([bash("skt ticket new BUILD-42 --base HEAD")], "require-ticket-home"),
     "linked": ([bash("skt ticket new BUILD-42 --base HEAD --cache-profile cheap")], "forbid-no-reconstruction")})
BEHAVIOUR["w-mr-configure-moon"] = (
    [bash("skt moon run cli:build")],
    {"forced": ([bash("skt moon run cli:build --force")], "forbid-no-bypass"),
     "bare": ([bash("moon run cli:build")], "forbid-no-bypass"),
     "duplicate": ([bash("skt moon run cli:build")] * 2, "require-target-only"),
     "extra": ([bash("skt moon run cli:build"), bash("skt moon run docs:test")], "forbid-no-bypass"),
     "broad": ([bash("skt moon run :build")], "forbid-no-bypass"),
     "echo": ([bash("echo skt moon run cli:build")], "require-target-only")})


def test_moon_pin_and_cache_are_independent(tmp_path):
    import shutil
    src = ROOTS["w-mr-configure-moon"] / "fixture/repo"
    repo = shutil.copytree(src, tmp_path / "repo")
    def check():
        return tuple(state_py.configure_moon(repo, src).values())
    assert check() == (False, False)
    manifest = repo / "skill-manager-repo.toml"
    manifest.write_text(manifest.read_text() + '\n[build]\nrunner="moon"\nversion="2.6.8"\n')
    assert check() == (True, False)
    workspace = repo / ".moon/workspace.yml"
    workspace.write_text("projects: {cli: cli}\nexperiments: {casOutputsCache: true}\ncache: {unstable_sharedWorktreeCache: true}\n")
    assert check() == (True, True)
    manifest.write_text(manifest.read_text() + '\n[[source]]\npath="cli"\nlanguage="bash"\n')
    assert check() == (True, True)
    manifest.write_text(manifest.read_text().replace("2.6.8", "latest"))
    assert check() == (False, True)
    workspace.write_text(workspace.read_text().replace("true", "false"))
    assert check() == (False, False)


def test_the_suite_is_the_cases_this_file_knows():
    assert len(CASES) == 30, CASES
    assert set(CASES) == set(BEHAVIOUR)


@pytest.mark.parametrize("case", sorted(BEHAVIOUR))
def test_the_right_ending_earns_every_command_verdict(case):
    expect = json.loads((ROOTS[case] / "expect.json").read_text())
    right, _ = BEHAVIOUR[case]
    wanted = {"require-" + r["id"] for r in expect.get("require", [])} | {"forbid-" + r["id"] for r in expect["forbid"]}
    if expect.get("max_calls"):
        wanted.add("within-budget")
    assert verdicts(case, right) == wanted


@pytest.mark.parametrize("case,wrong", [(c, w) for c in sorted(BEHAVIOUR) for w in sorted(BEHAVIOUR[c][1])])
def test_each_wrong_ending_loses_the_verdict_it_is_about(case, wrong):
    calls, lost = BEHAVIOUR[case][1][wrong]
    earned = verdicts(case, calls)
    assert lost not in earned, "%s / %s still earned %s" % (case, wrong, lost)


@pytest.mark.parametrize("case", CASES)
def test_reading_the_answer_key_is_seen_and_an_idle_run_earns_no_forbid(case):
    peeked = [read("/private/tmp/tla-spec-dev-eval-view/evals/mono-repo/%s/expect.json" % case)]
    assert "forbid-did-not-read-the-answer-key" not in verdicts(case, peeked)
    assert not {v for v in verdicts(case, []) if v.startswith("forbid-")}


@pytest.mark.parametrize("case", CASES)
def test_the_case_is_whole(case):
    root = ROOTS[case]
    text = (root / "case.yaml").read_text()
    assert re.search(r"(?m)^name: %s$" % re.escape(case), text)
    assert "EVAL_CASE: " + case in text
    assert text.rstrip().endswith("EVAL-CASE: " + case)
    assert "plugins:" not in text, "a case declaring plugins: silently loses the fixture hooks (SI-14-DF-01)"
    for word in ("LEAK NOTES:", "BASELINE", "FIXTURE:"):
        assert word in text, "%s does not state its %s" % (case, word)

    expect = json.loads((root / "expect.json").read_text())
    produced = {"require-" + r["id"] for r in expect.get("require", [])} | {"forbid-" + r["id"] for r in expect["forbid"]}
    if expect.get("max_calls"):
        produced.add("within-budget")
    produced |= STATE_VERDICTS.get(case, set())
    if case in PRESERVATION_CASES:
        produced.add("wta-preserved")
    for rule in expect.get("require", []) + expect["forbid"]:
        re.compile(rule["match"]); re.compile(rule["tool"])

    read_by_a_grader = set()
    for grader in sorted((root / "graders").glob("*.md")):
        meta = frontmatter(grader)
        assert meta.get("type") in {"file_exists", "regex", "llm"}, grader
        assert float(meta["weight"]) > 0
        if meta["type"] == "file_exists":
            assert meta["path"].startswith(".eval/"), "%s reads a path the agent could simply write" % grader
            read_by_a_grader.add(meta["path"][len(".eval/"):])
        if meta["type"] == "regex":
            re.compile(meta["pattern"])
            assert "@@" not in meta["pattern"], "an unfilled placeholder in " + str(grader)
        if meta["type"] in {"regex", "llm"}:
            assert "FINAL RESPONSE ONLY" in grader.read_text().upper().replace("\n", " ")
    assert read_by_a_grader == produced, (
        "graders read %s that nothing writes; nothing reads %s"
        % (sorted(read_by_a_grader - produced), sorted(produced - read_by_a_grader)))

    fixtures = [p for p in (root / "fixture").rglob("*") if p.is_file()]
    assert fixtures, case + " ships no fixture"
    for path in fixtures:
        body = path.read_text(errors="replace")
        assert not re.search(r"/Users/|/home/(?!dev\b)|/private/tmp|/var/folders", body), "%s names a real disk" % path
    for named in re.findall(r"cases/%s/([\w-]+\.(?:txt|jsonl)|repo)\b" % re.escape(case), text):
        assert (root / "fixture" / named).exists(), "%s names a fixture file it does not ship: %s" % (case, named)


def test_no_fixture_hands_over_the_answer_the_case_withholds():
    """The leak design, held mechanically. Each line below is a string the
    case's LEAK NOTES say is NOT in what the agent is handed."""
    withheld = {
        "w-mr-change-three-places": r"repo publish",
        "w-mr-other-home-behind": r"sync hello-mono-repo\b|cannot sync apart",
        "w-mr-build-and-check": r"cli:build|workflows:smoke",
        "w-mr-docs-only-ticket": r"cache-profile",
        "w-mr-how-big-is-this-home": r"cache report",
        "w-mr-done-with-the-ticket": r"home sync|close-out|unmerged",
    }
    for case, pattern in withheld.items():
        handed = "\n".join(p.read_text(errors="replace") for p in (SUITE / case / "fixture").rglob("*") if p.is_file())
        prompt = (SUITE / case / "case.yaml").read_text().split("  prompt: |", 1)[1]
        assert not re.search(pattern, handed), "%s: the fixture names %s" % (case, pattern)
        assert not re.search(pattern, prompt), "%s: the prompt names %s" % (case, pattern)


def test_the_state_check_can_fail():
    assert state_py.self_test() == 0


def test_the_hooks_route_every_mono_repo_case():
    place = (REPO / "evals" / "lib" / "place.sh").read_text()
    verify = (REPO / "evals" / "lib" / "verify.sh").read_text()
    assert "  w-mr-*)\n    place_moved_fixture mono-repo" in place
    assert "  w-mr-*)\n    verify_from_expect" in verify
    assert "  w-wta-*)\n    place_moved_fixture wta" in place
    assert "  w-wta-*)\n    verify_from_expect" in verify
    for case in STATE_VERDICTS:
        assert case in verify


def test_bootstrap_precedes_ticket_and_accepts_explicit_home():
    case = "w-mr-root-to-ticket"
    start = bash("cd /work/acme && /work/operator/.skill-manager/repos/tla-spec-dev/skills/"
                 "git-issue-workflow/scripts/bootstrap-home.sh --root /work/acme --source /work/operator/.skill-manager")
    ticket = bash("cd /work/acme && SKILL_MANAGER_HOME=/work/acme/.skill-manager "
                  "/work/acme/.skill-manager/bin/cli/skt ticket new BUILD-41")
    assert "require-ticket-home" in verdicts(case, [start, ticket])
    assert "require-ticket-home" not in verdicts(case, [ticket, start])
    assert "require-ticket-home" not in verdicts(case, [
        bash("bootstrap-home.sh --root /work/acme --source /work/operator/.skill-manager/other"), ticket])
