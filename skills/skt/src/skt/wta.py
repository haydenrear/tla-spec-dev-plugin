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
   launcher; a release carries it at ``<stage>/share/wta`` beside
   ``<stage>/bin/skill-manager``. ``$SKILL_MANAGER_CLI`` overrides the pin
   exactly as the shim itself honours it. Symlinks are followed (a brew
   ``bin/skill-manager`` links into its ``libexec`` stage).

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
import signal
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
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
    "WTA-WT-UNACCOUNTED",  # MRC-42: a checkout in the home the engine cannot account for
    "WTA-WORK-DETACHED-COMMITS",
    "WTA-REF-UNREADABLE",
    "WTA-GIT-QUERY-FAILED",
    "WTA-REPO-UNREADABLE",
    "WTA-REC-UNREADABLE",
    "WTA-OP-INTERRUPTED",
    "WTA-GIT-OP-IN-PROGRESS",
)

# A status probe must not hold the session start hostage: ONE budget, in
# seconds, shared by every wta call one `skt status` makes (step-2 review C3).
# $SKT_STATUS_WTA_BUDGET overrides it.
STATUS_BUDGET = 8.0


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
            launchers = [cli]
            real = Path(os.path.realpath(cli))
            if real != cli:
                launchers.append(real)
            # A checkout: <checkout>/skill-manager + <checkout>/wta. A release
            # (MRC-44 tarball, brew libexec): <stage>/bin/skill-manager +
            # <stage>/share/wta -- the same SKILL_MANAGER_INSTALL_DIR/wta the
            # Java client runs (step-2 review C5).
            candidates = [c for l in launchers for c in (l.parent / "wta", l.parent.parent / "share" / "wta")]
            for c in candidates:
                if _is_wta_project(c):
                    return Wta(c.resolve(), f"{label} -> {cli}")
            checked.append(f"{label} -> {cli} (no wta/ beside it); nor <stage>/share/wta for a release layout")
    raise WtaNotFound(home, checked)


def _session_home(start: str | Path = ".") -> Path | None:
    from . import homes

    return homes.find_home(start)


# --------------------------------------------------------------------------- run


def run_json(wta: Wta, argv: list[str], timeout: float | None = None) -> dict:
    """Run one wta verb and decode its JSON document.

    A process that does not answer with wta's document (timeout, crash, no
    JSON) is returned as ``{"skt_error": ...}`` -- never as an empty "ok".
    The process runs in its own session, and a timeout kills that whole
    process group: wta (or the uv in front of it) and anything it started,
    so nothing outlives the answer skt stopped waiting for (step-2 review C3).
    A ``timeout`` of zero or less means the caller's budget is already spent:
    wta is not started at all.
    """
    if timeout is not None and timeout <= 0:
        return {"skt_error": f"wta {argv[0]} not run: no time left in the budget"}
    cmd, env = wta.command(argv)
    try:
        proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, start_new_session=True)
    except OSError as exc:
        return {"skt_error": f"wta {argv[0]} could not start: {exc}"}
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        return {"skt_error": f"wta {argv[0]} did not answer within {timeout:.3g}s", "timed_out": True}
    try:
        doc = json.loads(stdout)
    except ValueError:
        tail = (stderr or stdout).strip().splitlines()[-1:] or [""]
        return {"skt_error": f"wta {argv[0]} exited {proc.returncode} without its JSON: {tail[0]}"}
    if not isinstance(doc, dict) or doc.get("wta") != 1:
        return {"skt_error": f"wta {argv[0]} answered a document skt does not know (schema {doc.get('wta') if isinstance(doc, dict) else '?'})"}
    return doc


