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

EXIT CODES. ``skt wta <verb>`` reads wta's answer exactly as ``skt status``
does (:func:`decode_answer`, MRC-48 R2C-C1) and, when it is a complete
document for the verb run, prints it unchanged and returns its code: 0 ok
(warnings included), 20 refused, 21 error (wta/catalog/cases.yaml
``classes:``). When wta gives no outcome at all -- none located, it would not
start, timed out, crashed, printed something that is not its document, or
answered one that is incomplete or contradicts its catalog -- skt names one
of the CLIENT CASES (``SKM-WTA-*``, :data:`CLIENT_CASES`), class error, exit
21: the same ids and exit code skill-manager's Java client uses (MRC-46,
R2B-C11). Their remedies are skt's own: the catalog's ``skt`` remedy where
the home's wta carries per-client remedies (MRC-47), else this module's
table -- never the Java client's (R2C-C6). 2 -- a usage error of skt's own:
``skt wta explain`` was given an id that is neither a catalog case nor a
client case, or ``SKT_STATUS_WTA_BUDGET`` is not a finite number of seconds
greater than zero (R2C-C4).

Stdlib only, like the rest of skt.
"""

from __future__ import annotations

import importlib.util
import json
import math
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

UNKNOWN_CASE_EXIT = 2
CATALOG_PAGE = "docs/wta-cases.md"

# The client cases (MRC-46, R2B-C11; DEF-MRC43-002): what skt says when wta
# gave no outcome. Class error, exit 21 -- the ids and code skill-manager's
# WtaClientFailure uses, and the catalog's `client:` section (MRC-45) carries.
# This table is the text for a wta whose catalog predates that section;
# :func:`client_case` prefers the catalog's.
CLIENT_EXIT = 21
CLIENT_CASES: dict[str, tuple[str, str]] = {
    "SKM-WTA-UNAVAILABLE": (
        "no wta could be found or started for this home",
        "Point SKT_WTA at a skill-manager checkout's wta/ directory (export SKT_WTA=<skill-manager>/wta), or "
        "re-pin the home's CLI to a build that ships wta (`skill-manager home shims --home <home>`). Then re-run."),
    "SKM-WTA-TIMEOUT": (
        "wta did not answer in time; it and every process it started were killed",
        "Re-run. If it times out again, run the same command yourself (`skt wta <verb> ...`) to see where it "
        "stops; for `skt status`, raise SKT_STATUS_WTA_BUDGET."),
    "SKM-WTA-CRASHED": (
        "wta exited without its answer",
        "Read wta's stderr (quoted in the detail), fix what it reports, then re-run. If it is a wta defect, "
        "report it with that output."),
    "SKM-WTA-NOT-JSON": (
        "wta exited but its stdout is not exactly one JSON document",
        "Something other than wta answered, or wrote to wta's stdout. Check which wta runs (`skt wta --where`, "
        "SKT_WTA), then re-run."),
    "SKM-WTA-DISAGREES": (
        "wta's answer contradicts its own catalog (schema, outcome, exit code or a missing field)",
        "wta and the catalog skt read are from different builds. Re-pin the home's CLI "
        "(`skill-manager home shims --home <home>`) so its own wta runs, then re-run."),
    "SKM-WTA-UNKNOWN-CASE": (
        "wta reported a case this home's catalog does not have",
        "wta is newer than the catalog skt read. Act on the case's own remedy (wta's, shown with it), then "
        "re-pin the home's CLI (`skill-manager home shims --home <home>`) so the two match."),
}

# The status filter (MRC-46, R2B-C1/C2/C5). NOT an allow-list of risky ids --
# that dropped every case it did not name. Instead, a case is shown unless the
# catalog itself says it is harmless:
#   * every case of an outcome that is not ok is shown;
#   * every case whose area is WORK, WT, REPO, REF or REC is shown;
#   * an id the catalog lacks is shown (SKM-WTA-UNKNOWN-CASE);
#   * of the rest, only a warning or adopted case whose severity is
#     confusing or refuses-valid-use -- the engine completed and nothing is at
#     risk -- is dropped.
SHOWN_AREAS = ("WORK", "WT", "REPO", "REF", "REC")
HARMLESS_CLASSES = ("warning", "adopted")
HARMLESS_SEVERITIES = ("confusing", "refuses-valid-use")

# A status probe must not hold the session start hostage: ONE budget, in
# seconds, shared by every wta call one `skt status` makes (step-2 review C3).
# $SKT_STATUS_WTA_BUDGET overrides it.
STATUS_BUDGET = 8.0
USAGE_EXIT = 2

# The outcomes a wta document may carry, and the exit code each fixes
# (wta/catalog/cases.yaml `classes:`: a refusal stops as refused/20, an error
# as error/21, anything else completes ok/0).
OUTCOME_EXIT = {"ok": 0, "refused": 20, "error": 21}

# Cases status reports as an advisory line, never as a risk: the engine says
# what it did NOT judge (MRC-47: `close-out --check --fast` skips the shared
# cache). A class labelled "advisory" in the catalog is treated the same way.
ADVISORY_CASES = ("WTA-CACHE-NOT-JUDGED",)
ADVISORY_CLASS = "advisory"


class WtaUsageError(ValueError):
    """A usage error of skt's own (exit 2): an override it cannot use, named."""


