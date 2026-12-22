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
client case, or ``SKT_STATUS_WTA_BUDGET`` / ``SKT_WTA_TIMEOUT`` is not a finite
number of seconds greater than zero (R2C-C4, R2D-C3).

MEANING, NOT ONLY SHAPE (MRC-50, R2D-C1/C2/C6). A document is checked as
skill-manager's ``WtaResult.decode`` checks it: every case the catalog knows
carries the catalog's class (and severity, when given); the outcome is the one
its cases make (any refusal: refused; else any error: error; else ok or
announced); a case the catalog lacks is never ok (SKM-WTA-UNKNOWN-CASE, 21);
and ``result`` has the shape its verb gives (``list``: a ``worktrees`` list;
``announced``: a plan digest, a deletion set and the warning).

ANNOUNCE, THEN CONFIRM (MRC-50; design announce-then-delete §2.1, §7). A
destructive verb run without ``--yes --plan <digest>`` deletes nothing and
answers outcome ``announced``, exit 0. skt prints wta's document unchanged on
stdout and, on stderr, the deletion set, the warning, git's own status lines
labelled as information, and -- last -- the exact command that confirms:
``<the command run> --yes --plan <digest>``. skt never prompts and never waits
for an answer: wta gets no stdin, and skt returns at once.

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
#   * every case whose area is WT, REPO, REF or REC is shown;
#   * an id the catalog lacks is shown (SKM-WTA-UNKNOWN-CASE);
#   * of the rest, only a warning or adopted case whose severity is
#     confusing or refuses-valid-use -- the engine completed and nothing is at
#     risk -- is dropped.
SHOWN_AREAS = ("WT", "REPO", "REF", "REC")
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

# The outcome a wta of announce-then-confirm gives a destructive verb run without
# `--yes --plan`: nothing deleted, exit 0 (design §7, Q2).
OUTCOME_EXIT["announced"] = 0
# How strong an outcome is: a document's outcome may not be weaker than its known
# cases make it (an unknown case may make it stronger).
OUTCOME_RANK = {"ok": 0, "announced": 0, "error": 1, "refused": 2}

# The passthrough's deadline (R2D-C3): `skt wta <verb>` waits at most this long,
# then kills wta's whole process group. $SKT_WTA_TIMEOUT overrides it. After wta
# itself exits, skt waits at most POST_EXIT_GRACE for its output pipes to close:
# a process wta started outside its group and that still holds stdout does not
# keep skt waiting.
WTA_TIMEOUT = 600.0
POST_EXIT_GRACE = 2.0
# The most stdout one run reads: no wta document comes near it (Java's cap).
OUTPUT_CAP = 16 * 1024 * 1024

# The confirm key the announcement names (design §2.1).
CONFIRM_FLAGS = ("--yes", "--plan")

# MRC-52 (step-2e review R2E-C1..C7): the client reads an announcement STRICTLY. Anything it
# does not know is SKM-WTA-DISAGREES, never rendered as empty.
# The verbs that announce (wta/src/wta/plan.py ``run_verb``): only these may answer
# ``announced``, and run without ``--yes`` they never answer ``ok`` (R2E-C3, R2E-C7).
ANNOUNCING_VERBS = ("close-out", "release", "remove")
# The deletion kinds MRC-49's engine announces (``Plan.delete``). An extra kind is a set skt
# cannot show, so it is not an announcement skt can let anyone confirm (R2E-C2).
DELETE_KINDS = ("worktrees", "branches", "stores", "records", "directories")
# Flags that only announce: the confirm command drops them, since wta refuses them beside
# ``--yes`` (``--check announces; --yes --plan acts: give one``, R2E-C1). Per verb: only
# close-out has ``--check`` (on remove/release ``--chec`` abbreviates ``--checkout``, R2F-C3).
ANNOUNCE_ONLY_FLAGS = ("--check",)
ANNOUNCE_ONLY_BY_VERB = {"close-out": ("--check",), "remove": (), "release": ()}
# Every long option wta's parsers know (wta/src/wta/cli.py ``_parser``), by verb; ``None`` is
# the top-level parser. wta's argparse has accepted any unambiguous prefix of one (allow_abbrev),
# so ``--ye --pl D`` IS ``--yes --plan D`` (R2F-C2) and ``--chec`` IS ``--check`` (R2F-C3).
# skt resolves a token as argparse does -- an exact name, else the one option it is a prefix
# of -- so it reads the command the engine reads. Since MRC-53 wta's parsers have
# ``allow_abbrev=False``: a prefix is WTA-USAGE-INVALID (20), so this never meets an ok or an
# announcement from the bundled engine. skt never sends or expands a prefix (the confirm line
# always spells ``--yes --plan``); the resolution only READS an answer, kept as belt and braces
# for a home pinned to a pre-MRC-53 wta that still accepts abbreviations.
WTA_OPTIONS: dict[str | None, tuple[str, ...]] = {
    None: ("--pretty", "--help"),
    "close-out": ("--home", "--home-id", "--worktree", "--check", "--yes", "--plan", "--help"),
    "remove": ("--checkout", "--store", "--worktree", "--home-id", "--yes", "--plan", "--help"),
    "release": ("--checkout", "--store", "--worktree", "--home-id", "--yes", "--plan", "--help"),
}
# The catalog case whose presence says a wta announces before it deletes (MRC-49): a wta
# without it deletes on a destructive verb's first run (R2E-C6).
ANNOUNCE_MARK = "WTA-PLAN-REQUIRED"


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
    ``class``; ``result`` is an object of the shape its verb gives (R2D-C6,
    :func:`result_problem`). A refused or error outcome names at least one case.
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
    if outcome in ("refused", "error") and not cases:
        return f"outcome {outcome!r} names no case"
    result = doc.get("result")
    if not isinstance(result, dict):
        return "result is missing" if "result" not in doc else f"result is {type(result).__name__}, not an object"
    if outcome == "announced" and verb not in ANNOUNCING_VERBS:
        # R2E-C7: only a destructive verb announces; its confirm command would be one wta rejects.
        return (f"it answers 'announced' for {verb!r}, a verb that cannot announce "
                f"(only {', '.join(ANNOUNCING_VERBS)} do)")
    return result_problem(verb, outcome, result)


def protocol_problem(doc: dict, argv: list[str]) -> str | None:
    """Why a complete, meaningful document breaks announce-then-confirm for ``wta <argv>``, or None.

    Run without ``--yes`` (and not for ``--help``), a destructive verb deletes nothing and
    answers ``announced`` (or a case). An ``ok`` there means it acted -- an older wta -- or
    contradicts the protocol: never "nothing to delete" (R2E-C3). Checked after the
    meaning, so a case that contradicts the catalog is named first.
    """
    verb = doc.get("verb")
    if doc.get("outcome") == "ok" and verb in ANNOUNCING_VERBS and not _confirms(argv):
        return (f"it answers 'ok' to {verb} run without --yes, which must announce and delete nothing "
                "(a wta that acts here predates announce-then-confirm)")
    return None


def resolve_option(verb: str | None, token: str) -> str | None:
    """The wta option ``token`` names for ``verb`` (None: before the verb), as wta's argparse reads it.

    ``-h`` is ``--help``. A long token (``--name`` or ``--name=value``) is its exact option, else
    the ONE option of that parser it is a prefix of (R2F-C2/C3); ambiguous, unknown, or of a verb
    skt has no table for (exact names only) is None.
    """
    if token == "-h":
        return "--help"
    if not token.startswith("--") or len(token) < 3:
        return None
    name = token.split("=", 1)[0]
    options = WTA_OPTIONS.get(verb)
    if options is None:
        return name if verb not in WTA_OPTIONS and name in ("--yes", "--plan", "--check", "--help") else None
    if name in options:
        return name
    hits = [o for o in options if o.startswith(name)]
    return hits[0] if len(hits) == 1 else None


def _resolved(argv: list[str]) -> list[tuple[str | None, str, str | None]]:
    """``(verb, token, option)`` for each token of ``wta <argv>``: the verb is its first word that
    is not an option (the top-level parser takes no valued option), and each token is resolved
    against the parser that reads it."""
    verb: str | None = None
    out = []
    for a in argv:
        if verb is None and not a.startswith("-"):
            verb = a
            out.append((None, a, None))
            continue
        out.append((verb, a, resolve_option(verb, a)))
    return out


def _confirms(argv: list[str]) -> bool:
    """Whether ``wta <argv>`` may complete a destructive verb: it passes ``--yes`` (any prefix wta
    accepts for it, R2F-C2), or only asks for help."""
    return any(opt in ("--yes", "--help") for _verb, _a, opt in _resolved(argv))


def destructive_verb(argv: list[str]) -> str | None:
    """The announcing verb ``wta <argv>`` runs (the first word that is not an option), or None."""
    words = [a for a in argv if not a.startswith("-")]
    return words[0] if words and words[0] in ANNOUNCING_VERBS else None


def result_problem(verb: str, outcome: str, result: dict) -> str | None:
    """Why ``result`` is not the shape ``verb``'s ``outcome`` gives, or None (R2D-C6).

    * an ``announced`` outcome carries a readable announcement (:func:`announcement_of`);
      so does any other answer that carries a deletion set (WTA-PLAN-CHANGED's new one):
      skt renders it, so it is read as strictly (R2E-C2, R2E-C4);
    * an ok ``list`` carries ``worktrees``, a list -- a real list always names at
      least the store's own checkout, so a list with none examined nothing.
    """
    if outcome == "announced" or "delete" in result:
        try:
            announcement_of(result, required=True)
        except _Unreadable as exc:
            return f"an {outcome} answer's announcement {exc}"
        return None
    if verb == "list" and outcome == "ok":
        worktrees = result.get("worktrees")
        if not isinstance(worktrees, list):
            return ("a list answer's result has no worktrees" if worktrees is None
                    else f"a list answer's result.worktrees is {type(worktrees).__name__}, not a list")
    return None


def catalog_meaning(module: ModuleType) -> dict[str, tuple[str, str]]:
    """``{case id: (class label, severity label)}`` from a wta's generated catalog module."""
    return {c.id: (c.case_class.label, c.severity.label) for c in module.WtaCase}


