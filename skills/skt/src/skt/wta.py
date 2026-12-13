"""`skt wta`: the agent's front door to the worktree engine (MRC-33).

`wta` is the uv project at ``wta/`` in the skill-manager repository, shipped
with skill-manager and pinned to its version (epic monorepo-cache,
``definitions.worktree_engine``). skt does not carry a copy of it, of its
checks, or of its case catalog: every answer here comes from the wta that
belongs to the session's home.

LOCATING WTA FOR A HOME (first hit wins; documented in
``references/worktree-engine.md``):

1. ``$SKT_WTA`` -- a wta project directory (the one holding ``pyproject.toml``
   and ``src/wta``). The explicit override, for operators and tests.
2. The home's pinned skill-manager CLI. ``<home>/bin/cli/skill-manager`` is a
   generated shim that pins one build (``cli="${SKILL_MANAGER_CLI:-<path>}"``);
   that build's checkout carries ``wta/`` beside the ``skill-manager``
   launcher. ``$SKILL_MANAGER_CLI`` overrides the pin exactly as the shim
   itself honours it. Symlinks are followed.

There is deliberately no ``PATH`` fallback: a ``wta`` from some other
skill-manager version would judge this home with another catalog, which is
the downgrade-that-looks-like-success the CLI pin exists to remove.

EXIT CODES. ``skt wta <verb>`` returns wta's own code unchanged: 0 ok
(warnings included), 20 refused, 21 error (wta/catalog/cases.yaml
``classes:``). skt's own failures are distinct from those and from WtError's
3/4/7: 22 -- no wta could be located for the home; 2 -- ``skt wta explain``
was given an id that is not a catalog case.

Stdlib only, like the rest of skt.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

WTA_NOT_FOUND_EXIT = 22
UNKNOWN_CASE_EXIT = 2
CATALOG_PAGE = "docs/wta-cases.md"

# The cataloged risky states `skt status` surfaces for the session's home:
# moved, missing, locked, orphaned, detached with work, and the engine's
# "cannot say" cases. Custody of ordinary edits (uncommitted, untracked,
# operator files) is NOT here: that is work in progress, not a worktree at risk.
RISKY_CASES = (
    "WTA-WT-MOVED",
    "WTA-WT-MISSING",
    "WTA-WT-LOCKED",
    "WTA-WT-ORPHANED",
    "WTA-WORK-DETACHED-COMMITS",
    "WTA-REF-UNREADABLE",
    "WTA-GIT-QUERY-FAILED",
    "WTA-REPO-UNREADABLE",
    "WTA-REC-UNREADABLE",
    "WTA-OP-INTERRUPTED",
    "WTA-GIT-OP-IN-PROGRESS",
)

# A status probe must not hold the session start hostage.
STATUS_TIMEOUT = 15


class WtaNotFound(RuntimeError):
    def __init__(self, home: Path | None, checked: list[str]):
        self.home = home
        self.checked = checked
        super().__init__(self.message())

    def message(self) -> str:
        where = str(self.home) if self.home else "(no skill-manager home found)"
        lines = [f"skt wta: no wta found for the home {where}"]
        lines += [f"  checked: {c}" for c in self.checked]
        lines.append(
            "fix:   point SKT_WTA at a skill-manager checkout's wta/ directory "
            "(export SKT_WTA=<skill-manager>/wta), or re-pin the home's CLI to a "
            "build that ships wta with `skill-manager home shims --home <home>`"
        )
        return "\n".join(lines)


@dataclass(frozen=True)
class Wta:
    """One located wta project, and how it was found."""

    root: Path
    found_by: str

    @property
    def src(self) -> Path:
        return self.root / "src"

    def version(self) -> str | None:
        try:
            return tomllib.loads((self.root / "pyproject.toml").read_text())["project"]["version"]
        except (OSError, KeyError, tomllib.TOMLDecodeError):
            return None

    def _has_dependencies(self) -> bool:
        try:
            doc = tomllib.loads((self.root / "pyproject.toml").read_text())
        except (OSError, tomllib.TOMLDecodeError):
            return True
        return bool(doc.get("project", {}).get("dependencies"))

    def command(self, argv: list[str]) -> tuple[list[str], dict[str, str]]:
        """The process that runs ``wta <argv>`` and its environment.

        wta declares no runtime dependencies, so it runs straight from its
        source tree on skt's own interpreter -- no venv is created inside the
        skill-manager checkout. Should it grow some, uv runs it in its project.
        """
        env = dict(os.environ)
        if self._has_dependencies():
            return ["uv", "run", "--quiet", "--project", str(self.root), "wta", *argv], env
        env["PYTHONPATH"] = os.pathsep.join(
            [str(self.src), *([env["PYTHONPATH"]] if env.get("PYTHONPATH") else [])]
        )
        return [sys.executable, "-m", "wta", *argv], env

    def catalog(self) -> ModuleType:
        """wta's generated case module (``src/wta/cases.py``), loaded from this wta.

        Loaded from its file, not imported as ``wta.cases``, so skt reads the
        catalog of THIS home's wta even if another wta is importable.
        """
        path = (self.src / "wta" / "cases.py").resolve()
        cached = _CATALOGS.get(path)
        if cached is not None:
            return cached
        name = f"_skt_wta_cases_{len(_CATALOGS)}"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise FileNotFoundError(path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # enum machinery looks the module up by name
        spec.loader.exec_module(module)
        _CATALOGS[path] = module
        return module


_CATALOGS: dict[Path, ModuleType] = {}


def _is_wta_project(path: Path) -> bool:
    return (path / "pyproject.toml").is_file() and (path / "src" / "wta" / "cli.py").is_file()


_PIN = re.compile(r'^\s*cli="\$\{SKILL_MANAGER_CLI:-(?P<path>[^}]+)\}"\s*$', re.MULTILINE)


def pinned_cli(home: Path) -> Path | None:
    """The skill-manager launcher a home's CLI shim pins, or None."""
    override = os.environ.get("SKILL_MANAGER_CLI")
    if override:
        return Path(override)
    shim = home / "bin" / "cli" / "skill-manager"
    try:
        text = shim.read_text()
    except OSError:
        return None
    m = _PIN.search(text)
    return Path(m.group("path")) if m else None