class WtaNotFound(RuntimeError):
    def __init__(self, home: Path | None, checked: list[str]):
        self.home = home
        self.checked = checked
        super().__init__(self.message())

    case = "SKM-WTA-UNAVAILABLE"

    def message(self) -> str:
        where = str(self.home) if self.home else "(no skill-manager home found)"
        lines = [f"SKM-WTA-UNAVAILABLE: skt wta: no wta found for the home {where}"]
        lines += [f"  checked: {c}" for c in self.checked]
        lines.append(f"  remedy: {CLIENT_CASES['SKM-WTA-UNAVAILABLE'][1]}")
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


def catalog_client_cases(module: ModuleType) -> dict[str, dict] | None:
    """The catalog's client cases (its ``client:`` section, MRC-45), or None for a wta without one.

    Read by shape, not by one generated name: any enum in the module whose
    members carry an ``SKM-WTA-`` id, or a mapping keyed by such ids. Each entry
    is ``{"title", "remedy", "exit_code", "trigger"}``; ``remedy`` is SKT's
    (:func:`_skt_remedy`) or empty, and an empty remedy means skt's own table.
    """
    import enum as _enum

    found: dict[str, dict] = {}
    for value in list(vars(module).values()):
        members: list = []
        if isinstance(value, type) and issubclass(value, _enum.Enum):
            members = list(value)
        elif isinstance(value, dict):
            members = [{"id": k, **v} if isinstance(v, dict) else v
                       for k, v in value.items() if isinstance(k, str) and k.startswith("SKM-WTA-")]
        for m in members:
            def attr(name, default=None, m=m):
                return m.get(name, default) if isinstance(m, dict) else getattr(m, name, default)

            cid = attr("id")
            if not isinstance(cid, str) or not cid.startswith("SKM-WTA-"):
                continue
            klass = attr("case_class")
            code = attr("exit_code", getattr(klass, "exit_code", None))
            found[cid] = {"title": attr("title", ""), "remedy": _skt_remedy(attr), "exit_code": code,
                          "trigger": attr("trigger", "") or ""}
    return found or None


def _skt_remedy(attr) -> str:
    """The client case's remedy written for skt, or "" when the catalog has none (R2C-C6).

    MRC-47's catalog gives each client case a per-client remedy,
    ``remedy: {java: ..., skt: ...}`` (skt's names SKT_WTA, Java's
    SKILL_MANAGER_WTA); it is read as a mapping under ``remedy`` or
    ``remedies``, or as a ``remedy_skt`` / ``skt_remedy`` attribute. A catalog
    with ONE remedy string predates that: its text is the Java client's, so it
    is not used -- skt says its own (:data:`CLIENT_CASES`).
    """
    for name in ("remedy", "remedies"):
        value = attr(name)
        if isinstance(value, dict) and isinstance(value.get("skt"), str):
            return value["skt"]
    for name in ("remedy_skt", "skt_remedy"):
        value = attr(name)
        if isinstance(value, str) and value:
            return value
    return ""


def client_case(case_id: str, detail: str, subject: str = "", source: str = "",
                catalog: dict[str, dict] | None = None) -> dict:
    """One client case as a status entry: id, subject, detail, remedy (the catalog's when it has one)."""
    title, remedy = CLIENT_CASES[case_id]
    if catalog and case_id in catalog:
        title = catalog[case_id].get("title") or title
        remedy = catalog[case_id].get("remedy") or remedy
    return {"case": case_id, "subject": subject, "detail": detail, "remedy": remedy, "source": source,
            "title": title, "exit_code": CLIENT_EXIT}


def _failure(case_id: str, message: str, **extra) -> dict:
    return {"skt_error": message, "client_case": case_id, **extra}