def meaning_problem(doc: dict, catalog: dict[str, tuple[str, str]]) -> str | None:
    """Why a complete document contradicts ``catalog``, or None (R2D-C1/C2; Java's ``WtaResult.decode``).

    Every case the catalog knows carries the catalog's class, and its severity when
    one is given. The outcome is the one the known cases make -- any refusal:
    refused; else any error: error; else ok (or announced). A case the catalog
    lacks may make the outcome stronger, never weaker; that it is never ok is
    :func:`exit_code_for`'s.
    """
    expected, unknown = "ok", False
    for c in doc.get("cases") or []:
        cid, klass = c.get("id"), c.get("class")
        known = catalog.get(cid)
        if known is None:
            unknown = True
            continue
        if klass != known[0]:
            return f"{cid}: wta says class {klass!r}, the catalog says {known[0]!r}"
        severity = c.get("severity")
        if severity not in (None, "") and severity != known[1]:
            return f"{cid}: wta says severity {severity!r}, the catalog says {known[1]!r}"
        if known[0] == "refusal":
            expected = "refused"
        elif known[0] == "error" and expected != "refused":
            expected = "error"
    outcome = doc.get("outcome")
    agrees = (OUTCOME_RANK[outcome] >= OUTCOME_RANK[expected] if unknown
              else outcome == expected or (expected == "ok" and outcome == "announced"))
    if not agrees:
        return f"wta says outcome {outcome!r} but its cases make it {expected!r}"
    return None


def unknown_cases(doc: dict, catalog: dict[str, tuple[str, str]] | None) -> list[dict]:
    """The cases of ``doc`` this home's catalog lacks (a newer wta)."""
    if catalog is None:
        return []
    return [c for c in doc.get("cases") or [] if isinstance(c, dict) and c.get("id") not in catalog]


def exit_code_for(doc: dict, catalog: dict[str, tuple[str, str]] | None) -> int:
    """The exit code skt answers ``doc`` with: the document's, but never 0 with a case skt cannot read."""
    code = doc["exit_code"]
    if code == 0 and unknown_cases(doc, catalog):
        return CLIENT_EXIT
    return code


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
                  argv: list[str], catalog: dict[str, tuple[str, str]] | None = None) -> dict:
    """wta's answer to ``wta <argv>``: the document, or a ``_failure`` naming its client case.

    * no JSON on stdout -- SKM-WTA-CRASHED when wta exited non-zero, else
      SKM-WTA-NOT-JSON; anything after the one document is not one document;
    * a duplicated key, a document :func:`document_problem` rejects, or (given
      the home's ``catalog``) one :func:`meaning_problem` rejects --
      SKM-WTA-DISAGREES.

    A document with a case the catalog lacks is returned: what to make of it is
    :func:`exit_code_for`'s (never 0) and the caller's to say.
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
    if problem is None and catalog is not None:
        problem = meaning_problem(doc, catalog)
    if problem is None:
        problem = protocol_problem(doc, argv)
    if problem:
        return _failure("SKM-WTA-DISAGREES", f"wta {verb}: {problem}")
    return doc


# --------------------------------------------------------------------------- announce


def _strs(value: object, what: str) -> list[str]:
    """A list of paths: each a string, or an object with a ``path``."""
    out = []
    for v in _items_of(value, what):
        if isinstance(v, dict):
            v = v.get("path")
        out.append(_text(v, f"an entry of {what}"))
    return out


def announcement_of(result: object, required: bool = False) -> dict | None:
    """The announcement a result carries, normalized; None when it carries none.

    MRC-49's engine shape (``wta/src/wta/plan.py`` ``announcement``; PR #557), read
    strictly -- the same reader as Java's ``WtaAnnouncement``::

        {"plan": "<digest: the value of --plan>",
         "delete": {"worktrees":   [{"path", "state", "locked", ...}],
                    "branches":    [{"store", "ref", "sha", "with_store"}],
                    "stores":      [path],
                    "records":     [{"store", "home_id"}],
                    "directories": [path]},
         "kept": [{"store", "ref", "sha", "why", "kind"?}], "notes": [text],
         "warning": "<the owner's warning, verbatim>",
         "information": {"note": "<for information only ...>",
                         "worktrees": [{"path", "status": text, "unpushed": text}]},
         "confirm": ..., "text": ...}

    ``plan``, ``delete`` and ``warning`` are required; ``information`` must be an
    object. WTA-PLAN-CHANGED carries the NEW announcement in the same keys.

    STRICT (MRC-52): ``delete`` holds only the five kinds above, each a list -- an extra
    kind is a deletion skt cannot show, so it is :class:`_Unreadable`, never "(nothing)"
    (R2E-C2). ``information`` is required, an object with a ``worktrees`` list, and each of
    its entries carries ``status`` and ``unpushed`` as text (a list of text is taken as
    lines): missing or of another type is :class:`_Unreadable`, never "(clean)" (R2E-C4).
    A worktree's ``state`` other than present or missing is shown as wta said it.
    ``required`` makes a missing announcement :class:`_Unreadable` (an
    ``announced`` outcome without one is not a complete answer).
    """
    if not isinstance(result, dict):
        if required:
            raise _Unreadable("has no result object")
        return None
    delete = result.get("delete")
    if delete is None and not required:
        return None
    plan = result.get("plan")
    if not isinstance(plan, str) or not plan:
        raise _Unreadable("has no plan digest (result.plan)")
    if not isinstance(delete, dict):
        raise _Unreadable("has no deletion set (result.delete)" if delete is None
                          else f"has a deletion set that is {type(delete).__name__}, not an object")
    unknown = sorted(str(k) for k in delete if k not in DELETE_KINDS)
    if unknown:
        raise _Unreadable(f"names a deletion kind skt does not know (result.delete.{', result.delete.'.join(unknown)}); "
                          "skt cannot show that set, so it cannot be confirmed")
    for kind in DELETE_KINDS:
        if kind not in delete:
            raise _Unreadable(f"has no result.delete.{kind}")
        if not isinstance(delete[kind], list):
            # R2F-C5: JSON null is not "nothing to delete" -- it is a set skt cannot show.
            raise _Unreadable(f"has result.delete.{kind} that is "
                              f"{'null' if delete[kind] is None else type(delete[kind]).__name__}, not a list")
    warning = result.get("warning")
    if not isinstance(warning, str) or not warning.strip():
        raise _Unreadable("has no warning (result.warning)")
    worktrees = []
    for w in _items_of(delete.get("worktrees"), "delete.worktrees"):
        if isinstance(w, str):
            w = {"path": w}
        w = _mapping(w, "a worktree to delete")
        state = w.get("state")
        if state is not None and not isinstance(state, str):
            raise _Unreadable(f"has a worktree to delete whose state is {type(state).__name__}, not text")
        path = _text(w.get("path"), "a worktree's path")
        what = f"a worktree to delete ({path})"
        got = {"path": path, "missing": state == "missing",
               "state": state if state not in (None, "", "present", "missing") else None,
               "locked": w.get("locked") if isinstance(w.get("locked"), str) and w.get("locked") else None}
        # MRC-58: the target worktree's own git state and its commits only here (absent: an older engine).
        for key in ("tip", "upstream", "status", "diff", "index"):
            got[key] = _opt(w, key, str, what)
        for key in _GIT_STATE_INT:
            got[key] = _opt(w, key, int, what)
        got["has_state"] = w.get("status") is not None
        got["engine_only_here"] = only_here_fields(w, what)
        worktrees.append(got)
    branches = []
    for b in _items_of(delete.get("branches"), "delete.branches"):
        b = _mapping(b, "a branch to delete")
        ref = _text(b.get("ref"), "a branch's ref")
        branches.append({"ref": ref, "sha": _text(b.get("sha"), f"{ref}: its tip"),
                         "store": b.get("store") if isinstance(b.get("store"), str) else None,
                         "with_store": bool(b.get("with_store")),
                         "engine_only_here": only_here_fields(b, f"branch {ref}")})
    records = []
    for r in _items_of(delete.get("records"), "delete.records"):
        r = _mapping(r, "a record to delete")
        records.append({"home_id": _text(r.get("home_id"), "a record's home_id"),
                        "store": r.get("store") if isinstance(r.get("store"), str) else None})
    kept = []
    for k in _items_of(result.get("kept"), "kept"):
        k = _mapping(k, "a kept entry")
        # MRC-51: a kept directory, worktree or home carries `ref` = its path, `sha` null and a
        # `kind`; a kept branch has no kind. Both are read and shown (never DISAGREES).
        for key in ("sha", "kind", "why"):
            if k.get(key) is not None and not isinstance(k.get(key), str):
                raise _Unreadable(f"has a kept entry whose {key} is {type(k.get(key)).__name__}, not text")
        kept.append({"ref": _text(k.get("ref"), "a kept entry's ref"), "sha": k.get("sha") or None,
                     "kind": k.get("kind") or None, "why": k.get("why") or ""})
    info = result.get("information")
    if info is None:
        raise _Unreadable("has no information (result.information): git's status lines are not optional")
    info = _mapping(info, "result.information")
    note = info.get("note") if isinstance(info.get("note"), str) and info.get("note") else None
    if not isinstance(info.get("worktrees"), list):
        raise _Unreadable("has no information.worktrees list")
    information = []
    for i in info["worktrees"]:
        i = _mapping(i, "an information entry")
        path = _text(i.get("path"), "an information entry's path")
        information.append({"path": path, "status": _git_lines(i, "status", path),
                            "unpushed": _git_lines(i, "unpushed", path)})
    return {"plan": plan, "worktrees": worktrees, "branches": branches, "inside": inside_of(result),
            "store_states": store_states_of(result),
            "stores": _strs(delete.get("stores"), "delete.stores"), "records": records,
            "directories": _strs(delete.get("directories"), "delete.directories"), "kept": kept,
            "notes": [str(n) for n in _items_of(result.get("notes"), "notes")], "warning": warning.strip(),
            "information_note": note, "information": information}


#: MRC-56's ``result.inside`` item kinds (wta ``plan.inventory``); any other is a deletion skt cannot show.
INSIDE_KINDS = ("home", "worktree", "repository", "store", "gitlink")
_GIT_STATE_TEXT = ("branch", "tip", "upstream", "status")
_GIT_STATE_INT = ("unpushed", "changes", "untracked", "staged")


#: Kinds that carry git's state of a checkout (``wta plan._git_state``); a worktree whose
#: registration is ``gone`` has none.
STATE_KINDS = ("worktree", "repository", "gitlink")
#: Kinds that carry ``refs``: a git directory the act deletes with every ref in it.
REFS_KINDS = ("repository", "store")


def only_here_fields(src: dict, what: str) -> dict | None:
    """MRC-58's ``only_here_count`` / ``only_here`` (at most 100 shas) / ``only_here_from`` (the git
    dirs read), read strictly. None when none is sent (an engine before MRC-58). A count without
    both lists, a list without a count, a wrong type, or more shas than the count is DISAGREES."""
    keys = ("only_here_count", "only_here", "only_here_from")
    if "module_indexes" not in src and all(src.get(k) is None for k in keys):
        return None
    count = src.get("only_here_count")
    if count is None or isinstance(count, bool) or not isinstance(count, int) or not 0 <= count < 2**63:
        raise _Unreadable(f"has {what} whose only_here_count is {count!r}, not a count")
    out = {"count": count}
    if "module_indexes" in src:
        rows = src["module_indexes"]
        if not isinstance(rows, list):
            raise _Unreadable(f"has {what} with invalid module_indexes")
        out["modules"] = []
        for row in rows:
            row = _mapping(row, f"{what} submodule index")
            staged = _opt(row, "staged", int, what)
            if staged is None:
                raise _Unreadable(f"has {what} with no submodule staged count")
            out["modules"].append({"gitdir": _text(row.get("gitdir"), "submodule gitdir"),
                                   "index": _text(row.get("index"), "submodule index"), "staged": staged})
    for key, name in (("only_here", "shas"), ("only_here_from", "from")):
        value = src.get(key)
        if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
            raise _Unreadable(f"has {what} whose {key} is not a list of text")
        out[name] = value
    if len(out["shas"]) > count:
        raise _Unreadable(f"has {what} listing {len(out['shas'])} commit(s) only here under a count of {count}")
    return out


def only_here_alarm(eng: dict) -> str | None:
    """Report staged submodule data even when every commit exists elsewhere."""
    modules = "; ".join(f"SUBMODULE {m['gitdir']}: {m['staged']} STAGED, index {m['index']}"
                        for m in eng.get("modules", []) if m["staged"])
    if not eng["count"]:
        return modules or None
    shown = ", ".join(sha[:12] for sha in eng["shas"][:8])
    more = eng["count"] - min(len(eng["shas"]), 8)
    frm = ", ".join(eng["from"][:3]) + (f" +{len(eng['from']) - 3} more" if len(eng["from"]) > 3 else "")
    return ((modules + "; " if modules else "") + f"{eng['count']} commit(s) exist only here (wta's listing): {shown}"
            + (f", +{more} more ({len(eng['shas'])} SHA(s) in JSON)" if more > 0 else "")
            + "; compared with local tracking refs only" + (f"; read from {frm}" if frm else ""))


def _branch_alarm(b: dict) -> str | None:
    eng = b.get("engine_only_here")
    return only_here_alarm(eng) if eng else None


def _store_user(raw: dict, store: str) -> dict:
    what = f"a user of {store}"
    u = _mapping(raw, what)
    return {"path": _text(u.get("path"), f"{what}: its path"),
            **{k: _opt(u, k, str, what)
               for k in ("id", "state", "home_id", "home_by", "index", "diff", *_GIT_STATE_TEXT)},
            **{k: _opt(u, k, int, what) for k in _GIT_STATE_INT}}


def store_states_of(result: dict) -> list[dict] | None:
    """MRC-58's ``result.store_states``: each store the plan deletes that is not an inside item, its
    homes, the registrations that lose it, and its commits only here. None when absent (an older
    engine); any malformed entry is DISAGREES."""
    if "store_states" not in result:
        return None
    raw = result["store_states"]
    if not isinstance(raw, list):
        raise _Unreadable(f"has result.store_states that is {'null' if raw is None else type(raw).__name__}, not a list")
    out = []
    for e in raw:
        e = _mapping(e, "a result.store_states entry")
        store = _text(e.get("store"), "a result.store_states entry's store")
        what = f"the store state of {store}"
        homes = e.get("homes")
        if homes is None:
            homes = []
        if not isinstance(homes, list) or not all(isinstance(h, str) for h in homes):
            raise _Unreadable(f"has {what} whose homes is not a list of text")
        users_raw = e.get("users")
        if users_raw is None:
            users_raw = []
        if not isinstance(users_raw, list):
            raise _Unreadable(f"has {what} whose users is not a list")
        users = []
        for u in users_raw:
            users.append(_store_user(u, store))
        eng = only_here_fields(e, what)
        if eng is None:
            raise _Unreadable(f"has {what} with no only_here_count")
        out.append({"store": store, "homes": homes, "users": users, "engine_only_here": eng})
    return out


def _user_text(u: dict) -> str:
    return (f"{u['path']} (home {u['home_id'] or '?'}"
            + (f", {u['branch'].removeprefix('refs/heads/')} at {(u['tip'] or '?')[:12]}" if u["branch"] else "")
            + f", {u['state'] or '?'})"
            + (f"; {u['status']}" if u.get("status") and u.get("changes") is None else "")
            + (f"; index {u['index']}" if u.get("index") is not None else "")
            + (f"; {u['staged']} STAGED change(s)" if u.get("staged") is not None else "")
            + (f"; {u['changes']} UNCOMMITTED change(s)" if u.get("changes") is not None else "")
            + (f"; {u['untracked']} untracked file(s)" if u.get("untracked") is not None else "")
            + (f"; {u['unpushed']} UNPUSHED commit(s) (vs {u['upstream']})" if u.get("unpushed") is not None else ""))


def worktree_state(w: dict) -> tuple[str, list[str]]:
    """A deleted worktree's own state (MRC-58), as (words, alarms). Empty from an older engine."""
    words, alarms = [], []
    # A missing checkout can still have its own staged index in the store.
    if w.get("staged"):
        alarms.append(f"{w['staged']} STAGED change(s)")
    if w.get("has_state"):
        if w["tip"]:
            words.append(f"HEAD at {w['tip'][:12]}")
        if w["changes"] is None and w["status"]:
            alarms.append(f"its state cannot be read: {w['status']}")
        if w["changes"]:
            alarms.append(f"{w['changes']} UNCOMMITTED change(s)")
        if w["untracked"]:
            alarms.append(f"{w['untracked']} untracked file(s)")
        if w["unpushed"]:
            alarms.append(f"{w['unpushed']} UNPUSHED commit(s) (vs {w['upstream']})")
        if w["changes"] == 0 and not (w.get("staged") or w["untracked"]):
            words.append("git reports no change")
    if w.get("engine_only_here") is not None:
        a = only_here_alarm(w["engine_only_here"])
        if a:
            alarms.append(a)
        else:
            words.append("no commit only here")
    return "; ".join(words), alarms