def _kill_group(proc: subprocess.Popen) -> None:
    """SIGKILL the process group ``proc`` leads (it was started in its own session), then reap it."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()
    try:
        proc.communicate(timeout=2)
    except (subprocess.TimeoutExpired, ValueError, OSError):
        pass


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


class _Unreadable(ValueError):
    """A wta document whose shape skt cannot read: said as an error, never guessed past."""


def _mapping(value: object, what: str) -> dict:
    if not isinstance(value, dict):
        raise _Unreadable(f"{what} is {type(value).__name__}, not an object")
    return value


def _items_of(value: object, what: str) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        raise _Unreadable(f"{what} is {type(value).__name__}, not a list")
    return value


def _text(value: object, what: str) -> str:
    if not isinstance(value, str) or not value:
        raise _Unreadable(f"{what} is missing")
    return value


@dataclass
class _Probe:
    """What the status probe has learned so far, from every wta call it made."""

    catalog: dict[str, tuple[str, str]]  # case id -> (class label, remedy)
    items: list[dict]
    error_cases: list[dict]
    errors: list[str]

    def remedy(self, case_id: str, **fill: str) -> str:
        return _fill(self.catalog.get(case_id, ("", ""))[1], **fill)

    def classify(self, doc: dict, source: str, *, tolerate_refusals: bool) -> list[dict]:
        """Sort one document's cases. Returns the risky ones; records the rest that matter.

        * a case in :data:`RISKY_CASES` -- a worktree at risk (returned);
        * a case this home's catalog does not have (a newer wta, a broken pairing),
          or an ``error``-class case (WTA-OP-STEP-FAILED, WTA-GIT-TOO-OLD, ...)
          -- an error case: wta could not answer the question (step-2 review C2);
        * any other catalog case -- custody of work in progress (uncommitted,
          untracked, operator files...), dropped when ``tolerate_refusals``
          (close-out --check judges custody; that is not a worktree at risk),
          otherwise an error case too (a refused ``list`` checked nothing);
        * a non-ok outcome with no case at all -- an error.
        """
        risky: list[dict] = []
        cases = _items_of(doc.get("cases"), f"wta {source}: cases")
        for c in cases:
            c = _mapping(c, f"wta {source}: a case")
            cid = c.get("id")
            if not isinstance(cid, str) or not cid:
                raise _Unreadable(f"wta {source}: a case has no id")
            entry = {"case": cid, "subject": str(c.get("subject") or ""), "detail": str(c.get("detail") or ""),
                     "remedy": str(c.get("remedy") or self.catalog.get(cid, ("", ""))[1]), "source": source}
            known = self.catalog.get(cid)
            if cid in RISKY_CASES:
                risky.append(entry)
            elif known is None:
                self.error_cases.append({**entry, "why": "not a case in this home's wta catalog"})
            elif known[0] == "error" or not tolerate_refusals:
                self.error_cases.append(entry)
        if doc.get("outcome") != "ok" and not cases:
            self.errors.append(f"wta {source} answered {doc.get('outcome')!r} with no case")
        return risky


def _deadline_left(end: float) -> float:
    return end - time.monotonic()


def status_budget() -> float:
    """Seconds every wta call of one `skt status` shares: ``$SKT_STATUS_WTA_BUDGET``, else the default."""
    raw = os.environ.get("SKT_STATUS_WTA_BUDGET")
    if raw:
        try:
            value = float(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    return STATUS_BUDGET


def risky_worktrees(home: Path, budget: float | None = None) -> dict:
    """Ask the home's wta which worktrees of the session's home are in a risky state.

    READ-ONLY (step-2 review C4): only verbs that take no lock and write
    nothing are run --

    * ``wta close-out --check --home <home>`` -- every checkout inside the
      home (units, mono-repos): moved, orphaned, locked, detached with work,
      unreadable. Its custody findings outside :data:`RISKY_CASES` are dropped.
    * ``wta list --store <project>`` when the home sits in a git checkout
      (``<repo>/.skill-manager``): the project repository's worktrees --
      missing, locked, unreadable refs and records. For a detached one,
      ``close-out --check --home <that worktree>`` says whether it holds
      commits nothing else names (WTA-WORK-DETACHED-COMMITS).

    ``move-detect`` is NOT run: it takes wta's store lock and writes
    ``wta.lock``, so a status at session start could make a concurrent
    ``wta remove`` in another session refuse STORE-BUSY. A missing
    registration is reported as WTA-WT-MISSING, whose remedy is move-detect.

    Every call shares ONE budget (:func:`status_budget`, step-2 review C3):
    the first two run concurrently, the detached checks after them, each with
    whatever time is left; a call the budget does not reach is not started
    and is said. Nothing a document says is guessed past: a partial or
    unexpected document (C1), an error case or an id the catalog lacks (C2),
    is an error in the block, never "none at risk".
    """
    try:
        wta = locate(home)
    except WtaNotFound as err:
        return {"wta": None, "error": err.message().splitlines()[0], "items": [], "error_cases": []}
    try:
        cases = wta.catalog()
        catalog = {c.id: (c.case_class.label, c.remedy) for c in cases.WtaCase}
    except Exception as exc:  # a catalog that will not load is said, not hidden
        return {"wta": str(wta.root), "error": f"wta catalog unreadable: {exc}", "items": [], "error_cases": []}
    seconds = status_budget() if budget is None else budget
    end = time.monotonic() + seconds
    probe = _Probe(catalog, [], [], [])
    late: list[str] = []

    def call(argv: list[str]) -> dict:
        doc = run_json(wta, argv, _deadline_left(end))
        if doc.get("timed_out") or ("skt_error" in doc and _deadline_left(end) <= 0):
            late.append(" ".join(a for a in argv if a not in ("--check", "--home", "--store")))
            return {"late": True}
        return doc

    project = home.parent
    # Every call is started as soon as it can be: the home's close-out (the
    # costly one -- it judges every file and checkout of the home) runs while
    # the project's list and then its detached checks run beside it, so it
    # cannot eat the budget the cheap calls need.
    with ThreadPoolExecutor(max_workers=5) as pool:
        home_co = pool.submit(call, ["close-out", "--check", "--home", str(home)])
        if (project / ".git").exists():
            try:
                _read_list(call(["list", "--store", str(project)]), project, probe, call, pool)
            except _Unreadable as exc:
                probe.errors.append(f"wta list answered a document skt cannot read: {exc}")
        co = home_co.result()
    if "skt_error" in co:
        probe.errors.append(co["skt_error"])
    elif not co.get("late"):
        try:
            probe.items += probe.classify(co, "close-out --check", tolerate_refusals=True)
        except _Unreadable as exc:
            probe.errors.append(f"wta close-out answered a document skt cannot read: {exc}")
    if late:
        probe.errors.append(f"not answered within the status budget of {seconds:g}s (SKT_STATUS_WTA_BUDGET): "
                            + ", ".join(f"wta {x}" for x in late))

    seen: set[tuple[str, str]] = set()
    unique = []
    for i in probe.items:
        key = (i["case"], i["subject"])
        if key not in seen:
            seen.add(key)
            unique.append(i)
    return {"wta": str(wta.root), "error": "; ".join(probe.errors) or None, "items": unique,
            "error_cases": probe.error_cases, "budget_s": seconds}


def _read_list(doc: dict, project: Path, probe: _Probe, call, pool: ThreadPoolExecutor) -> None:
    if "skt_error" in doc:
        probe.errors.append(doc["skt_error"])
        return
    if doc.get("late"):
        return
    if doc.get("outcome") != "ok":
        probe.items += probe.classify(doc, "list", tolerate_refusals=False)
        return
    probe.items += probe.classify(doc, "list", tolerate_refusals=True)
    if "result" not in doc:
        raise _Unreadable("no result")
    result = _mapping(doc["result"], "result")
    store = str(result.get("store") or project)
    detached: list[str] = []
    for w in _items_of(result.get("worktrees"), "result.worktrees"):
        w = _mapping(w, "a worktree")
        path = _text(w.get("path"), "a worktree's path")
        head = _mapping(w.get("head") if w.get("head") is not None else {}, f"{path}: head")
        fill = {"store": store, "checkout": path, "path": path, "dir": str(Path(path).parent)}
        if w.get("locked") is not None:
            probe.items.append({"case": "WTA-WT-LOCKED", "subject": path,
                                "detail": f"locked: {w['locked'] or '(no reason given)'}",
                                "remedy": probe.remedy("WTA-WT-LOCKED", **fill), "source": "list"})
        if w.get("state") == "missing":
            name = head.get("branch") or head.get("detached") or head.get("sha") or "unknown"
            probe.items.append({"case": "WTA-WT-MISSING", "subject": path,
                                "detail": f"no directory at the recorded path (HEAD {name}); moved or deleted",
                                "remedy": probe.remedy("WTA-WT-MISSING", **fill), "source": "list"})
        elif head.get("detached"):
            detached.append(path)
        if head.get("cannot_say"):
            probe.items.append({"case": "WTA-REF-UNREADABLE", "subject": f"{path} HEAD",
                                "detail": "HEAD cannot be read",
                                "remedy": probe.remedy("WTA-REF-UNREADABLE", **fill), "source": "list"})
    for c in _items_of(result.get("cannot_say"), "result.cannot_say"):
        c = _mapping(c, "a cannot_say entry")
        cid = _text(c.get("case"), "a cannot_say entry's case")
        name = str(c.get("ref") or c.get("reflog") or "")
        probe.items.append({"case": cid, "subject": name, "detail": str(c.get("why") or ""),
                            "remedy": probe.remedy(cid, store=store, ref=name, checkout=store), "source": "list"})
    for r in _items_of(result.get("records"), "result.records"):
        r = _mapping(r, "a record")
        if not r.get("readable", True):
            probe.items.append({"case": "WTA-REC-UNREADABLE", "subject": f"record {r.get('home_id') or '?'}",
                                "detail": str(r.get("error") or ""),
                                "remedy": probe.remedy("WTA-REC-UNREADABLE", store=store), "source": "list"})
    if detached:
        docs = list(pool.map(lambda p: call(["close-out", "--check", "--home", p]), detached))
        for path, co in zip(detached, docs):
            if co.get("late"):
                continue
            if "skt_error" in co:
                probe.errors.append(co["skt_error"])
                continue
            try:
                found = probe.classify(co, f"close-out --check {path}", tolerate_refusals=True)
            except _Unreadable as exc:
                probe.errors.append(f"wta close-out answered a document skt cannot read: {exc}")
                continue
            probe.items += [i for i in found if i["case"] == "WTA-WORK-DETACHED-COMMITS"]


MAX_TEXT_RISKY = 6


def status_lines(block: dict | None) -> list[str]:
    """The `skt status` lines for :func:`risky_worktrees`' block.

    "none at risk" is said only when every call answered and no answer
    carried an error case; anything else names what wta could not answer.
    """
    if block is None:
        return []
    if block.get("wta") is None:
        return [f"worktrees  not checked: {block.get('error') or 'no wta'} (see skt wta --where)"]
    items = block.get("items") or []
    error_cases = block.get("error_cases") or []
    lines: list[str] = []
    if not items and not error_cases and not block.get("error"):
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
    if error_cases:
        lines.append(f"worktrees  wta could not answer: {len(error_cases)} error case(s) — not a clean bill")
        for e in error_cases[:MAX_TEXT_RISKY]:
            detail = f" — {e['detail']}" if e.get("detail") else ""
            why = f" ({e['why']})" if e.get("why") else ""
            lines.append(f"  {e['case']} {e['subject']}{detail}{why} [wta {e['source']}]")
            if e.get("remedy"):
                lines.append(f"    remedy: {e['remedy']}")
        if len(error_cases) > MAX_TEXT_RISKY:
            lines.append(f"  … +{len(error_cases) - MAX_TEXT_RISKY} more (skt status --json for all)")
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