def _expected_verbs(argv: list[str]) -> set[str]:
    """The ``verb`` a document answering ``wta <argv>`` may carry.

    wta names the verb it parsed: the first argument that is not an option. A
    command that starts with an option (``--pretty close-out ...``) is named
    ``wta`` until its verb is parsed, so a usage refusal there says ``wta``.
    """
    words = [a for a in argv if not a.startswith("-")]
    if argv and not argv[0].startswith("-"):
        return {argv[0]}
    return {"wta", *words[:1]}


def _is_int(value: object) -> bool:
    return type(value) is int  # not bool, not 1.0


def document_problem(doc: object, argv: list[str], returncode: int | None,
                     outcomes: dict[str, int] | None = None) -> str | None:
    """Why ``doc`` is not a complete wta answer to ``wta <argv>``, or None when it is.

    The one check both ``skt status`` and ``skt wta <verb>`` apply (MRC-48, R2C-C1/C2/C5):
    ``wta`` is the integer 1; ``verb`` is the verb run; ``outcome`` is one of the
    catalog's outcomes; ``exit_code`` is an integer, the one that outcome fixes, and
    the process's own; ``cases`` is a list of objects each with an ``id`` and a
    ``class``; ``result`` is an object. A non-ok outcome names at least one case.
    """
    outcomes = outcomes or OUTCOME_EXIT
    if not isinstance(doc, dict):
        return f"the answer is a JSON {type(doc).__name__}, not an object"
    schema = doc.get("wta")
    if not _is_int(schema) or schema != 1:
        return f"schema {schema!r} is not the integer 1 skt reads"
    verb = doc.get("verb")
    expected = _expected_verbs(argv)
    if not isinstance(verb, str) or verb not in expected:
        return f"it answers verb {verb!r}, not the verb run ({' or '.join(sorted(expected))})"
    outcome = doc.get("outcome")
    if outcome not in outcomes:
        return f"outcome {outcome!r} is not one of {', '.join(outcomes)}"
    code = doc.get("exit_code")
    if not _is_int(code):
        return f"exit_code {code!r} is not an integer"
    if code != outcomes[outcome]:
        return f"outcome {outcome!r} with exit_code {code}; the catalog fixes {outcomes[outcome]}"
    if returncode is not None and returncode != code:
        return f"the document says exit_code {code} but wta exited {returncode}"
    cases = doc.get("cases")
    if not isinstance(cases, list):
        return "cases is missing" if "cases" not in doc else f"cases is {type(cases).__name__}, not a list"
    for i, c in enumerate(cases):
        if not isinstance(c, dict):
            return f"case {i} is {type(c).__name__}, not an object"
        for field in ("id", "class"):
            if not isinstance(c.get(field), str) or not c.get(field):
                return f"case {i} has no {field}"
    if outcome != "ok" and not cases:
        return f"outcome {outcome!r} names no case"
    result = doc.get("result")
    if not isinstance(result, dict):
        return "result is missing" if "result" not in doc else f"result is {type(result).__name__}, not an object"
    return None


class _DuplicateKey(Exception):
    pass