def store_state_alarms(st: dict) -> list[str]:
    out = []
    a = only_here_alarm(st["engine_only_here"])
    if a:
        out.append(a)
    out += [f"USED BY {_user_text(u)}: it loses its store" for u in st["users"]]
    return out


def announcement_alarms(ann: dict) -> int:
    """Every alarmed entry of an announcement: inside items, deleted worktrees, store states."""
    return (inside_alarms(ann) + sum(1 for b in ann["branches"] if _branch_alarm(b))
            + sum(1 for w in ann["worktrees"] if worktree_state(w)[1])
            + sum(1 for st in ann.get("store_states") or [] if store_state_alarms(st)))


def _state_kind(item: dict) -> bool:
    return item["kind"] in STATE_KINDS and not (item["kind"] == "worktree" and item.get("registration") == "gone")


def local_only(store: str, refs: dict) -> tuple[list[tuple[str, str]], str | None]:
    """R2H-C1: the local refs of ``refs`` (branches, the stash, anything but a tag) whose tip no
    remote-tracking ref of ``store`` contains: their commits may exist only here. Asked of git,
    read-only (GIT_OPTIONAL_LOCKS=0). Returns (the refs, None), or ([], why) when git cannot answer,
    which is an alarm too: never "nothing only here" by default."""
    local = sorted((n, sha) for n, sha in refs.items() if not n.startswith(("refs/tags/", "refs/remotes/")))
    if not local:
        return [], None
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}

    def git(*argv: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", f"--git-dir={store}", *argv], capture_output=True, text=True,
                              env=env, timeout=120, stdin=subprocess.DEVNULL)
    try:
        total = git("rev-list", "--count", *(sha for _, sha in local), "--not", "--remotes")
        if total.returncode:
            return [], f"git rev-list exited {total.returncode}: {total.stderr.strip()[:200]}"
        if total.stdout.strip() == "0":
            return [], None
        out = []
        for name, sha in local:
            one = git("rev-list", "-n1", sha, "--not", "--remotes")
            if one.returncode:
                return [], f"git rev-list exited {one.returncode} for {name}: {one.stderr.strip()[:200]}"
            if one.stdout.strip():
                out.append((name, sha))
        return out, None
    except (OSError, subprocess.SubprocessError) as exc:
        return [], f"git could not run: {exc}"


def _opt(item: dict, key: str, kind, what: str):
    value = item.get(key)
    if value is None:
        return None
    if kind is int and (isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 2**31):
        raise _Unreadable(f"has {what} whose {key} is {type(value).__name__}, not a number")
    if kind is str and not isinstance(value, str):
        raise _Unreadable(f"has {what} whose {key} is {type(value).__name__}, not text")
    return value