def locate(home: Path | None) -> Wta:
    """The wta that belongs to ``home``; raises :class:`WtaNotFound` naming what was checked."""
    checked: list[str] = []
    env = os.environ.get("SKT_WTA")
    if env:
        root = Path(env).expanduser()
        if _is_wta_project(root):
            return Wta(root.resolve(), "$SKT_WTA")
        # Named explicitly, so it is not silently passed over for the pin.
        raise WtaNotFound(home, [f"$SKT_WTA={env} (no pyproject.toml + src/wta/cli.py there)"])
    else:
        checked.append("$SKT_WTA (unset)")
    if home is not None:
        cli = pinned_cli(home)
        label = "$SKILL_MANAGER_CLI" if os.environ.get("SKILL_MANAGER_CLI") else f"{home}/bin/cli/skill-manager pin"
        if cli is None:
            checked.append(f"{home}/bin/cli/skill-manager (no CLI pin in it)")
        else:
            candidates = [cli.parent / "wta"]
            real = Path(os.path.realpath(cli))
            if real != cli:
                candidates.append(real.parent / "wta")
            for c in candidates:
                if _is_wta_project(c):
                    return Wta(c.resolve(), f"{label} -> {cli}")
            checked.append(f"{label} -> {cli} (no wta/ beside it)")
    raise WtaNotFound(home, checked)


def _session_home(start: str | Path = ".") -> Path | None:
    from . import homes

    return homes.find_home(start)


# --------------------------------------------------------------------------- run


def run_json(wta: Wta, argv: list[str], timeout: float | None = None) -> dict:
    """Run one wta verb and decode its JSON document.

    A process that does not answer with wta's document (timeout, crash, no
    JSON) is returned as ``{"skt_error": ...}`` -- never as an empty "ok".
    """
    cmd, env = wta.command(argv)
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"skt_error": f"wta {argv[0]} did not answer within {timeout}s"}
    except OSError as exc:
        return {"skt_error": f"wta {argv[0]} could not start: {exc}"}
    try:
        doc = json.loads(proc.stdout)
    except ValueError:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or [""]
        return {"skt_error": f"wta {argv[0]} exited {proc.returncode} without its JSON: {tail[0]}"}
    if not isinstance(doc, dict) or doc.get("wta") != 1:
        return {"skt_error": f"wta {argv[0]} answered a document skt does not know (schema {doc.get('wta') if isinstance(doc, dict) else '?'})"}
    return doc