def _reject_duplicates(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise _DuplicateKey(k)
        out[k] = v
    return out


def _text_of(data: bytes | str | None) -> str:
    """wta's output as text: undecodable bytes are replaced, never fatal (R2C-C3)."""
    if data is None:
        return ""
    return data if isinstance(data, str) else data.decode("utf-8", errors="replace")


def decode_answer(stdout: bytes | str | None, stderr: bytes | str | None, returncode: int,
                  argv: list[str]) -> dict:
    """wta's answer to ``wta <argv>``: the document, or a ``_failure`` naming its client case.

    * no JSON on stdout -- SKM-WTA-CRASHED when wta exited non-zero, else
      SKM-WTA-NOT-JSON; anything after the one document is not one document;
    * a duplicated key, or a document :func:`document_problem` rejects --
      SKM-WTA-DISAGREES.
    """
    verb = argv[0] if argv else "?"
    out, err = _text_of(stdout), _text_of(stderr)
    try:
        json.loads(out)
    except ValueError:
        tail = (err or out).strip().splitlines()[-1:] or [""]
        cid = "SKM-WTA-CRASHED" if returncode != 0 else "SKM-WTA-NOT-JSON"
        return _failure(cid, f"wta {verb} exited {returncode} without its JSON: {tail[0][:300]}")
    try:
        doc = json.loads(out, object_pairs_hook=_reject_duplicates)
    except _DuplicateKey as dup:
        return _failure("SKM-WTA-DISAGREES", f"wta {verb} answered a document with a duplicate key {dup.args[0]!r}")
    problem = document_problem(doc, argv, returncode)
    if problem:
        return _failure("SKM-WTA-DISAGREES", f"wta {verb}: {problem}")
    return doc


def run_json(wta: Wta, argv: list[str], timeout: float | None = None) -> dict:
    """Run one wta verb and decode its JSON document.

    A process that does not answer with a complete wta document is returned as
    ``{"skt_error": <what happened>, "client_case": <SKM-WTA id>}`` -- never as
    an empty "ok" (MRC-46, R2B-C11; MRC-48):

    * could not start -- SKM-WTA-UNAVAILABLE;
    * timed out (or the budget was spent before it could start) -- SKM-WTA-TIMEOUT;
    * everything else :func:`decode_answer` says.

    Both pipes are read as bytes and decoded with ``errors="replace"``: a
    non-UTF-8 byte on stderr never loses a valid document (R2C-C3).

    The process runs in its own session, and a timeout kills that whole
    process group: wta (or the uv in front of it) and anything it started,
    so nothing outlives the answer skt stopped waiting for (step-2 review C3).
    skt then stops waiting at once -- a child that left the group and still
    holds a pipe does not stretch the budget (R2C-C7). A ``timeout`` of zero or
    less means the caller's budget is already spent: wta is not started at all.
    """
    verb = argv[0] if argv else "?"
    if timeout is not None and timeout <= 0:
        return _failure("SKM-WTA-TIMEOUT", f"wta {verb} not run: no time left in the budget", timed_out=True)
    cmd, env = wta.command(argv)
    try:
        proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True)
    except OSError as exc:
        return _failure("SKM-WTA-UNAVAILABLE", f"wta {verb} could not start: {exc}")
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        return _failure("SKM-WTA-TIMEOUT", f"wta {verb} did not answer within {timeout:.3g}s", timed_out=True)
    return decode_answer(stdout, stderr, proc.returncode, argv)


def _kill_group(proc: subprocess.Popen) -> None:
    """SIGKILL the process group ``proc`` leads (it was started in its own session), then reap it.

    The pipes are closed, not drained: a process that left the group can hold
    them open for as long as it lives, and skt has stopped waiting (R2C-C7).
    """
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            proc.kill()
        except OSError:
            pass
    for pipe in (proc.stdout, proc.stderr):
        try:
            if pipe is not None:
                pipe.close()
        except OSError:
            pass
    try:
        proc.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass


def _client_catalog(wta: Wta) -> dict[str, dict] | None:
    try:
        return catalog_client_cases(wta.catalog())
    except Exception:  # noqa: BLE001 -- the text falls back to skt's own table
        return None


def _say_client_case(case_id: str, detail: str, catalog: dict[str, dict] | None) -> None:
    entry = client_case(case_id, detail, catalog=catalog)
    print(f"{case_id}: skt wta: {entry['title']}", file=sys.stderr)
    if detail:
        print(f"  detail: {detail}", file=sys.stderr)
    print(f"  remedy: {entry['remedy']}", file=sys.stderr)


def passthrough(argv: list[str], start: str | Path = ".") -> int:
    """``skt wta <verb> ...``: run the home's wta and answer with what it answered -- if it did.

    wta's stderr is passed through as it is written. Its stdout is read and
    checked exactly as ``skt status`` checks it (:func:`decode_answer`, R2C-C1):
    a complete document for the verb run is printed unchanged and its
    ``exit_code`` is ours (a refusal keeps 20 and its case); anything else is
    its SKM-WTA client case on stderr, with skt's remedy, exit 21.
    """
    home = _session_home(start)
    try:
        wta = locate(home)
    except WtaNotFound as err:
        print(err.message(), file=sys.stderr)
        return CLIENT_EXIT
    cmd, env = wta.command(argv)
    try:
        proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE)
    except OSError as exc:
        _say_client_case("SKM-WTA-UNAVAILABLE", f"could not start {cmd[0]}: {exc}", _client_catalog(wta))
        return CLIENT_EXIT
    try:
        stdout, _ = proc.communicate()
    except KeyboardInterrupt:
        proc.kill()
        proc.wait()
        raise
    doc = decode_answer(stdout, None, proc.returncode, argv)
    if "skt_error" in doc:
        _say_client_case(doc["client_case"], doc["skt_error"], _client_catalog(wta))
        return CLIENT_EXIT
    sys.stdout.write(_text_of(stdout))
    sys.stdout.flush()
    return doc["exit_code"]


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