def inside_of(result: dict) -> list[dict] | None:
    """MRC-56's ``result.inside``, read strictly: everything inside each deleted directory.

    None only when the key is ABSENT (an engine before MRC-56, which lists nothing). JSON null,
    a non-list, an entry without ``directory`` or ``items``, an item without ``kind`` or
    ``path``, an unknown kind, or a state field of the wrong type is :class:`_Unreadable`
    (SKM-WTA-DISAGREES): never "nothing inside".
    """
    if "inside" not in result:
        return None
    raw = result["inside"]
    if not isinstance(raw, list):
        raise _Unreadable(f"has result.inside that is {'null' if raw is None else type(raw).__name__}, not a list")
    out = []
    for entry in raw:
        entry = _mapping(entry, "a result.inside entry")
        directory = _text(entry.get("directory"), "a result.inside entry's directory")
        if not isinstance(entry.get("items"), list):
            raise _Unreadable(f"has result.inside for {directory} with no items list")
        items = []
        for item in entry["items"]:
            item = _mapping(item, f"an item inside {directory}")
            kind = item.get("kind")
            if kind not in INSIDE_KINDS:
                raise _Unreadable(f"names an item kind skt does not know inside {directory} ({kind!r}); skt "
                                  "cannot show that item, so the set cannot be confirmed")
            path = _text(item.get("path"), f"a {kind} inside {directory}: its path")
            what = f"a {kind} inside {directory} ({path})"
            got = {"kind": kind, "path": path}
            for key in _GIT_STATE_TEXT + ("gitdir", "store", "id", "registration", "registered_at", "home_id",
                                          "home_by", "diff", "index"):
                got[key] = _opt(item, key, str, what)
            for key in _GIT_STATE_INT:
                got[key] = _opt(item, key, int, what)
            got["has_state"] = "status" in item
            # R2H-C6: absent or null is "none"; any other value of the wrong type is DISAGREES
            # (never `or []`, which read 0, "" and {} as "none" -- and Java refused refs: []).
            for key in ("found_by", "home_ids", "homes"):
                value = item.get(key)
                if value is None:
                    value = []
                if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                    raise _Unreadable(f"has {what} whose {key} is not a list of text")
                got[key] = value
            for key in ("refs", "unreadable_refs"):
                value = item.get(key)
                if value is None:
                    if key == "refs" and kind in REFS_KINDS:
                        raise _Unreadable(f"has {what} with no refs: which commits exist only there cannot be told")
                    value = {}
                if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
                    raise _Unreadable(f"has {what} whose {key} is not an object of text")
                got[key] = value
            raw_users = item.get("users")
            if raw_users is None:
                raw_users = []
            if not isinstance(raw_users, list):
                raise _Unreadable(f"has {what} whose users is not a list")
            users = []
            for u in raw_users:
                users.append(_store_user(u, path))
            got["users"] = users
            # R2H-C6: a kind that carries git's state must carry it. Without `status` both readers
            # used to drop every alarm (no `!!`, an uncommitted change gone from the listing).
            if _state_kind(got) and not got["has_state"]:
                raise _Unreadable(f"has {what} with no status: its git state cannot be shown, so the set "
                                  "cannot be confirmed")
            # MRC-58: the engine names the commits only here; skt's own rev-list is the fallback
            # for an older engine that sends no count (never both).
            got["engine_only_here"] = only_here_fields(item, what)
            got["only_here"], got["only_here_error"] = [], None
            if kind in REFS_KINDS and got["engine_only_here"] is None:
                got["only_here"], got["only_here_error"] = local_only(got["store"] or "", got["refs"])
            items.append(got)
        out.append({"directory": directory, "items": items})
    return out


def _owner(item: dict) -> str:
    if item["kind"] == "home":
        ids = ", ".join(item["home_ids"])
        return (f"home {ids}, " if ids else "") + f"found by {', '.join(item['found_by']) or '?'}"
    if item.get("home_id"):
        return f"home {item['home_id']} (by {item.get('home_by') or '?'})"
    if item["kind"] in ("repository", "store") and item["homes"]:
        return f"homes {', '.join(item['homes'])}"
    return "no home recorded"


def _state(item: dict) -> tuple[str, list[str]]:
    """(git's state in words, the alarms): uncommitted changes, unpushed commits, no upstream,
    users outside, unreadable refs, a registration not here -- what an agent must not miss."""
    words, alarms = [], []
    if _state_kind(item) and not item["has_state"]:
        # Unreachable through inside_of (DISAGREES), kept for a dict built by hand.
        alarms.append("its git state was not given")
    if _state_kind(item) and item["has_state"]:
        if item["status"] and (item["changes"] is None or item["status"].startswith("git exited")):
            alarms.append(f"its state cannot be read: {item['status']}")
        if item["branch"] or item["tip"]:
            words.append(f"{(item['branch'] or 'detached').removeprefix('refs/heads/')} at {(item['tip'] or '?')[:12]}")
        if item.get("staged"):
            alarms.append(f"{item['staged']} STAGED change(s)")
        if item["changes"]:
            alarms.append(f"{item['changes']} UNCOMMITTED change(s)")
        if item["untracked"]:
            alarms.append(f"{item['untracked']} untracked file(s)")
        if item["unpushed"]:
            alarms.append(f"{item['unpushed']} UNPUSHED commit(s) (vs {item['upstream']})")
        elif item["tip"] and not item["upstream"] and item.get("engine_only_here") is None:
            # An older engine: no upstream is the only hint. MRC-58's count answers it exactly.
            alarms.append("no upstream: its commits may exist only here")
        if not alarms and item["upstream"] and item["unpushed"] is not None:
            # R2H-C1: HEAD's state only. Never "clean, nothing unpushed": other branches and
            # the stash are judged from `refs` below.
            words.append("HEAD: no uncommitted change, its branch is on its upstream")
    if item["kind"] == "worktree":
        reg = item.get("registration")
        if reg == "here":
            words.append(f"registered in {item['store']}")
        elif reg == "elsewhere":
            alarms.append(f"registered at another path ({item['registered_at']}) in {item['store']}")
        elif reg:
            alarms.append(f"registration {reg} ({item.get('store')})")
    if item["kind"] in REFS_KINDS:
        words.append(f"{len(item['refs'])} ref(s)")
    eng = item.get("engine_only_here")
    if eng is not None:
        a = only_here_alarm(eng)
        if a:
            alarms.append(a)
        elif item["kind"] in REFS_KINDS + ("gitlink",):
            words.append("no commit only here (wta's listing)")
    elif item["kind"] in REFS_KINDS:
        # An engine before MRC-58 sends no count: skt asks git itself (R2H-C1) and says so.
        if "only_here" not in item:  # a dict built by hand
            item["only_here"], item["only_here_error"] = local_only(item.get("store") or "", item["refs"])
        if item.get("only_here_error"):
            alarms.append(f"cannot tell which commits exist only here: {item['only_here_error']}")
        elif item["only_here"]:
            named = ", ".join(f"{n.removeprefix('refs/heads/')} at {sha[:12]}" for n, sha in item["only_here"][:8])
            more = f", +{len(item['only_here']) - 8} more (--json)" if len(item["only_here"]) > 8 else ""
            alarms.append(f"{len(item['only_here'])} local ref(s) on no remote-tracking ref, so their commits may "
                          f"exist only here (skt's check; this wta sends no only-here count): {named}{more}")
        elif any(not n.startswith("refs/tags/") for n in item["refs"]):
            words.append("every local ref is on a remote-tracking ref (skt's check)")
    if item["kind"] in REFS_KINDS:
        if item["unreadable_refs"]:
            alarms.append(f"{len(item['unreadable_refs'])} UNREADABLE ref(s)")
        if item["users"]:
            alarms.append(f"USED BY {len(item['users'])} worktree(s) OUTSIDE: deleting it breaks them")
    return "; ".join(words), alarms


def inside_lines(ann: dict, indent: str = "  ") -> list[str]:
    """MRC-56's listing as text: under each deleted directory, every item with its kind, owner
    and state. Alarms (uncommitted, unpushed, outside users) are marked ``!!``."""
    inside = ann.get("inside")
    if inside is None:
        return []
    out = []
    for entry in inside:
        if not entry["items"]:
            out.append(f"{indent}{'inside':<9} {entry['directory']}: no git entry or home inside")
            continue
        out.append(f"{indent}{'inside':<9} {entry['directory']} -- deleted with it, each of these:")
        for item in entry["items"]:
            words, alarms = _state(item)
            out.append(f"{indent}  {'!!' if alarms else '  '} {item['kind']:<10} {item['path']}  [{_owner(item)}]"
                       + (f"  {words}" if words else ""))
            out += [f"{indent}       !! {a}" for a in alarms]
            out += [f"{indent}       outside user: {_user_text(u)}" for u in item["users"]]
    return out


def inside_alarms(ann: dict) -> int:
    return sum(1 for e in ann.get("inside") or [] for i in e["items"] if _state(i)[1])


def _git_lines(entry: dict, key: str, path: str) -> list[str]:
    """git's output as wta passes it: one newline-joined string (a list of text is taken as lines).

    Missing, or of any other type, is :class:`_Unreadable` -- never ``[]``, which would
    render as "(clean)" or "(none)" (R2E-C4).
    """
    if key not in entry:
        raise _Unreadable(f"has an information entry for {path} with no {key}")
    value = entry[key]
    if isinstance(value, list) and all(isinstance(x, str) for x in value):
        return [x for x in value if x.strip()]
    if isinstance(value, str):
        return [line for line in value.split("\n") if line.strip()]
    raise _Unreadable(f"has an information entry for {path} whose {key} is {type(value).__name__}, not text")


def confirm_command(prefix: list[str], argv: list[str], digest: str) -> str:
    """The exact next command: ``prefix argv --yes --plan <digest>``.

    Any old ``--yes``/``--plan`` is dropped, and so is every announce-only flag of the verb
    (:data:`ANNOUNCE_ONLY_BY_VERB`): wta refuses ``--check`` beside ``--yes`` (R2E-C1). Each is
    recognised by any prefix wta accepts for it (``--ye``, ``--pl D``, ``--chec``: R2F-C3).
    """
    import shlex

    kept: list[str] = []
    skip = False
    for verb, a, opt in _resolved(argv):
        if skip:
            skip = False
            continue
        if opt == "--yes" or opt in ANNOUNCE_ONLY_BY_VERB.get(verb or "", ANNOUNCE_ONLY_FLAGS if verb else ()):
            continue
        if opt == "--plan":
            skip = "=" not in a
            continue
        kept.append(a)
    return shlex.join([*prefix, *kept, "--yes", "--plan", digest])