def passthrough(argv: list[str], start: str | Path = ".") -> int:
    """``skt wta <verb> ...``: run the home's wta with stdio inherited; its exit code is ours."""
    home = _session_home(start)
    try:
        wta = locate(home)
    except WtaNotFound as err:
        print(err.message(), file=sys.stderr)
        return WTA_NOT_FOUND_EXIT
    cmd, env = wta.command(argv)
    try:
        return subprocess.run(cmd, env=env).returncode
    except OSError as exc:
        print(f"skt wta: could not start {cmd[0]}: {exc}", file=sys.stderr)
        return WTA_NOT_FOUND_EXIT


# --------------------------------------------------------------------------- explain


def _normalize_case_id(text: str) -> str:
    t = text.strip().upper().replace("_", "-")
    return t if t.startswith("WTA-") else f"WTA-{t}"


def case_entry(wta: Wta, case_id: str) -> dict | None:
    """One catalog entry, read from the wta's generated catalog module."""
    cases = wta.catalog()
    want = _normalize_case_id(case_id)
    for case in cases.WtaCase:
        if case.id == want:
            return {
                "id": case.id,
                "class": case.case_class.label,
                "exit_code": case.case_class.exit_code,
                "severity": case.severity.label,
                "title": case.title,
                "trigger": case.trigger,
                "invariant": case.invariant,
                "effect": case.effect,
                "remedy": case.remedy,
                "operations": list(case.operations),
                "seeded_by": list(case.seeded_by),
            }
    return None


def _close_matches(wta: Wta, case_id: str) -> list[str]:
    import difflib

    ids = [c.id for c in wta.catalog().WtaCase]
    want = _normalize_case_id(case_id)
    hits = [i for i in ids if want[4:] and want[4:] in i]
    return hits or difflib.get_close_matches(want, ids, n=5, cutoff=0.5)


def render_entry(entry: dict) -> str:
    width = 10
    rows = [
        ("id", entry["id"]),
        ("title", entry["title"]),
        ("class", f"{entry['class']} (exit {entry['exit_code']})"),
        ("severity", entry["severity"]),
        ("invariant", entry["invariant"]),
        ("trigger", entry["trigger"]),
        ("effect", entry["effect"]),
        ("remedy", entry["remedy"]),
        ("operations", ", ".join(entry["operations"])),
    ]
    out = [f"{k:<{width}} {v}" for k, v in rows]
    out.append(f"{'catalog':<{width}} {CATALOG_PAGE} in skill-manager (generated from wta/catalog/cases.yaml)")
    return "\n".join(out)


def explain(case_id: str, as_json: bool = False, start: str | Path = ".") -> int:
    home = _session_home(start)
    try:
        wta = locate(home)
    except WtaNotFound as err:
        print(err.message(), file=sys.stderr)
        return WTA_NOT_FOUND_EXIT
    entry = case_entry(wta, case_id)
    if entry is None:
        near = _close_matches(wta, case_id)
        print(f"skt wta explain: {case_id!r} is not a case in {wta.root}/catalog/cases.yaml", file=sys.stderr)
        if near:
            print(f"  did you mean: {', '.join(near)}", file=sys.stderr)
        print(f"  every case: {CATALOG_PAGE} in skill-manager", file=sys.stderr)
        return UNKNOWN_CASE_EXIT
    print(json.dumps(entry, indent=2) if as_json else render_entry(entry))
    return 0


# --------------------------------------------------------------------------- status


def _fill(text: str, **values: str) -> str:
    for k, v in values.items():
        if v:
            text = text.replace(f"<{k}>", v)
    return text


def _from_findings(doc: dict, source: str) -> list[dict]:
    return [
        {"case": c["id"], "subject": c.get("subject", ""), "detail": c.get("detail", ""),
         "remedy": c.get("remedy", ""), "source": source}
        for c in doc.get("cases", [])
        if c.get("id") in RISKY_CASES
    ]