def client_entry(wta: Wta | None, case_id: str) -> dict | None:
    """One client case (``SKM-WTA-*``) as ``explain`` prints it, with skt's remedy."""
    want = case_id.strip().upper().replace("_", "-")
    if want not in CLIENT_CASES:
        return None
    catalog = _client_catalog(wta) if wta is not None else None
    entry = client_case(want, "", catalog=catalog)
    trigger = (catalog or {}).get(want, {}).get("trigger") or ""
    return {"id": want, "class": "error", "exit_code": CLIENT_EXIT, "title": entry["title"],
            "trigger": trigger or "skt ran wta and it gave no outcome it could trust",
            "remedy": entry["remedy"], "client": "skt"}


def render_client_entry(entry: dict) -> str:
    width = 10
    rows = [("id", entry["id"]), ("title", entry["title"]),
            ("class", f"{entry['class']} (exit {entry['exit_code']}) -- a client case: wta gave no outcome skt trusts"),
            ("trigger", entry["trigger"]), ("remedy", entry["remedy"])]
    out = [f"{k:<{width}} {v}" for k, v in rows]
    out.append(f"{'catalog':<{width}} {CATALOG_PAGE} in skill-manager (wta/catalog/cases.yaml `client:`)")
    return "\n".join(out)


def explain(case_id: str, as_json: bool = False, start: str | Path = ".") -> int:
    home = _session_home(start)
    try:
        wta = locate(home)
    except WtaNotFound as err:
        if case_id.strip().upper().replace("_", "-").startswith("SKM-WTA-"):
            wta = None  # skt's own client cases need no wta
        else:
            print(err.message(), file=sys.stderr)
            return CLIENT_EXIT
    client = client_entry(wta, case_id)
    if client is not None:
        print(json.dumps(client, indent=2) if as_json else render_client_entry(client))
        return 0
    if wta is None:
        print(f"skt wta explain: {case_id!r} is not a client case ({', '.join(CLIENT_CASES)})", file=sys.stderr)
        return UNKNOWN_CASE_EXIT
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


def _area(case_id: str) -> str:
    """``WTA-WORK-STASH`` -> ``WORK``: the area a case id names."""
    parts = case_id.split("-")
    return parts[1] if len(parts) > 2 and parts[0] == "WTA" else ""


@dataclass
class _Probe:
    """What the status probe has learned so far, from every wta call it made."""

    catalog: dict[str, tuple[str, str, str]]  # case id -> (class label, remedy, severity label)
    items: list[dict]
    error_cases: list[dict]
    client: dict[str, dict] | None = None  # the catalog's client cases, when it has them
    advisories: list[dict] | None = None  # what the engine says it did not judge (MRC-47)

    def remedy(self, case_id: str, **fill: str) -> str:
        return _fill(self.catalog.get(case_id, ("", "", ""))[1], **fill)

    def fail(self, case_id: str, detail: str, source: str) -> None:
        """A call that gave no outcome: a typed client case, never a bare string (R2B-C11)."""
        self.error_cases.append(client_case(case_id, detail, subject=f"wta {source}", source=source,
                                            catalog=self.client))

    def shown(self, case_id: str, outcome: object) -> bool:
        """The status filter (:data:`SHOWN_AREAS`): dropped only when the catalog says harmless."""
        if outcome != "ok":
            return True
        known = self.catalog.get(case_id)
        if known is None or _area(case_id) in SHOWN_AREAS:
            return True
        klass, _remedy, severity = known
        return not (klass in HARMLESS_CLASSES and severity in HARMLESS_SEVERITIES)

    def advisory(self, case_id: str, case: dict) -> bool:
        """A case that says what the engine did not judge: an advisory line, not a risk."""
        known = self.catalog.get(case_id)
        return case_id in ADVISORY_CASES or (known is not None and known[0] == ADVISORY_CLASS)

    def classify(self, doc: dict, source: str) -> None:
        """Sort one document's cases into at-risk items and could-not-answer error cases.

        Every case :meth:`shown` keeps is reported with its remedy (MRC-46, R2B-C1/C2):

        * an id this home's catalog lacks -- an error case naming SKM-WTA-UNKNOWN-CASE;
        * an ``error``-class case, or a refusal the catalog rates
          ``refuses-valid-use``/``confusing`` (USAGE-INVALID, NOT-INSTALLED, ...: the
          check did not run) -- an error case: wta could not answer;
        * every other case -- at risk.

        A non-ok outcome with no case at all is SKM-WTA-DISAGREES.
        """
        outcome = doc.get("outcome")
        cases = _items_of(doc.get("cases"), f"wta {source}: cases")
        for c in cases:
            c = _mapping(c, f"wta {source}: a case")
            cid = c.get("id")
            if not isinstance(cid, str) or not cid:
                raise _Unreadable(f"wta {source}: a case has no id")
            if self.advisory(cid, c):
                if self.advisories is None:
                    self.advisories = []
                self.advisories.append({"case": cid, "subject": str(c.get("subject") or ""),
                                        "detail": str(c.get("detail") or ""), "source": source})
                continue
            if not self.shown(cid, outcome):
                continue
            known = self.catalog.get(cid)
            entry = {"case": cid, "subject": str(c.get("subject") or ""), "detail": str(c.get("detail") or ""),
                     "remedy": str(c.get("remedy") or (known[1] if known else "")), "source": source}
            if known is None:
                title, remedy = CLIENT_CASES["SKM-WTA-UNKNOWN-CASE"]
                self.error_cases.append({**entry, "client_case": "SKM-WTA-UNKNOWN-CASE",
                                         "why": f"SKM-WTA-UNKNOWN-CASE: {title}"})
            elif known[0] == "error" or (known[0] == "refusal" and known[2] in HARMLESS_SEVERITIES):
                self.error_cases.append(entry)
            else:
                self.items.append(entry)
        if outcome != "ok" and not cases:
            self.fail("SKM-WTA-DISAGREES", f"wta {source} answered {outcome!r} with no case", source)