def information_lines(info: list[dict], indent: str = "  ", limit: int | None = None) -> list[str]:
    """git's own status lines, per worktree, as wta reported them: never judged here."""
    out: list[str] = []
    for i in info:
        out.append(f"{indent}{i['path']}")
        for label, lines, empty in (("git status --short", i.get("status") or [], "(no working tree changes reported)"),
                                    ("git log --oneline @{u}..", i.get("unpushed") or [], "(no commits listed for this upstream comparison)")):
            shown = lines if limit is None else lines[:limit]
            out.append(f"{indent}  {label}:" + ("" if lines else f" {empty}"))
            out += [f"{indent}    {line}" for line in shown]
            if len(shown) < len(lines):
                out.append(f"{indent}    … +{len(lines) - len(shown)} more")
    return out


INFORMATION_HEAD = "For information only, not a guarantee -- git's own status, which wta did not judge:"


def announcement_lines(verb: str, ann: dict, confirm: str | None, outcome: str = "announced",
                       confirmed_by: str | None = None) -> list[str]:
    """The human block for an announcement: the set, the warning, the information, then the confirm command.

    ``confirm`` None (``skt ticket closeout``'s rehearsal, R2G-C7): no command is printed, only the
    digest and ``confirmed_by``, who alone confirms it.
    """
    head = (f"wta {verb} announced: nothing was deleted. Confirming deletes exactly this set:"
            if outcome == "announced" else
            f"wta {verb} {outcome}: nothing was deleted. The set is now this (a new plan):")
    out = [head]
    rows = ([("worktree", w["path"] + (" (missing)" if w["missing"] else "")
              + (" (foreign: no longer this worktree; its directory is kept, only the registration goes)"
                 if w.get("state") == "foreign" else f" (state: {w['state']})" if w.get("state") else "")
              + (f" (locked: {w['locked']})" if w["locked"] else "")) for w in ann["worktrees"]]
            + [("branch", f"{b['ref']} at {b['sha']}" + (" (with its store)" if b["with_store"] else "")
                + (f"  [{b['store']}]" if b["store"] else "") + (f"; !! {alarm}" if (alarm := _branch_alarm(b)) else ""))
               for b in ann["branches"]]
            + [("store", s) for s in ann["stores"]]
            + [("record", f"home {r['home_id']}" + (f"  [{r['store']}]" if r["store"] else "")) for r in ann["records"]]
            + [("directory", d) for d in ann["directories"]])
    out += [f"  {kind:<9} {what}" for kind, what in rows] or ["  (nothing: the set is empty)"]
    # MRC-58: each deleted worktree's own state (the target included), and each deleted store's
    # users and commits only here. Alarms are marked !!, as inside.
    for w in ann["worktrees"]:
        words, alarms = worktree_state(w)
        if words or alarms:
            out.append(f"  {'!!' if alarms else '  '} {'worktree':<10} {w['path']}" + (f"  {words}" if words else ""))
            out += [f"         !! {a}" for a in alarms]
    for st in ann.get("store_states") or []:
        alarms = store_state_alarms(st)
        homes = ", ".join(st["homes"]) or "none recorded"
        out.append(f"  {'!!' if alarms else '  '} {'store':<10} {st['store']}  [homes {homes}]"
                   + ("" if st["engine_only_here"]["count"] else "  no commit only here"))
        out += [f"         !! {a}" for a in alarms]
    out += [f"  {'kept':<9} " + (f"{k['kind']} " if k.get("kind") else "") + k["ref"]
            + (f" at {k['sha']}" if k["sha"] else "") + (f" — {k['why']}" if k["why"] else "")
            for k in ann["kept"]]
    out += inside_lines(ann)
    listed = ann.get("inside") is not None
    # wta also writes each listed item as a note (for clients before MRC-56): said once, above.
    out += [f"  {'note':<9} {n}" for n in ann["notes"] if not (listed and n.startswith("deleted with "))]
    out.append(f"WARNING: {ann['warning']}")
    if ann["information"]:
        out.append(ann.get("information_note") or INFORMATION_HEAD)
        out += information_lines(ann["information"])
    if confirm is None:
        out.append(f"Plan digest {ann['plan']}: confirmed only by {confirmed_by or 'the agent that applies'}.")
        return out
    out.append("To delete exactly this set, run:")
    out.append(f"  {confirm}")
    return out


# --------------------------------------------------------------------------- run


def _seconds(var: str, default: float) -> float:
    """``$var`` as a finite number of seconds greater than zero, else the default when unset (R2C-C4)."""
    raw = os.environ.get(var)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value <= 0:
        raise WtaUsageError(f"{var}={raw!r} is not a finite number of seconds greater than 0 "
                            f"(unset it for the default {default:g}s)")
    return value


def passthrough_deadline() -> float:
    """Seconds ``skt wta <verb>`` waits for wta: ``$SKT_WTA_TIMEOUT``, else :data:`WTA_TIMEOUT` (R2D-C3)."""
    return _seconds("SKT_WTA_TIMEOUT", WTA_TIMEOUT)


def _collect(proc: subprocess.Popen, timeout: float | None, grace: float = POST_EXIT_GRACE,
             cap: int = OUTPUT_CAP) -> tuple[str, bytes, bytes]:
    """Read ``proc``'s piped output until it closes, within ONE deadline. Returns ``(state, stdout, stderr)``.

    ``state``: ``exited`` -- wta exited and its pipes closed; ``timeout`` -- wta
    had not exited by the deadline; ``held`` -- wta exited but a process it
    started still held a pipe ``grace`` seconds later (R2D-C3, R2C-C7);
    ``overflow`` -- stdout passed ``cap``. In every state but ``exited`` wta's
    process group is killed and the pipes closed. One thread, no reader left
    blocked on a pipe.
    """
    import selectors

    sel = selectors.DefaultSelector()
    bufs: dict[int, bytearray] = {}
    for pipe in (proc.stdout, proc.stderr):
        if pipe is not None:
            sel.register(pipe.fileno(), selectors.EVENT_READ)
            bufs[pipe.fileno()] = bytearray()
    out_fd = proc.stdout.fileno() if proc.stdout is not None else None
    err_fd = proc.stderr.fileno() if proc.stderr is not None else None
    end = math.inf if timeout is None else time.monotonic() + timeout
    exited = False
    state = None
    try:
        while sel.get_map():
            now = time.monotonic()
            if not exited and proc.poll() is not None:
                exited = True
                end = min(end, now + grace)
            left = end - now
            if left <= 0:
                state = "held" if exited else "timeout"
                break
            for key, _ in sel.select(timeout=min(left, 0.1)):
                data = os.read(key.fd, 65536)
                if not data:
                    sel.unregister(key.fd)
                    continue
                bufs[key.fd] += data
                if key.fd == out_fd and len(bufs[key.fd]) > cap:
                    state = "overflow"
                    break
            if state:
                break
        if state is None:
            try:
                proc.wait(timeout=max(0.0, end - time.monotonic()) if math.isfinite(end) else None)
                state = "exited"
            except subprocess.TimeoutExpired:
                state = "timeout"
    finally:
        sel.close()
    if state != "exited":
        _kill_group(proc)
    stdout = bytes(bufs.get(out_fd, b"")) if out_fd is not None else b""
    stderr = bytes(bufs.get(err_fd, b"")) if err_fd is not None else b""
    return state, stdout, stderr


def _not_answered(state: str, verb: str, proc: subprocess.Popen, timeout: float | None, what: str) -> dict:
    """The client case for a run :func:`_collect` stopped."""
    if state == "overflow":
        return _failure("SKM-WTA-NOT-JSON", f"wta {verb} wrote more than {OUTPUT_CAP} bytes on stdout; it was stopped")
    if state == "held":
        return _failure("SKM-WTA-TIMEOUT", f"wta {verb} exited {proc.returncode}, but a process it started still "
                        f"holds its output; skt stopped waiting {POST_EXIT_GRACE:g}s later and killed wta's group")
    return _failure("SKM-WTA-TIMEOUT", f"wta {verb} did not answer within {timeout:.3g}s{what}; it and every "
                    "process in its group were killed", timed_out=True)


def run_json(wta: Wta, argv: list[str], timeout: float | None = None,
             catalog: dict[str, tuple[str, str]] | None = None) -> dict:
    """Run one wta verb and decode its JSON document.

    A process that does not answer with a complete wta document is returned as
    ``{"skt_error": <what happened>, "client_case": <SKM-WTA id>}`` -- never as
    an empty "ok" (MRC-46, R2B-C11; MRC-48):

    * could not start -- SKM-WTA-UNAVAILABLE;
    * timed out (or the budget was spent before it could start), or exited while
      a process it started still held its output -- SKM-WTA-TIMEOUT;
    * everything else :func:`decode_answer` says (with ``catalog``: its meaning too).

    Both pipes are read as bytes and decoded with ``errors="replace"``: a
    non-UTF-8 byte on stderr never loses a valid document (R2C-C3).

    The process runs in its own session with no stdin, and a timeout kills that
    whole process group: wta (or the uv in front of it) and anything it started,
    so nothing outlives the answer skt stopped waiting for (step-2 review C3).
    A ``timeout`` of zero or less means the caller's budget is already spent:
    wta is not started at all. Nor is a destructive verb on a wta that predates
    announce-then-confirm (:func:`older_engine`, R2F-C4): it would delete on the first run.
    """
    verb = argv[0] if argv else "?"
    if timeout is not None and timeout <= 0:
        return _failure("SKM-WTA-TIMEOUT", f"wta {verb} not run: no time left in the budget", timed_out=True)
    older = older_engine(wta, argv, catalog)
    if older:
        # R2F-C4: the older-engine guard is here, under every caller, not only in the front doors.
        return _failure("SKM-WTA-UNAVAILABLE", older)
    cmd, env = wta.command(argv)
    try:
        proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True)
    except OSError as exc:
        return _failure("SKM-WTA-UNAVAILABLE", f"wta {verb} could not start: {exc}")
    state, stdout, stderr = _collect(proc, timeout)
    if state != "exited":
        return _not_answered(state, verb, proc, timeout, "")
    return decode_answer(stdout, stderr, proc.returncode, argv, catalog)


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