def risky_worktrees(home: Path, timeout: float = STATUS_TIMEOUT) -> dict:
    """Ask the home's wta which worktrees of the session's home are in a risky state.

    Read-only questions only:

    * ``wta close-out --check --home <home>`` -- every checkout inside the
      home (units, mono-repos): moved, orphaned, locked, detached with work,
      unreadable. Its custody findings outside :data:`RISKY_CASES` are dropped.
    * ``wta list --store <project>`` when the home sits in a git checkout
      (``<repo>/.skill-manager``): the project repository's worktrees --
      missing, locked, unreadable refs and records. For a detached one,
      ``close-out --check --home <that worktree>`` says whether it holds
      commits nothing else names (WTA-WORK-DETACHED-COMMITS). For missing
      ones, ``move-detect`` searches the recorded parent directories and says
      which moved (WTA-WT-MOVED) -- this is the one call that takes wta's
      store lock, and only runs when a registration is missing.
    """
    try:
        wta = locate(home)
    except WtaNotFound as err:
        return {"wta": None, "error": err.message().splitlines()[0], "items": []}
    try:
        cases = wta.catalog()
        remedy_of = {c.id: c.remedy for c in cases.WtaCase}
    except Exception as exc:  # a catalog that will not load is said, not hidden
        return {"wta": str(wta.root), "error": f"wta catalog unreadable: {exc}", "items": []}
    items: list[dict] = []
    errors: list[str] = []

    doc = run_json(wta, ["close-out", "--check", "--home", str(home)], timeout)
    if "skt_error" in doc:
        errors.append(doc["skt_error"])
    else:
        items += _from_findings(doc, "close-out --check")

    project = home.parent
    if (project / ".git").exists():
        doc = run_json(wta, ["list", "--store", str(project)], timeout)
        if "skt_error" in doc:
            errors.append(doc["skt_error"])
        elif doc.get("outcome") != "ok":
            items += _from_findings(doc, "list")
        else:
            store = doc["result"].get("store", str(project))
            missing: list[dict] = []
            for w in doc["result"].get("worktrees", []):
                path = w.get("path") or ""
                fill = {"store": store, "checkout": path, "path": path}
                if w.get("locked") is not None:
                    items.append({"case": "WTA-WT-LOCKED", "subject": path,
                                  "detail": f"locked: {w['locked'] or '(no reason given)'}",
                                  "remedy": _fill(remedy_of.get("WTA-WT-LOCKED", ""), **fill), "source": "list"})
                if w.get("state") == "missing":
                    missing.append(w)
                elif (w.get("head") or {}).get("detached") and path:
                    co = run_json(wta, ["close-out", "--check", "--home", path], timeout)
                    if "skt_error" in co:
                        errors.append(co["skt_error"])
                    else:
                        items += [i for i in _from_findings(co, "close-out --check")
                                  if i["case"] == "WTA-WORK-DETACHED-COMMITS"]
                if (w.get("head") or {}).get("cannot_say"):
                    items.append({"case": "WTA-REF-UNREADABLE", "subject": f"{path} HEAD",
                                  "detail": "HEAD cannot be read",
                                  "remedy": _fill(remedy_of.get("WTA-REF-UNREADABLE", ""), **fill), "source": "list"})
            for c in doc["result"].get("cannot_say", []):
                name = c.get("ref") or c.get("reflog") or ""
                items.append({"case": c["case"], "subject": name, "detail": c.get("why", ""),
                              "remedy": _fill(remedy_of.get(c["case"], ""), store=store, ref=name, checkout=store),
                              "source": "list"})
            for r in doc["result"].get("records", []):
                if not r.get("readable", True):
                    items.append({"case": "WTA-REC-UNREADABLE", "subject": f"record {r.get('home_id')}",
                                  "detail": r.get("error") or "", "remedy": _fill(remedy_of.get("WTA-REC-UNREADABLE", ""), store=store),
                                  "source": "list"})
            if missing:
                search = sorted({str(Path(w["path"]).parent) for w in missing if w.get("path")})
                argv = ["move-detect", "--store", store]
                for s in search:
                    argv += ["--search", s]
                md = run_json(wta, argv, timeout)
                if "skt_error" in md:
                    errors.append(md["skt_error"])
                    entries = [{"recorded": w["path"], "state": "missing", "case": "WTA-WT-MISSING"} for w in missing]
                else:
                    entries = md.get("result", {}).get("registrations", [])
                    items += _from_findings(md, "move-detect")
                for e in entries:
                    case = e.get("case") or "WTA-WT-MISSING"
                    subject = e.get("recorded", "")
                    detail = f"found at {e['found_at']}" if e.get("found_at") else f"HEAD {e.get('head') or 'unknown'}"
                    items.append({"case": case, "subject": subject, "detail": detail,
                                  "remedy": _fill(remedy_of.get(case, ""), store=store, checkout=subject,
                                                  path=subject, dir=str(Path(subject).parent),
                                                  **{"new-path": e.get("found_at") or ""}),
                                  "source": "move-detect"})
    seen: set[tuple[str, str]] = set()
    unique = []
    for i in items:
        key = (i["case"], i["subject"])
        if key not in seen:
            seen.add(key)
            unique.append(i)
    return {"wta": str(wta.root), "error": "; ".join(errors) or None, "items": unique}