def _deadline_left(end: float) -> float:
    return end - time.monotonic()


def status_budget() -> float:
    """Seconds every wta call of one `skt status` shares: ``$SKT_STATUS_WTA_BUDGET``, else the default.

    An override must be a finite number of seconds greater than zero; anything
    else (``inf``, ``nan``, ``0``, ``soon``) is a usage error naming the variable
    -- never silently the default, never an OverflowError later (R2C-C4).
    """
    raw = os.environ.get("SKT_STATUS_WTA_BUDGET")
    if raw is None or raw.strip() == "":
        return STATUS_BUDGET
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value <= 0:
        raise WtaUsageError(f"SKT_STATUS_WTA_BUDGET={raw!r} is not a finite number of seconds greater than 0 "
                            f"(unset it for the default {STATUS_BUDGET:g}s)")
    return value


def _close_out_check(target: str, fast: bool = False) -> list[str]:
    """The read-only, offline close-out status runs (MRC-46, R2B-C3): no ls-remote, no fetch.

    ``fast`` (MRC-47's ``--fast``, which implies ``--offline``) skips judging the
    shared cache and says so with WTA-CACHE-NOT-JUDGED; ``--offline`` is kept so
    the call says what it relies on.
    """
    return ["close-out", "--check", *(["--fast"] if fast else []), "--offline", "--home", target]