def refusal_lines(doc: dict, catalog: dict[str, tuple[str, str]]) -> list[str]:
    """The human lines for a refused or error answer: a headline, then per case its id, title,
    subject, detail and remedy. Nothing was deleted on a refusal (WTA-HOME-NESTED, MRC-53)."""
    verb, outcome = doc.get("verb"), doc.get("outcome")
    nothing = " -- nothing was deleted" if outcome == "refused" else ""
    out = [f"wta {verb} {outcome} (exit {doc.get('exit_code')}){nothing}:"]
    for case in doc.get("cases") or []:
        if not isinstance(case, dict) or case.get("id") not in catalog:
            continue  # an unknown case was already said, with skt's remedy
        title = case.get("title") or ""
        out.append(f"  {case['id']}" + (f": {title}" if title else "")
                   + (f" -- {case['subject']}" if case.get("subject") else ""))
        if case.get("detail"):
            out.append(f"    detail: {case['detail']}")
        if case.get("remedy"):
            out.append(f"    remedy: {case['remedy']}")
    return out


def _say_unknown(case: dict, catalog: dict[str, dict] | None) -> None:
    """A case this home's catalog lacks: what wta said, ITS remedy labelled as wta's, then skt's re-pin remedy."""
    entry = client_case("SKM-WTA-UNKNOWN-CASE", "", catalog=catalog)
    subject = f" -- {case['subject']}" if case.get("subject") else ""
    print(f"SKM-WTA-UNKNOWN-CASE: wta reported {case.get('id')} ({case.get('class')}){subject}", file=sys.stderr)
    if case.get("detail"):
        print(f"  detail: {case['detail']}", file=sys.stderr)
    if case.get("remedy"):
        print(f"  wta's remedy: {case['remedy']}", file=sys.stderr)
    print(f"  remedy: {entry['remedy']}", file=sys.stderr)


def passthrough(argv: list[str], start: str | Path = ".", prefix: tuple[str, ...] = ("skt", "wta")) -> int:
    """``skt wta <verb> ...``: run the home's wta and answer with what it answered -- if it did.

    wta's stderr is passed through as it is written; it gets no stdin, so nothing
    it runs can wait on an answer. Its stdout is read within ONE deadline
    (:func:`passthrough_deadline`, R2D-C3): at the deadline wta's whole process
    group is killed, and once wta has exited skt waits at most
    :data:`POST_EXIT_GRACE` for a process it started to let go of its output. The
    answer is checked as ``skt status`` checks it, meaning included
    (:func:`decode_answer`, R2D-C1): a complete document for the verb run is
    printed unchanged and its ``exit_code`` is ours (a refusal keeps 20 and its
    case) -- except that a case this home's catalog lacks is never 0
    (SKM-WTA-UNKNOWN-CASE, 21). Anything else is its SKM-WTA client case on
    stderr, with skt's remedy, exit 21.

    An announcement (outcome ``announced``, or a refusal such as
    WTA-PLAN-CHANGED that carries a new one) is rendered on stderr, ending with
    the exact command that confirms it (:func:`confirm_command` with ``prefix``).
    Every case wta reported on an ok or announced answer is printed too: a warning
    such as WTA-PRUNE-SIBLING-KEPT on an announcement reaches stderr (R2E-C5).

    A destructive verb (:data:`ANNOUNCING_VERBS`) is run only on a wta of
    announce-then-confirm -- its catalog has :data:`ANNOUNCE_MARK`. An older wta
    deletes on the first run, so skt refuses it before starting it, exactly as
    ``skt close-out`` does (R2E-C6).
    """
    home = _session_home(start)
    try:
        wta = locate(home)
    except WtaNotFound as err:
        print(err.message(), file=sys.stderr)
        return CLIENT_EXIT
    try:
        deadline = passthrough_deadline()
    except WtaUsageError as exc:
        print(f"skt wta: usage: {exc}", file=sys.stderr)
        return USAGE_EXIT
    clients = _client_catalog(wta)
    try:
        catalog = catalog_meaning(wta.catalog())
    except Exception as exc:  # noqa: BLE001 -- a catalog that will not load is said, not guessed past
        _say_client_case("SKM-WTA-DISAGREES", f"wta catalog unreadable: {exc}", clients)
        return CLIENT_EXIT
    verb = argv[0] if argv else "?"
    older = older_engine(wta, argv, catalog, " ".join(prefix))
    if older:
        _say_client_case("SKM-WTA-UNAVAILABLE", older, clients)
        return CLIENT_EXIT
    refused = _lifecycle_refusal(wta, argv, deadline, catalog)
    if refused:
        print("\n".join(refused), file=sys.stderr)
        return 4
    cmd, env = wta.command(argv)
    try:
        proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                start_new_session=True)
    except OSError as exc:
        _say_client_case("SKM-WTA-UNAVAILABLE", f"could not start {cmd[0]}: {exc}", clients)
        return CLIENT_EXIT
    try:
        state, stdout, _ = _collect(proc, deadline)
    except KeyboardInterrupt:
        _kill_group(proc)
        raise
    if state != "exited":
        doc = _not_answered(state, verb, proc, deadline, " (SKT_WTA_TIMEOUT)")
        _say_client_case(doc["client_case"], doc["skt_error"], clients)
        return CLIENT_EXIT
    doc = decode_answer(stdout, None, proc.returncode, argv, catalog)
    if "skt_error" in doc:
        _say_client_case(doc["client_case"], doc["skt_error"], clients)
        return CLIENT_EXIT
    sys.stdout.write(_text_of(stdout))
    sys.stdout.flush()
    for case in unknown_cases(doc, catalog):
        _say_unknown(case, clients)
    if doc["outcome"] in ("ok", "announced"):
        # A warning on a completed verb is reported, not a failure: WTA-BRANCH-KEPT (a
        # branch moved after the announce and was kept) leaves the exit 0 (MRC-50). On an
        # announcement too: WTA-PRUNE-SIBLING-KEPT is not only in the JSON (R2E-C5).
        for case in doc.get("cases") or []:
            if isinstance(case, dict) and case.get("id") in catalog:
                subject = f" {case['subject']}" if case.get("subject") else ""
                detail = f" — {case['detail']}" if case.get("detail") else ""
                print(f"wta {verb} reported {case['id']}{subject}{detail}", file=sys.stderr)
    else:
        # MRC-54: a refusal or error is said in words too, one block per case -- WTA-HOME-NESTED
        # names each nested home, unplanned worktree or unreadable directory, so every subject
        # and detail is printed, never only the JSON on stdout.
        for line in refusal_lines(doc, catalog):
            print(line, file=sys.stderr)
    try:
        ann = announcement_of(doc["result"])
    except _Unreadable as exc:  # only an announced outcome must carry one; decode checked that
        ann = None
        print(f"skt wta: the {doc['outcome']} answer carries an announcement skt cannot read: {exc}", file=sys.stderr)
    if ann is not None:
        confirm = confirm_command(list(prefix), argv, ann["plan"])
        for line in announcement_lines(doc["verb"], ann, confirm, doc["outcome"]):
            print(line, file=sys.stderr)
    return exit_code_for(doc, catalog)


def _lifecycle_refusal(wta: Wta, argv: list[str], deadline: float, catalog: dict) -> list[str]:
    """Why a project plugin stops ``wta close-out --worktree <path>``, or [] (:mod:`skt.lifecycle`).

    ``check`` runs for the announcement and the confirm. ``release`` runs only when wta still
    announces the plan being confirmed; otherwise nothing is released and wta is not asked to delete.
    """
    if destructive_verb(argv) != "close-out":
        return []
    given: dict[str, str] = {}
    for i, (_verb, token, option) in enumerate(_resolved(argv)):
        if option in ("--worktree", "--plan"):
            given[option] = token.split("=", 1)[1] if "=" in token else argv[i + 1] if i + 1 < len(argv) else ""
        elif option:
            given[option] = ""
    if not given.get("--worktree") or "--help" in given:
        return []
    from . import lifecycle

    gate = lifecycle.Gate(given["--worktree"])
    if not gate:
        return []
    refused = gate.run("check")
    if refused or "--yes" not in given or not given.get("--plan") or "--check" in given:
        return refused
    doc = run_json(wta, ["close-out", "--worktree", given["--worktree"]], timeout=deadline, catalog=catalog)
    if "skt_error" in doc:
        return [f"{doc['client_case']}: {doc['skt_error']}", "Nothing was released or deleted."]
    if doc["outcome"] != "announced":
        return [*refusal_lines(doc, catalog), "Nothing was released or deleted."]
    if doc["result"]["plan"] != given["--plan"]:
        return [f"The deletion set is now plan {doc['result']['plan']}, not {given['--plan']}. Nothing was released "
                "or deleted. Run the command without --yes and --plan to review it."]
    return gate.run("release")


def close_out(argv: list[str], start: str | Path = ".") -> int:
    """``skt close-out [--worktree <path> | --home <home>] [--yes --plan <digest>]`` (design §2.2).

    ``wta close-out`` through :func:`passthrough`: without ``--yes --plan`` wta
    deletes nothing and announces the set; skt prints it with the command that
    confirms it, exit 0, and returns. Never a prompt. Only a wta of
    announce-then-confirm is driven (its catalog has WTA-PLAN-REQUIRED): an
    older wta's ``close-out`` deletes on the first run, so skt refuses it.
    """
    usage = "usage: skt close-out (--worktree <path> | --home <home>) [--yes --plan <digest>]"
    if argv in (["-h"], ["--help"]):
        print(usage)
        return 0
    if not any(a in ("--worktree", "--home") or a.startswith(("--worktree=", "--home=")) for a in argv):
        print(usage, file=sys.stderr)
        return USAGE_EXIT
    home = _session_home(start)
    try:
        wta = locate(home)
    except WtaNotFound as err:
        print(err.message(), file=sys.stderr)
        return CLIENT_EXIT
    try:
        announces = ANNOUNCE_MARK in catalog_meaning(wta.catalog())
    except Exception:  # noqa: BLE001
        announces = False
    if not announces:
        _say_client_case("SKM-WTA-UNAVAILABLE", _predates(wta, "skt close-out"), _client_catalog(wta))
        return CLIENT_EXIT
    return passthrough(["close-out", *argv], start=start, prefix=("skt",))