MAX_TEXT_RISKY = 6


def status_lines(block: dict | None) -> list[str]:
    """The `skt status` lines for :func:`risky_worktrees`' block."""
    if block is None:
        return []
    if block.get("wta") is None:
        return [f"worktrees  not checked: {block.get('error') or 'no wta'} (see skt wta --where)"]
    items = block.get("items") or []
    lines: list[str] = []
    if not items and not block.get("error"):
        return ["worktrees  none at risk (wta)"]
    if items:
        lines.append(f"worktrees  {len(items)} at risk (wta) — explain any with: skt wta explain <case>")
    for i in items[:MAX_TEXT_RISKY]:
        detail = f" — {i['detail']}" if i.get("detail") else ""
        lines.append(f"  {i['case']} {i['subject']}{detail}")
        if i.get("remedy"):
            lines.append(f"    remedy: {i['remedy']}")
    if len(items) > MAX_TEXT_RISKY:
        lines.append(f"  … +{len(items) - MAX_TEXT_RISKY} more (skt status --json for all)")
    if block.get("error"):
        lines.append(f"worktrees  wta could not answer: {block['error']}")
    return lines


# --------------------------------------------------------------------------- cli


HELP = """\
usage: skt wta <verb> [args...]          run the home's wta (exit code is wta's)
       skt wta explain <case> [--json]   print one catalog entry
       skt wta --where                   which wta this home uses, and why

The worktree engine. Every wta outcome is one JSON document:
  {"wta":1,"verb","outcome","exit_code","cases":[{"id","class","severity",
   "title","subject","detail","remedy"}],"result"}
Exit codes: 0 ok, 20 refused, 21 error (wta's, unchanged); 22 no wta found
for this home; 2 explain was given an id that is not a case.

wta verbs: list, add, remove, release, prune, move-detect, close-out, manifest
(`skt wta <verb> --help` prints wta's own usage as JSON).

Every case, with meaning and remedy: docs/wta-cases.md in skill-manager.
How skt finds wta: skills/skt/references/worktree-engine.md.
"""


def main(argv: list[str], start: str | Path = ".") -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        sys.stdout.write(HELP)
        return 0
    if argv[0] == "--where":
        home = _session_home(start)
        try:
            wta = locate(home)
        except WtaNotFound as err:
            print(err.message(), file=sys.stderr)
            return WTA_NOT_FOUND_EXIT
        print(f"wta        {wta.root}")
        print(f"version    {wta.version() or 'unknown'}")
        print(f"found by   {wta.found_by}")
        print(f"home       {home}")
        return 0
    if argv[0] == "explain":
        rest = argv[1:]
        as_json = "--json" in rest
        ids = [a for a in rest if a != "--json"]
        usage = "usage: skt wta explain <case> [--json]   e.g. skt wta explain WTA-WT-LOCKED"
        if ids in (["-h"], ["--help"]):
            print(usage)
            return 0
        if len(ids) != 1:
            print(usage, file=sys.stderr)
            return UNKNOWN_CASE_EXIT
        return explain(ids[0], as_json=as_json, start=start)
    return passthrough(argv, start=start)