def risky_worktrees(home: Path, budget: float | None = None) -> dict:
    """Ask the home's wta what in the session's home is at risk, and say all of it.

    READ-ONLY AND OFFLINE (step-2 review C4; step-2b R2B-C3): only verbs that
    take no lock, write nothing and reach no network are run --

    * ``wta close-out --check --offline --home <home>`` -- every checkout and
      file inside the home. ``--offline`` (MRC-45) runs no ls-remote and no
      fetch: a commit local data cannot prove published counts as at risk.
    * ``wta list --store <project>`` when the home sits in a git checkout
      (``<repo>/.skill-manager``): the project repository's worktrees --
      missing, locked, unreadable refs and records, and a pending journal
      (WTA-OP-INTERRUPTED, R2B-C4). For a detached one,
      ``close-out --check --offline --home <that worktree>``, every case of
      it (R2B-C5).

    Every case is filtered by :meth:`_Probe.shown` -- not an allow-list of
    risky ids (R2B-C1/C2) -- and reported with its remedy. ``move-detect`` is
    NOT run: it takes wta's store lock. A missing registration is reported as
    WTA-WT-MISSING, whose remedy is move-detect.

    Every call shares ONE budget (:func:`status_budget`): the first two run
    concurrently, the detached checks after them, each with whatever time is
    left. A call that gives no outcome -- not started, timed out, crashed,
    not JSON, a contradicting document -- is a typed client case
    (``SKM-WTA-*``, R2B-C11) in ``error_cases``; ``error`` joins their details.
    """
    try:
        wta = locate(home)
    except WtaNotFound as err:
        first = err.message().splitlines()[0]
        return {"wta": None, "error": first, "items": [],
                "error_cases": [client_case("SKM-WTA-UNAVAILABLE", first, source="locate")]}
    try:
        cases = wta.catalog()
        catalog = {c.id: (c.case_class.label, c.remedy, c.severity.label) for c in cases.WtaCase}
        client = catalog_client_cases(cases)
    except Exception as exc:  # a catalog that will not load is said, not hidden
        detail = f"wta catalog unreadable: {exc}"
        return {"wta": str(wta.root), "error": detail, "items": [],
                "error_cases": [client_case("SKM-WTA-DISAGREES", detail, source="catalog")]}
    try:
        seconds = status_budget() if budget is None else budget
    except WtaUsageError as exc:
        return {"wta": str(wta.root), "error": f"usage: {exc}", "usage_error": str(exc), "items": [],
                "error_cases": []}
    # MRC-47's fast check, where this home's wta has it (its catalog names the
    # case the fast check reports); an older wta gets the full offline check.
    fast = any(cid in catalog for cid in ADVISORY_CASES)
    end = time.monotonic() + seconds
    probe = _Probe(catalog, [], [], client)

    def call(argv: list[str]) -> dict:
        doc = run_json(wta, argv, _deadline_left(end))
        if doc.get("timed_out") or ("skt_error" in doc and _deadline_left(end) <= 0):
            what = " ".join(a for a in argv if a not in ("--check", "--offline", "--home", "--store"))
            return _failure("SKM-WTA-TIMEOUT", f"wta {what} not answered within the status budget of "
                            f"{seconds:g}s (SKT_STATUS_WTA_BUDGET)", timed_out=True)
        return doc

    project = home.parent
    # Every call is started as soon as it can be: the home's close-out (the
    # costly one -- it judges every file and checkout of the home) runs while
    # the project's list and then its detached checks run beside it, so it
    # cannot eat the budget the cheap calls need.
    with ThreadPoolExecutor(max_workers=5) as pool:
        home_co = pool.submit(call, _close_out_check(str(home), fast))
        if (project / ".git").exists():
            try:
                _read_list(call(["list", "--store", str(project)]), project, probe, call, pool, fast)
            except _Unreadable as exc:
                probe.fail("SKM-WTA-DISAGREES", f"wta list answered a document skt cannot read: {exc}", "list")
        co = home_co.result()
    _take(probe, co, "close-out --check")

    seen: set[tuple[str, str, str, str]] = set()
    unique = []
    for i in probe.items:
        # Dedup only true repeats: an empty subject is not an identity (R2B-C5).
        key = (i["case"], i["subject"], i["detail"], i["source"])
        if key not in seen:
            seen.add(key)
            unique.append(i)
    failures = [e["detail"] for e in probe.error_cases if e["case"].startswith("SKM-WTA-")]
    return {"wta": str(wta.root), "error": "; ".join(failures) or None, "items": unique,
            "error_cases": probe.error_cases, "advisories": probe.advisories or [], "budget_s": seconds,
            "fast": fast}


def _take(probe: _Probe, doc: dict, source: str) -> None:
    """Fold one close-out answer into the probe: its client failure, or every case it shows."""
    if "skt_error" in doc:
        probe.fail(doc.get("client_case") or "SKM-WTA-CRASHED", doc["skt_error"], source)
        return
    try:
        probe.classify(doc, source)
    except _Unreadable as exc:
        probe.fail("SKM-WTA-DISAGREES", f"wta close-out answered a document skt cannot read: {exc}", source)


def _read_list(doc: dict, project: Path, probe: _Probe, call, pool: ThreadPoolExecutor, fast: bool = False) -> None:
    if "skt_error" in doc:
        probe.fail(doc.get("client_case") or "SKM-WTA-CRASHED", doc["skt_error"], "list")
        return
    probe.classify(doc, "list")
    if doc.get("outcome") != "ok":
        return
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
    # A pending journal (R2B-C4): MRC-45's `list` reports it as result.journal
    # ({case: WTA-OP-INTERRUPTED, op, argv, since, path, ...}), not as a case.
    journal = result.get("journal")
    if journal is not None:
        j = _mapping(journal, "result.journal")
        cid = str(j.get("case") or "WTA-OP-INTERRUPTED")
        argv = j.get("argv") if isinstance(j.get("argv"), list) else []
        if j.get("unreadable"):
            # Nit (step-2c): not "`wta ?` was interrupted" -- the journal cannot be read.
            detail = f"a pending journal is unreadable: {j['unreadable']}"
        else:
            what = f"`wta {' '.join(str(a) for a in argv)}`" if argv else f"a `wta {j.get('op') or '?'}`"
            since = f" since {j['since']}" if j.get("since") else ""
            detail = f"{what} was interrupted{since}; its journal is pending"
        probe.items.append({"case": cid, "subject": str(j.get("path") or store),
                            "detail": detail,
                            "remedy": probe.remedy(cid, store=store, checkout=str(j.get("checkout") or store)),
                            "source": "list"})
    for r in _items_of(result.get("records"), "result.records"):
        r = _mapping(r, "a record")
        if not r.get("readable", True):
            probe.items.append({"case": "WTA-REC-UNREADABLE", "subject": f"record {r.get('home_id') or '?'}",
                                "detail": str(r.get("error") or ""),
                                "remedy": probe.remedy("WTA-REC-UNREADABLE", store=store), "source": "list"})
    if detached:
        docs = list(pool.map(lambda p: call(_close_out_check(p, fast)), detached))
        for path, co in zip(detached, docs):
            # Every case the detached worktree's close-out shows, not only
            # DETACHED-COMMITS: a stash or an untracked file there is work too (R2B-C5).
            _take(probe, co, f"close-out --check {path}")