def older_engine(wta: Wta, argv: list[str], catalog: dict | None = None, prefix: str = "wta") -> str | None:
    """Why ``wta <argv>`` must not be started, or None: it runs a destructive verb on a wta whose
    catalog lacks :data:`ANNOUNCE_MARK` (or cannot be read) -- an older wta that deletes on the
    first run (R2E-C6). Every path that starts wta asks this (R2F-C4): :func:`run_json` (status,
    and any later caller) as well as the passthrough and ``skt close-out``.
    """
    destructive = destructive_verb(argv)
    if not destructive:
        return None
    if catalog is None:
        try:
            catalog = catalog_meaning(wta.catalog())
        except Exception:  # noqa: BLE001 -- a catalog nobody can read is not trusted to announce
            catalog = {}
    if ANNOUNCE_MARK in catalog:
        return None
    return _predates(wta, f"{prefix} {destructive}")


def _predates(wta: Wta, command: str) -> str:
    """Why skt will not run a destructive verb on ``wta`` (R2E-C6): it would delete on the first run."""
    return (f"{command}: this home's wta ({wta.root}, version {wta.version() or 'unknown'}) predates "
            f"announce-then-confirm (its catalog has no {ANNOUNCE_MARK}); it would delete on the first run, "
            "so skt does not run it")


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
    """``WTA-WT-LOCKED`` -> ``WT``: the area a case id names."""
    parts = case_id.split("-")
    return parts[1] if len(parts) > 2 and parts[0] == "WTA" else ""


@dataclass
class _Probe:
    """What the status probe has learned so far, from every wta call it made."""

    catalog: dict[str, tuple[str, str, str]]  # case id -> (class label, remedy, severity label)
    items: list[dict]
    error_cases: list[dict]
    client: dict[str, dict] | None = None  # the catalog's client cases, when it has them
    information: list[dict] | None = None  # git's own status lines from announcements (MRC-50)
    # Every close-out that did not answer `announced` (R2E-C3): its information is not
    # "nothing to delete", it is unknown.
    unannounced: list[str] | None = None
    # R2F-C1: every entry of every announced deletion set -- worktrees, branches, stores,
    # records, directories (the home itself) -- so status never calls a non-empty set "nothing".
    deletes: list[dict] | None = None

    def remedy(self, case_id: str, **fill: str) -> str:
        return _fill(self.catalog.get(case_id, ("", "", ""))[1], **fill)

    def fail(self, case_id: str, detail: str, source: str) -> None:
        """A call that gave no outcome: a typed client case, never a bare string (R2B-C11)."""
        self.error_cases.append(client_case(case_id, detail, subject=f"wta {source}", source=source,
                                            catalog=self.client))

    def shown(self, case_id: str, outcome: object) -> bool:
        """The status filter (:data:`SHOWN_AREAS`): dropped only when the catalog says harmless."""
        if outcome not in ("ok", "announced"):  # an announcement completed too (MRC-52)
            return True
        known = self.catalog.get(case_id)
        if known is None or _area(case_id) in SHOWN_AREAS:
            return True
        klass, _remedy, severity = known
        return not (klass in HARMLESS_CLASSES and severity in HARMLESS_SEVERITIES)

    def classify(self, doc: dict, source: str) -> None:
        """Sort one document's cases into at-risk items and could-not-answer error cases.

        Every case :meth:`shown` keeps is reported with its remedy (MRC-46, R2B-C1/C2):

        * an id this home's catalog lacks -- an error case naming SKM-WTA-UNKNOWN-CASE;
        * an ``error``-class case, or a refusal the catalog rates
          ``refuses-valid-use``/``confusing`` (USAGE-INVALID, NOT-INSTALLED, ...: the
          check did not run) -- an error case: wta could not answer;
        * every other case -- a case named (wta judges no work: never a risk verdict, MRC-50).

        A non-ok outcome with no case at all is SKM-WTA-DISAGREES.
        """
        outcome = doc.get("outcome")
        cases = _items_of(doc.get("cases"), f"wta {source}: cases")
        for c in cases:
            c = _mapping(c, f"wta {source}: a case")
            cid = c.get("id")
            if not isinstance(cid, str) or not cid:
                raise _Unreadable(f"wta {source}: a case has no id")
            if not self.shown(cid, outcome):
                continue
            known = self.catalog.get(cid)
            entry = {"case": cid, "subject": str(c.get("subject") or ""), "detail": str(c.get("detail") or ""),
                     "remedy": str(c.get("remedy") or (known[1] if known else "")), "source": source}
            if known is None:
                # skt's re-pin remedy, not wta's: skt cannot read this case. wta's is kept, labelled.
                unknown = client_case("SKM-WTA-UNKNOWN-CASE", "", catalog=self.client)
                self.error_cases.append({**entry, "client_case": "SKM-WTA-UNKNOWN-CASE",
                                         "why": f"SKM-WTA-UNKNOWN-CASE: {unknown['title']}",
                                         "remedy": unknown["remedy"], "wta_remedy": str(c.get("remedy") or "")})
            elif known[0] == "error" or (known[0] == "refusal" and known[2] in HARMLESS_SEVERITIES):
                self.error_cases.append(entry)
            else:
                self.items.append(entry)
        if outcome in ("refused", "error") and not cases:
            self.fail("SKM-WTA-DISAGREES", f"wta {source} answered {outcome!r} with no case", source)
        if outcome == "announced":
            ann = announcement_of(doc.get("result"), required=True)
            if self.information is None:
                self.information = []
            self.information += [{**i, "source": source} for i in ann["information"]]
            if self.deletes is None:
                self.deletes = []
            self.deletes += [{**d, "source": source} for d in deletion_rows(ann)]


def _deadline_left(end: float) -> float:
    return end - time.monotonic()


def status_budget() -> float:
    """Seconds every wta call of one `skt status` shares: ``$SKT_STATUS_WTA_BUDGET``, else the default.

    An override must be a finite number of seconds greater than zero; anything
    else (``inf``, ``nan``, ``0``, ``soon``) is a usage error naming the variable
    -- never silently the default, never an OverflowError later (R2C-C4).
    """
    return _seconds("SKT_STATUS_WTA_BUDGET", STATUS_BUDGET)


def risky_worktrees(home: Path, budget: float | None = None) -> dict:
    """Ask the home's wta what a close-out would delete, and show git's status lines as information.

    MRC-49's wta judges no work: a destructive verb run without ``--yes --plan``
    deletes nothing and ANNOUNCES the set, with git's own ``status --short`` and
    ``log --oneline @{u}..`` per worktree. Status runs only calls that delete
    nothing and take no lock (design announce-then-delete §3, `skt status` row):

    * ``wta close-out --home <home>`` -- the session's home, announced;
    * ``wta list --store <project>`` when the home sits in a git checkout
      (``<repo>/.skill-manager``): the project repository's worktrees --
      missing, locked, unreadable refs and records -- then
      ``close-out --worktree <path>`` for each one but the main checkout,
      announced.

    git's lines are ``information``, never "at risk". A wta whose catalog lacks
    WTA-PLAN-REQUIRED predates announce-then-confirm: status does not run its
    close-out at all (``not_checked``), since without ``--check`` -- which
    MRC-49 made a usage error (DEF-MRC49-003) -- an older close-out acts.

    Every case is filtered by :meth:`_Probe.shown` -- not an allow-list of
    risky ids (R2B-C1/C2) -- and reported with its remedy. ``move-detect`` is
    NOT run: it takes wta's store lock.

    Every call shares ONE budget (:func:`status_budget`). A call that gives no
    outcome -- not started, timed out, crashed, not JSON, a contradicting
    document -- is a typed client case (``SKM-WTA-*``, R2B-C11) in
    ``error_cases``; ``error`` joins their details.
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
    meaning = {cid: (k[0], k[2]) for cid, k in catalog.items()}
    # MRC-50: only a wta of announce-then-confirm (its catalog has WTA-PLAN-REQUIRED)
    # is asked anything: its close-out without --yes deletes nothing. An older one's
    # close-out acts, and its read-only --check is gone, so it is not run at all.
    if "WTA-PLAN-REQUIRED" not in catalog:
        return {"wta": str(wta.root), "error": None, "items": [], "error_cases": [],
                "not_checked": "this home's wta predates announce-then-confirm (MRC-49), and status will not run "
                               "an older close-out; re-pin skill-manager (skill-manager home shims)"}
    end = time.monotonic() + seconds
    probe = _Probe(catalog, [], [], client)

    def call(argv: list[str]) -> dict:
        doc = run_json(wta, argv, _deadline_left(end), meaning)
        if doc.get("timed_out") or ("skt_error" in doc and _deadline_left(end) <= 0):
            what = " ".join(a for a in argv if a not in ("--home", "--store", "--worktree"))
            return _failure("SKM-WTA-TIMEOUT", f"wta {what} not answered within the status budget of "
                            f"{seconds:g}s (SKT_STATUS_WTA_BUDGET)", timed_out=True)
        return doc

    project = home.parent
    # Every call is started as soon as it can be: the home's close-out (the
    # costly one -- it judges every file and checkout of the home) runs while
    # the project's list and then its detached checks run beside it, so it
    # cannot eat the budget the cheap calls need.
    home_argv = ["close-out", "--home", str(home)]
    with ThreadPoolExecutor(max_workers=5) as pool:
        home_co = pool.submit(call, home_argv)
        if (project / ".git").exists():
            try:
                _read_list(call(["list", "--store", str(project)]), project, probe, call, pool)
            except _Unreadable as exc:
                probe.fail("SKM-WTA-DISAGREES", f"wta list answered a document skt cannot read: {exc}", "list")
        co = home_co.result()
    _take(probe, co, "close-out")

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
            "error_cases": probe.error_cases, "budget_s": seconds, "announces": True,
            "information": probe.information or [], "unannounced": probe.unannounced or [],
            "deletes": probe.deletes or []}


def _take(probe: _Probe, doc: dict, source: str) -> None:
    """Fold one close-out answer into the probe: its client failure, or every case it shows.

    Status sends no ``--yes``, so a close-out that did not answer ``announced`` -- a
    failure, a refusal, or an ``ok`` (which :func:`document_problem` already makes
    SKM-WTA-DISAGREES) -- is recorded in ``unannounced``: what it would delete is not
    known, never "nothing" (R2E-C3).
    """
    if "skt_error" in doc or doc.get("outcome") != "announced":
        probe.unannounced = [*(probe.unannounced or []), source]
    if "skt_error" in doc:
        probe.fail(doc.get("client_case") or "SKM-WTA-CRASHED", doc["skt_error"], source)
        return
    try:
        probe.classify(doc, source)
    except _Unreadable as exc:
        probe.fail("SKM-WTA-DISAGREES", f"wta close-out answered a document skt cannot read: {exc}", source)


def _read_list(doc: dict, project: Path, probe: _Probe, call, pool: ThreadPoolExecutor) -> None:
    if "skt_error" in doc:
        probe.fail(doc.get("client_case") or "SKM-WTA-CRASHED", doc["skt_error"], "list")
        return
    probe.classify(doc, "list")
    if "result" not in doc:
        raise _Unreadable("no result")
    result = _mapping(doc["result"], "result")
    store = str(result.get("store") or project)
    if doc.get("outcome") != "ok":
        return
    others: list[str] = []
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
        if w.get("state") != "missing" and Path(path).resolve() != project.resolve():
            others.append(path)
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
    # Every project worktree but the main checkout, announced (deletes nothing):
    # its git status lines are information (design §3, `skt status` row).
    docs = list(pool.map(lambda p: call(["close-out", "--worktree", p]), others))
    for path, co in zip(others, docs):
        _take(probe, co, f"close-out --worktree {path}")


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

    git's lines from wta's announcements are information, never a verdict:
    status never says "none at risk" (MRC-50). Every case is printed with its
    id and remedy.
    """
    if block is None:
        return []
    if block.get("not_checked"):
        return [f"worktrees  not checked ({block['not_checked']})"]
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
    # wta judges no work (MRC-49): git's lines are information, and a case it names
    # is a case, never a risk verdict -- status never says "none at risk" (MRC-50).
    lines += _deletion_block(block.get("deletes") or [])
    lines += _information_block(block.get("information") or [], block.get("unannounced") or [],
                                bool(block.get("deletes")),
                                sum(1 for d in block.get("deletes") or [] if _alarmed(d)))
    if items:
        lines.append(f"worktrees  {len(items)} case(s) named (wta) — explain any with: skt wta explain <case>")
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
            if e.get("wta_remedy"):
                lines.append(f"    wta's remedy: {e['wta_remedy']}")
            if e.get("remedy"):
                lines.append(f"    remedy: {e['remedy']}")
        if len(error_cases) > MAX_TEXT_RISKY:
            lines.append(_more(error_cases[MAX_TEXT_RISKY:]))
    elif block.get("error"):
        lines.append(f"worktrees  wta could not answer: {block['error']}")
    return lines


MAX_INFO_LINES = 4


def _deletion_block(deletes: list[dict]) -> list[str]:
    """What the announced close-outs would delete, every kind (R2F-C1): read from the deletion
    set, not from the information block, which lists only present worktrees."""
    if not deletes:
        return []
    counts: dict[str, int] = {}
    for d in deletes:
        counts[d["kind"]] = counts.get(d["kind"], 0) + 1
    plural = {"directory": "directories", "branch": "branches", "inside:repository": "inside:repositories"}
    summary = ", ".join(f"{n} {k if n == 1 else plural.get(k, k + 's')}" for k, n in counts.items())
    out = [f"worktrees  a close-out would delete {len(deletes)} item(s), as announced (nothing was deleted): "
           f"{summary}"]
    # R2H-C3: a row with an alarm is never cut. The first MAX_TEXT_RISKY rows are shown, and
    # every alarmed row after them; only quiet rows are counted in "… +N more".
    shown = [d for n, d in enumerate(deletes) if n < MAX_TEXT_RISKY or _alarmed(d)]
    out += [f"  {'!! ' if _alarmed(d) else ''}{d['kind']:<9} {d['what']}  [wta {d['source']}]" for d in shown]
    if len(deletes) > len(shown):
        out.append(f"  … +{len(deletes) - len(shown)} more, none with an alarm (skt status --json for every one)")
    alarmed = sum(1 for d in deletes if _alarmed(d))
    if alarmed:
        out.append(f"  !! {alarmed} of them hold work git reports (uncommitted, unpushed, or commits on no "
                   "remote-tracking ref) or are used from outside: confirming deletes it")
    return out


def _alarmed(row: dict) -> bool:
    return bool(row.get("alarms")) or "; !! " in str(row.get("what", ""))


def deletion_rows(ann: dict) -> list[dict]:
    """Every entry of an announcement's deletion set as ``{"kind", "what"}``, in the announcement's order."""
    states = {st["store"]: store_state_alarms(st) for st in ann.get("store_states") or []}
    return ([{"kind": "worktree", "what": w["path"] + (" (missing)" if w["missing"] else "")
              + (f" ({ws})" if ws else "") + "".join(f"; !! {a}" for a in wa), "alarms": len(wa)}
             for w in ann["worktrees"] for ws, wa in [worktree_state(w)]]
            + [{"kind": "branch", "what": f"{b['ref']} at {b['sha']}" + (f"; !! {alarm}" if alarm else ""),
                "alarms": int(bool(alarm))} for b in ann["branches"] for alarm in [_branch_alarm(b)]]
            + [{"kind": "store", "what": st + "".join(f"; !! {a}" for a in states.get(st, [])),
                "alarms": len(states.get(st, []))} for st in ann["stores"]]
            + [{"kind": "store", "what": st + "".join(f"; !! {a}" for a in al), "alarms": len(al)}
               for st, al in states.items() if st not in ann["stores"]]
            + [{"kind": "record", "what": f"home {r['home_id']}"} for r in ann["records"]]
            + [{"kind": "directory", "what": d} for d in ann["directories"]]
            # MRC-56: what is inside each deleted directory goes with it; each is a row too.
            + [{"kind": f"inside:{i['kind']}", "what": i["path"] + (f" ({w})" if w else "")
                + "".join(f"; !! {a}" for a in al)
                + "".join(f"; outside user: {_user_text(u)}" for u in i["users"]), "alarms": len(al)}
               for e in ann.get("inside") or [] for i in e["items"] for w, al in [_state(i)]])


def _information_block(info: list[dict], unannounced: list[str] | None = None,
                       deletes: bool = False, alarmed: int = 0) -> list[str]:
    """git's own status lines per worktree, from wta's announcements: information, never a verdict (MRC-50).

    "Nothing a close-out would delete" is said only when every close-out status ran
    answered ``announced`` (R2E-C3) AND every announced deletion set is empty (R2F-C1):
    information lists only present worktrees, while the set also holds the home's
    directory, missing worktrees, branches, stores and records.
    """
    missing = list(unannounced or [])
    if not info:
        if missing:
            return [f"worktrees  information: not known -- {len(missing)} close-out(s) gave no announcement skt can read "
                    f"({', '.join(missing)}); see below. This is not \"nothing to delete\"."]
        if deletes:
            return ["worktrees  information: no present worktree, so no git status to show (the set above is "
                    "still deleted on confirm)"]
        return ["worktrees  information: no worktree announced (nothing a close-out would delete)"]
    busy = [i for i in info if i.get("status") or i.get("unpushed")]
    head = (f"worktrees  information only, not a guarantee (git's own status; wta judges nothing): "
            f"{len(info)} worktree(s)"
            + (f"; incomplete: {len(missing)} close-out(s) gave no announcement skt can read ({', '.join(missing)})" if missing else ""))
    if not busy:
        if alarmed:
            # R2H-C3: never "nothing uncommitted and nothing unpushed" beside an alarmed row.
            return [head, "  their own git status lines are empty, but "
                    f"{alarmed} item(s) in the set above carry !!: that work is deleted on confirm"]
        return [head, "  git reports nothing uncommitted and nothing unpushed in any of them, and no item in "
                "the set carries an alarm"]
    return [head, *information_lines(busy[:MAX_TEXT_RISKY], limit=MAX_INFO_LINES)] + (
        [f"  … +{len(busy) - MAX_TEXT_RISKY} more worktree(s) (skt status --json for every line)"]
        if len(busy) > MAX_TEXT_RISKY else [])


# --------------------------------------------------------------------------- cli


HELP = """\
usage: skt wta <verb> [args...]          run the home's wta (exit code is its document's)
       skt wta explain <case> [--json]   print one catalog entry, or a client case SKM-WTA-*
       skt wta --where                   which wta this home uses, and why
       skt close-out (--worktree <path> | --home <home>) [--yes --plan <digest>]

Announce, then confirm: a destructive verb (close-out, release, remove) run
without `--yes --plan <digest>` deletes nothing and answers `announced`, exit
0. skt prints the set, the warning and git's status lines (information, not a
guarantee) on stderr, ending with the exact command that confirms. skt never
prompts and never waits; wta gets no stdin and at most SKT_WTA_TIMEOUT seconds
(default 600).

The worktree engine. Every wta outcome is one JSON document:
  {"wta":1,"verb","outcome","exit_code","cases":[{"id","class","severity",
   "title","subject","detail","remedy"}],"result"}
Exit codes: 0 ok, 20 refused, 21 error (the document's, printed unchanged).
skt checks the document as skt status does, its meaning against the catalog
included; 21 is also skt's when wta gave no outcome it can trust: a client
case SKM-WTA-UNAVAILABLE, -TIMEOUT, -CRASHED, -NOT-JSON, -DISAGREES or
-UNKNOWN-CASE, printed on stderr with its remedy. 2: explain was given an id
that is not a case, or SKT_WTA_TIMEOUT is not a number of seconds > 0.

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