MAX_TEXT_RISKY = 6


def _more(entries: list[dict]) -> str:
    """The ids a truncated list did not print, counted: every case id is named on the screen."""
    counts: dict[str, int] = {}
    for e in entries:
        counts[e["case"]] = counts.get(e["case"], 0) + 1
    named = ", ".join(f"{cid} x{n}" if n > 1 else cid for cid, n in counts.items())
    return f"  … +{len(entries)} more: {named} (skt status --json for every one, with its remedy)"


def status_lines(block: dict | None) -> list[str]:
    """The `skt status` lines for :func:`risky_worktrees`' block.

    "none at risk" is said only when every call answered and nothing was
    shown; anything else is printed with its case id and remedy.
    """
    if block is None:
        return []
    if block.get("usage_error"):
        return [f"worktrees  not checked: usage error: {block['usage_error']}"]
    if block.get("wta") is None:
        out = [f"worktrees  not checked: {block.get('error') or 'no wta'} (see skt wta --where)"]
        for e in block.get("error_cases") or []:
            if e.get("remedy"):
                out.append(f"    remedy: {e['remedy']}")
        return out
    items = block.get("items") or []
    error_cases = block.get("error_cases") or []
    lines: list[str] = []
    advisories = [f"  advisory: {a['case']} {a['subject']}" + (f" — {a['detail']}" if a.get("detail") else "")
                  for a in block.get("advisories") or []]
    if not items and not error_cases and not block.get("error"):
        return ["worktrees  none at risk (wta)", *[a.rstrip() for a in advisories]]
    if items:
        lines.append(f"worktrees  {len(items)} at risk (wta) — explain any with: skt wta explain <case>")
    for i in items[:MAX_TEXT_RISKY]:
        detail = f" — {i['detail']}" if i.get("detail") else ""
        lines.append(f"  {i['case']} {i['subject']}{detail}".rstrip())
        if i.get("remedy"):
            lines.append(f"    remedy: {i['remedy']}")
    if len(items) > MAX_TEXT_RISKY:
        lines.append(_more(items[MAX_TEXT_RISKY:]))
    if error_cases:
        lines.append(f"worktrees  wta could not answer: {len(error_cases)} case(s) — not a clean bill")
        for e in error_cases[:MAX_TEXT_RISKY]:
            detail = f" — {e['detail']}" if e.get("detail") else ""
            why = f" ({e['why']})" if e.get("why") else ""
            lines.append(f"  {e['case']} {e['subject']}{detail}{why} [wta {e['source']}]")
            if e.get("remedy"):
                lines.append(f"    remedy: {e['remedy']}")
        if len(error_cases) > MAX_TEXT_RISKY:
            lines.append(_more(error_cases[MAX_TEXT_RISKY:]))
    elif block.get("error"):
        lines.append(f"worktrees  wta could not answer: {block['error']}")
    lines += [a.rstrip() for a in advisories]
    return lines


# --------------------------------------------------------------------------- cli


HELP = """\
usage: skt wta <verb> [args...]          run the home's wta (exit code is its document's)
       skt wta explain <case> [--json]   print one catalog entry, or a client case SKM-WTA-*
       skt wta --where                   which wta this home uses, and why

The worktree engine. Every wta outcome is one JSON document:
  {"wta":1,"verb","outcome","exit_code","cases":[{"id","class","severity",
   "title","subject","detail","remedy"}],"result"}
Exit codes: 0 ok, 20 refused, 21 error (the document's, printed unchanged).
skt checks the document as skt status does; 21 is also skt's when wta gave
no outcome it can trust: a client case SKM-WTA-UNAVAILABLE, -TIMEOUT,
-CRASHED, -NOT-JSON, -DISAGREES or -UNKNOWN-CASE, printed on stderr with its
remedy. 2: explain was given an id that is not a case.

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
            return CLIENT_EXIT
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
