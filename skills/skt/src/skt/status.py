"""`skt status` — the startup report. Local disk only; no network.

The artifact dimension here is READ BACK, never measured. `skt check`'s
live path is the one place that spawns the CLI, and this command runs
first in the SessionStart hook and on every orientation request — so
measuring here would put a second process spawn in front of every
session for a number the next line of the same hook is about to
produce. What it prints is the counts `skt check` recorded, with their
age attached so a reader can see how old they are.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import time
import tomllib
from pathlib import Path

from . import context as ctx_mod
from . import homes
from . import monorepo
from . import wta as wta_mod

# 2: the report gained `artifacts`, read back from the check record.
# 3: the report gained `cli`, read back the same way. The version of
# skill-manager a session is running is orientation, not a warning: it
# belongs on the status line whether or not it is behind, because "which
# binary am I" is a question an agent has to answer before any of the
# other lines mean anything. `skt check` is what escalates a stale one to
# a notification.
# 4: the report gained `cache` (MRC-11), read from two files in the home.
# 5: the report gained `mono_repos` (MRC-14), one row per mono-repo the home
# holds, read from the derived file skill-manager writes for each
# (`<home>/cache/mono-repos/<repo>.json`). An empty list for a home with none.
# 6: the report gained `worktrees` (MRC-33): what the home's wta names in the
# session's home, as skt.wta reports it. MRC-46 widened what it holds (every
# case the catalog does not rate harmless, and typed SKM-WTA-* client cases in
# `error_cases`) without changing its keys, so the version stays 6.
# 7: MRC-50. wta judges no work since MRC-49: `worktrees` gained `information`
# (git's own status lines from wta's announcements, never "at risk"),
# `announces` and `not_checked` (SKT_STATUS_WTA=off, or a wta older than
# announce-then-confirm), and lost `advisories` and `fast` (MRC-47's
# `close-out --check --fast`, now a usage error).
SCHEMA_VERSION = 7
MAX_TEXT_UNITS = 15
# `MAX_TEXT_UNITS`' rule applied to the new dimension: the startup report is
# injected into every session, so the artifact line names a few and counts
# the rest.
MAX_TEXT_ARTIFACTS = 4


def read_artifact_counts(home: Path) -> dict | None:
    """The `artifacts` block `skt check` last recorded, or None.

    One file read and no subprocess — the same file `check --cached`
    serves from, read the same way. Deliberately NOT gated on the record's
    TTL: an artifact count that is fifteen minutes old is still a count,
    and the age goes on the line so nobody has to assume otherwise.
    """
    try:
        raw = json.loads((home / "cache" / "skt-check.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None
    block = raw.get("artifacts")
    if not isinstance(block, dict):
        return None  # a record written before ARTI-10 has no artifact half
    block = dict(block)
    block["measured_at"] = raw.get("checked_at")
    block["age_seconds"] = max(0, int(time.time() - (raw.get("checked_at") or 0)))
    return block


def read_cli_version(home: Path) -> dict | None:
    """The `cli` block `skt check` last recorded, or None.

    Same contract as {@link read_artifact_counts}: one file read, no
    subprocess, and not gated on the TTL. A version fifteen minutes old is
    still the version -- the binary does not change while nobody upgrades
    it -- and the age rides on the line for the case where somebody just
    did.
    """
    try:
        raw = json.loads((home / "cache" / "skt-check.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None
    block = raw.get("cli")
    if not isinstance(block, dict):
        return None  # a record written before schema 5 has no cli half
    block = dict(block)
    block["age_seconds"] = max(0, int(time.time() - (raw.get("checked_at") or 0)))
    return block


#: The classes `skill-manager cache apply` reshapes, in its order. `units`
#: is always the home's own and `repos` is moved by the repository verbs.
CACHE_CLASSES = ("skill-script", "uv-tools", "npm", "tools", "pm")

#: Every class `cache/applied-shape.json` can hold, in `cache describe`'s
#: order. The cache line reads all of them: five agreeing classes are not
#: "every class" while `units` and `repos` say otherwise (MAN2-8).
RECORD_CLASSES = CACHE_CLASSES + ("units", "repos")


def _cache_layer(table: object, profiles: dict) -> tuple[str | None, dict[str, str]]:
    """One `[cache]`-shaped table: (the profile it selects, class -> mode)."""
    if not isinstance(table, dict):
        return None, {}
    use = table.get("use") if isinstance(table.get("use"), str) else None
    modes: dict[str, str] = {}
    if use == "cheap":
        modes = {cls: "link" for cls in CACHE_CLASSES}
    elif use == "full":
        modes = {cls: "private" for cls in CACHE_CLASSES}
    elif use and isinstance(profiles.get(use), dict):
        modes = {c: m for c, m in profiles[use].items() if isinstance(m, str)}
    for cls in RECORD_CLASSES:
        if isinstance(table.get(cls), str):
            modes[cls] = table[cls]
    return use, {c: m for c, m in modes.items() if c in RECORD_CLASSES}


def read_cache(home: Path) -> dict | None:
    """What this home says about its cache classes, and what was applied.

    Two files and no subprocess. `declared` is what `home.policy.toml`
    says in the two tables the shaping commands write: `[cache]` (`cache
    set`, `cache profile`) and `[cache.creation]` (`home clone`), the
    creation-time choice winning where both name a class. `applied` is
    `cache/applied-shape.json`, which `home clone` and `cache apply`
    write. `differs` lists the classes both name with different modes:
    that is the gap `skill-manager cache apply` closes.

    NOT the whole description. The project, mono-repo and unit layers
    are resolved by `skill-manager cache describe`, which is the full
    answer; this is the part a session can read at startup for free, and
    it is the part that changes when somebody runs `cache set`.

    None when the home says nothing either way.
    """
    try:
        policy = tomllib.loads((home / "home.policy.toml").read_text())
    except (OSError, tomllib.TOMLDecodeError):
        policy = {}
    table = policy.get("cache") if isinstance(policy.get("cache"), dict) else {}
    profiles = table.get("profile") if isinstance(table.get("profile"), dict) else {}
    own_use, declared = _cache_layer(table, profiles)
    creation_use, creation = _cache_layer(table.get("creation"), profiles)
    declared.update(creation)
    try:
        raw = json.loads((home / "cache" / "applied-shape.json").read_text())
    except (OSError, ValueError):
        raw = {}
    rows = raw.get("classes") if isinstance(raw, dict) else None
    applied: dict[str, str] = {}
    applied_by: set[str] = set()
    for cls in RECORD_CLASSES:
        row = rows.get(cls) if isinstance(rows, dict) else None
        if isinstance(row, dict) and isinstance(row.get("mode"), str):
            applied[cls] = row["mode"]
            if isinstance(row.get("by"), str):
                applied_by.add(row["by"])
    if not declared and not applied:
        return None
    differs = sorted(c for c in declared if c in applied and declared[c] != applied[c])
    return {
        "profile": own_use or creation_use,
        "declared": declared,
        "applied": applied,
        "applied_by": sorted(applied_by),
        "differs": differs,
        "apply_command": f"skill-manager cache apply --home {home}" if differs else None,
    }


def _modes(modes: dict[str, str]) -> str:
    """`link (every class)` only when all seven classes are named and agree;
    otherwise `link (npm, pm), private (units)`, naming every class read."""
    by_mode: dict[str, list[str]] = {}
    for cls in RECORD_CLASSES:
        if cls in modes:
            by_mode.setdefault(modes[cls], []).append(cls)
    if len(by_mode) == 1:
        mode, classes = next(iter(by_mode.items()))
        if len(classes) == len(RECORD_CLASSES):
            return f"{mode} (every class)"
    return ", ".join(f"{mode} ({', '.join(classes)})" for mode, classes in by_mode.items())


def _cache_lines(block: dict | None) -> list[str]:
    """One line. Nothing for a home that says nothing about its cache."""
    if not block:
        return []
    parts: list[str] = []
    if block.get("profile"):
        parts.append(f"profile {block['profile']}")
    if block.get("applied"):
        parts.append(f"applied {_modes(block['applied'])}")
    elif block.get("declared"):
        parts.append(f"declared {_modes(block['declared'])}, nothing recorded as applied")
    line = "cache      " + "; ".join(parts) + " — private and reclaimable bytes: `skill-manager cache report`"
    if block.get("differs"):
        line += (
            f" — description and applied shape DIFFER for {', '.join(block['differs'])}: "
            f"run `{block['apply_command']}`"
        )
    return [line]


def _cli_lines(block: dict | None) -> list[str]:
    """One line, and it always says which binary this session runs.

    The `outdated` case leads with the gap rather than the version,
    because that is the fact that changes what the reader should do. It
    stops at naming the gap: the remedy is `skt check`'s to print, and two
    surfaces printing the same command is how they drift apart.
    """
    if not block:
        return []
    state = block.get("state")
    installed = block.get("installed")
    if installed and block.get("local_build"):
        # Named as what it is. A developer's home runs the checkout, and
        # the release number beside it is context, not a target -- see
        # `local_build` in check._cli_state for why it is never a
        # notification.
        latest = block.get("latest")
        beside = f" (tap has {latest})" if latest else ""
        return [f"cli-ver    skill-manager {installed} — local build{beside}"]
    if state == "ok" and block.get("outdated"):
        return [
            f"cli-ver    skill-manager {installed} — {block.get('latest')} is available "
            f"({_age(block.get('age_seconds', 0))}); `skt check` names the upgrade"
        ]
    if installed:
        return [f"cli-ver    skill-manager {installed}"]
    if state in (None, "off"):
        return []
    return [f"cli-ver    not measured ({state}): {block.get('reason', '')}"]


def _age(seconds: int) -> str:
    if seconds < 90:
        return f"{seconds}s ago"
    if seconds < 5400:
        return f"{seconds // 60}m ago"
    return f"{seconds // 3600}h ago"


def _promotion(home: Path, start: str | Path) -> dict:
    """Where an edit made in THIS home goes, and what must not be written.

    The tier line alone was never enough. Measured against fresh agents that
    inherit nothing (skill-manager's disclosure-cost eval, 2026-08-25): asked
    "which tier am I, what does this home inherit, how does my edit reach the
    tier above and the unit's own repo, what must I never write", agents
    answered the FIRST question from `skt status` and then went looking for the
    other three -- reading a 13,000-token reference page and, at the root tier,
    skt's own Python source. 10,879 tokens at the worktree tier and 21,186 at
    root, against a 2,000-token budget.

    `skt publish` already knew the answer. It just never said it out loud
    anywhere an agent would look before it had a reason to run publish. So this
    asks `publish._parent_home` -- the SAME resolver, not a second spelling of
    it, which is the mistake this whole family of bugs is made of -- and status
    reports what publish would do.

    Imported inside the function on purpose: `publish` pulls in `.check`, and a
    module-level import here would put that on the path of every session's
    first command for a string.
    """
    from .publish import _parent_home

    try:
        parent, error = _parent_home(home, start)
    except Exception as exc:  # a status line must never be the thing that fails
        parent, error = None, f"could not resolve the tier above ({exc})"
    if parent is not None or error is None:
        recorded_parent = _descent_parent(home, cloned_only=True)
        source = ("descent record" if parent is not None and recorded_parent
                  and Path(recorded_parent) == Path(parent) else "tier")
        return {"parent": str(parent) if parent else None, "error": error, "from": source}
    # THE CONVENTION FAILED AND THE ANSWER IS ON DISK. `_parent_home` derives the
    # tier above from PATH SHAPE -- the main working tree for a worktree, the
    # operator root for a project. When a home has been copied, mounted or is
    # being inspected from outside its usual location, that derivation misses,
    # and `home.provenance.json` -- which `home clone` WROTE, recording the home
    # this one actually descends from -- is sitting unread beside it.
    #
    # Measured: in a sandbox whose HOME is redirected, a project-tier home
    # reported "parent UNRESOLVED: operator root home not found" while its own
    # descent record named the source home on the line above. A record written
    # by one command and read by none is this codebase's most repeated defect
    # shape; this is one fewer of them.
    recorded = _descent_parent(home)
    if recorded:
        return {"parent": recorded, "error": None, "from": "descent record"}
    return {"parent": None, "error": error, "from": "tier"}


def _descent_parent(home: Path, cloned_only: bool = False) -> str | None:
    """`clonedFrom` from this home's descent record, else its first parent store."""
    try:
        record = json.loads((home / "home.provenance.json").read_text())
    except Exception:
        return None
    if not isinstance(record, dict):
        return None
    cloned = record.get("clonedFrom")
    if isinstance(cloned, str) and cloned:
        return cloned
    if cloned_only:
        return None
    stores = record.get("parentStores")
    if isinstance(stores, list) and stores and isinstance(stores[0], str):
        return stores[0]
    return None


# One-time: skill-manager and skt moved into this plugin and skill-dev-skill was
# deleted. Printed, never documented — it disappears once the home is migrated.
#
# THE CARRIER IS `tla-spec-dev`, NOT `skt`. skt was a plugin of its own and is a
# contained skill of this bundle now, so every sentence below that used to name
# skt as the thing to install names tla-spec-dev instead. Getting this wrong is
# not cosmetic: the old text told operators to declare
# `[plugins.skt] source = "github:haydenrear/skt"`, and that coordinate still
# resolves — it ships skt 0.8.2 — so following the advice reinstalled the exact
# standalone the migration removes.
CARRIER = "tla-spec-dev"
CARRIER_COORD = "github:haydenrear/tla-spec-dev-plugin"

RETIRED_UNITS = ("skill-manager", "skill-dev-skill", "skt")
_RETIRED_MANIFEST = re.compile(
    r"^\s*\[skills\.(skill-manager|skill-dev-skill)\]"
    r"|github:haydenrear/(skill-manager-skill|skill-dev-skill)\b",
    re.MULTILINE,
)


_CARRIER_AS_SKILL = re.compile(
    r"^\s*\[skills\.(skill-publisher|skt)\]\s*\n\s*source\s*=\s*\"[^\"]*(skill-publisher-skill|haydenrear/skt)",
    re.MULTILINE,
)

# `[plugins.skt]` — the RETIRED CARRIER still declared as a plugin.
#
# This shape had no detector at all, and it is the most common one in the wild:
# measured across 86 skill projects on one machine, 14 declare it, more than any
# other. `skill-manager project resolve` on one installs the standalone skt
# beside tla-spec-dev and says nothing, because retirement keys on the CARRIER
# arriving and skt is a passenger now. So the command an operator runs to check
# a project was silent, and the command they run to migrate it recreated the
# duplicate.
_RETIRED_CARRIER_AS_PLUGIN = re.compile(
    r"^\s*\[plugins\.(skt|skill-publisher)\]",
    re.MULTILINE,
)

# A `[[vendored]]` block still reaching the old standalone rung, or hand-baking
# the plugin path into from_subpath because the rung did not resolve. Both stop
# working: skill-manager resolves BOTH rungs now, so the honest declaration is
# the UNIT's own name with its own subpath.
_VENDORED_OLD_RUNG = re.compile(
    r"^\s*from_unit\s*=\s*\"(tla-spec-dev|skt)\"", re.MULTILINE
)


def _migration(home: Path, start: str | Path) -> dict | None:
    standalone = [n for n in RETIRED_UNITS if (home / "skills" / n).is_dir()]
    # THE INSTALLED SHAPE, not just the declared one. The comment above
    # `_RETIRED_CARRIER_AS_PLUGIN` measured `[plugins.skt]` as the most common
    # unmigrated declaration in the wild (14 of 86 projects) -- but the detector
    # it added reads the MANIFEST TEXT. A home that resolved such a manifest
    # once carries `plugins/skt` on disk, and nothing looked there: `standalone`
    # above probes `skills/<n>` only. So the migration notice fired on the
    # advice and never on its outcome, and the duplicate it warns about could
    # sit in a home indefinitely without a word.
    #
    # Measured on this machine, 2026-09-24: `plugins/skt` present in 24 ticket
    # worktree homes and absent from all four live homes and from every worktree
    # created after the migration -- so the migration stopped CREATING it and
    # never removed what it had already created.
    as_plugin = [n for n in RETIRED_UNITS if (home / "plugins" / n).is_dir()]
    manifest = ctx_mod.checkout_root(start) / "skill-project.toml"
    declared: list[str] = []
    text = ""
    if manifest.is_file():
        try:
            text = manifest.read_text(errors="ignore")
        except OSError:
            text = ""
        for m in _RETIRED_MANIFEST.finditer(text):
            name = m.group(1) or ("skill-manager" if m.group(2) == "skill-manager-skill" else m.group(2))
            if name not in declared:
                declared.append(name)
    # skt under its pre-plugin name: installs the plugin but is refused as a
    # SKILL ("expected SKILL but installed PLUGIN"), so resolve fails outright.
    m_skill = _CARRIER_AS_SKILL.search(text) if manifest.is_file() else None
    carrier_as_skill = m_skill.group(1) if m_skill else None
    m_plugin = _RETIRED_CARRIER_AS_PLUGIN.search(text) if manifest.is_file() else None
    carrier_as_plugin = m_plugin.group(1) if m_plugin else None
    vendored_old_rung = bool(manifest.is_file() and _VENDORED_OLD_RUNG.search(text))
    if not (standalone or as_plugin or declared or carrier_as_skill
            or carrier_as_plugin or vendored_old_rung):
        return None
    names_manifest = declared or carrier_as_skill or carrier_as_plugin or vendored_old_rung
    return {"standalone": standalone,
            "as_plugin": as_plugin,
            "manifest": str(manifest) if names_manifest else None,
            "declared": declared, "carrier_as_skill": carrier_as_skill,
            "carrier_as_plugin": carrier_as_plugin,
            "vendored_old_rung": vendored_old_rung}


def _migration_lines(block: dict | None) -> list[str]:
    if not block:
        return []
    lines = [f"migrate    skill-manager and skt ship inside the {CARRIER} plugin now; "
             "skill-dev-skill is gone. Do NOT edit imports or references — they "
             f"resolve to {CARRIER}'s copies."]
    if block["standalone"]:
        lines.append(f"           this home still holds {', '.join(block['standalone'])} — run once: "
                     f"skill-manager sync {CARRIER}   (retires it automatically)")
    if block.get("as_plugin"):
        names = ", ".join(block["as_plugin"])
        lines.append(f"           this home INSTALLS {names} as its own plugin "
                     f"(plugins/{block['as_plugin'][0]}) while {CARRIER} already contains it — "
                     f"two copies, and a single-rung resolver picks whichever it finds first. "
                     f"Run once: skill-manager uninstall {block['as_plugin'][0]}")
    if block["declared"]:
        blocks = ", ".join(f"[skills.{n}]" for n in block["declared"])
        lines.append(f"           skill-project.toml declares {blocks} — delete that block; "
                     f"{CARRIER} provides it (declare [plugins.{CARRIER}] source = "
                     f"\"{CARRIER_COORD}\" if the manifest has no {CARRIER} entry)")
    if block.get("carrier_as_plugin"):
        # The most common unmigrated shape, and the one that had no detector.
        name = block["carrier_as_plugin"]
        lines.append(f"           skill-project.toml declares [plugins.{name}] — that coordinate "
                     f"STILL RESOLVES (skt 0.8.2), so resolving installs a standalone {name} beside "
                     f"{CARRIER} and nothing warns. Replace it with [plugins.{CARRIER}] source = "
                     f"\"{CARRIER_COORD}\"")
    if block.get("carrier_as_skill"):
        name = block["carrier_as_skill"]
        lines.append(f"           skill-project.toml declares the carrier as a skill "
                     f"([skills.{name}]) — replace that block with [plugins.{CARRIER}] "
                     f"source = \"{CARRIER_COORD}\"; resolve refuses a plugin declared as a skill")
    if block.get("vendored_old_rung"):
        # The second edit, which nothing used to mention. A half-migrated
        # manifest hand-bakes the plugin path into from_subpath because the
        # contained rung did not resolve; skill-manager resolves both rungs now,
        # so the honest declaration is the unit's own name and its own subpath.
        lines.append("           [[vendored]] names from_unit = \"tla-spec-dev\"/\"skt\" — name the "
                     "UNIT that owns the trees instead, e.g. from_unit = \"test-graph\" with "
                     "from_subpath = \"project_sdk_sources\"; skill-manager resolves the contained "
                     "rung, then `project resolve --repair-vendored` re-points the links")
    return lines


def collect(start: str | Path = ".") -> dict:
    home = homes.find_home(start)
    if home is None:
        return {
            "schema": SCHEMA_VERSION,
            "home": None,
            "error": "no skill-manager home found (checked $SKILL_MANAGER_HOME, "
            "ancestor .skill-manager dirs, and the operator root)",
        }
    units = homes.read_units(home)
    tctx = ctx_mod.gather(start, home)
    return {
        "schema": SCHEMA_VERSION,
        "home": str(home),
        "tier": tctx.tier,
        "artifacts": read_artifact_counts(home),
        "cli": read_cli_version(home),
        "cache": read_cache(home),
        "mono_repos": monorepo.read_all(home),
        "worktrees": _worktrees(home),
        "policy": homes.read_policy(home),
        "drift_pending": homes.drift_pending(home),
        "checkout": {
            "root": str(ctx_mod.checkout_root(start)),
            "kind": tctx.kind,
            "branch": tctx.branch,
            "ticket": tctx.ticket,
            "epic": tctx.epic,
            "on_epic_branch": tctx.on_epic_branch,
        },
        "spec_workflow": {
            "name": tctx.spec_workflow,
            "open_tickets": tctx.spec_open_tickets,
            "ticket_in_plan": tctx.spec_ticket_in_plan,
        },
        "cli_tools": homes.read_cli_tools(home),
        "promotion": _promotion(home, start),
        "worktree_sync": (
            {
                "parent_head": sync.parent_head[:8],
                "merge_base": sync.merge_base[:8],
                "in_sync": sync.in_sync,
                "ahead": sync.ahead,
                "behind": sync.behind,
            }
            if (sync := ctx_mod.worktree_sync(ctx_mod.checkout_root(start))) is not None
            else None
        ),
        "units": [
            {
                "name": u.name,
                "version": u.version,
                "kind": u.unit_kind,
                "loaded": u.loaded,
                "change_managed": u.change_managed,
                "git_hash": (u.git_hash or "")[:8] or None,
                "errors": u.errors,
            }
            for u in units
        ],
        "plugins": homes.read_plugins(home),
        "migration": _migration(home, start),
    }


def _worktrees(home: Path) -> dict | None:
    """What the home's wta names in the home, and git's lines from its announcements (MRC-33, MRC-46, MRC-50).

    Unlike the rest of this report it spawns wta: the checks are the engine's
    and skt does not re-implement them. ``SKT_STATUS_WTA=off`` skips it (the
    report then carries ``worktrees: {"not_checked": ...}`` and says so); every wta call shares one time
    budget (``SKT_STATUS_WTA_BUDGET``), and nothing it raises reaches the
    rest of the report (step-2 review C1).
    """
    if os.environ.get("SKT_STATUS_WTA", "").lower() in ("off", "0", "no", "false"):
        # Said, not dropped (step-2d): the line reads "not checked", never silence.
        return {"wta": None, "not_checked": f"SKT_STATUS_WTA={os.environ['SKT_STATUS_WTA']}", "items": [],
                "error_cases": []}
    try:
        return wta_mod.risky_worktrees(home)
    except Exception as exc:  # noqa: BLE001 -- status renders whatever the wta block does (C1)
        return {"wta": "(unknown)", "error": f"skt could not read wta's answer: {type(exc).__name__}: {exc}",
                "items": [], "error_cases": []}


def _artifact_lines(block: dict | None) -> list[str]:
    """At most two lines, and only when there is something to act on.

    The counts separate the two things a home can mean by "stale", because
    they call for different actions and only one of them is news:

      rebuildable  on disk and no longer describing its inputs — the
                   `skt build` case, and the one worth a session's
                   attention;
      not built    declared and never materialized, which is a lazily
                   provisioned home working as designed.

    A home that has never run `skt check` prints nothing here rather than
    a placeholder: the same hook runs `skt check` two lines later, which
    is where the absence is fixed and reported.
    """
    if not block:
        return []
    state = block.get("state")
    if state != "ok":
        if state in (None, "off", "no-cli"):
            return []
        return [f"artifacts  not measured ({state}): {block.get('reason', '')}"]
    stale = block.get("stale") or 0
    if not stale:
        return [
            f"artifacts  {block.get('total', 0)} derived, none stale "
            f"(measured {_age(block.get('age_seconds', 0))})"
        ]
    line = (
        f"artifacts  {stale} stale of {block.get('total', 0)} — "
        f"{block.get('rebuildable', 0)} rebuildable, "
        f"{block.get('not_built', 0)} declared-not-built, "
        f"{block.get('unverifiable', 0)} unverifiable "
        f"(measured {_age(block.get('age_seconds', 0))})"
    )
    lines = [line]
    if block.get("rebuildable"):
        names = [shlex.quote(row.get("name", "?")) for row in (block.get("rows") or [])]
        shown = ", ".join(names[:MAX_TEXT_ARTIFACTS])
        if len(names) > MAX_TEXT_ARTIFACTS:
            shown += f" +{len(names) - MAX_TEXT_ARTIFACTS} more"
        lines.append(f"           rebuild with: skt build --stale   ({shown})")
    return lines


def _promotion_lines(report: dict) -> list[str]:
    """Three lines that answer the three questions the tier line does not.

    Kept to three, and kept here rather than in a reference page, because the
    finding was not "this is undocumented" -- it is documented at length. The
    finding is that the documentation costs 13,000 tokens to reach and this
    costs about ninety.
    """
    promo = report.get("promotion") or {}
    parent, error = promo.get("parent"), promo.get("error")
    home = report["home"]
    if parent:
        via = promo.get("from")
        how = " (from this home's descent record)" if via == "descent record" else ""
        return [
            f"parent     {parent}{how} — this home was cloned from it and syncs back to it",
            "publish    edited a unit here? `skt publish <unit>` — syncs it to the parent "
            "above, then publishes to the unit's own git repo. Nothing else carries an "
            "edit out of this home; git does not.",
            f"writes     this session writes {home}. Never write {parent}, or any other "
            "home, by hand.",
        ]
    if error:
        return [
            f"parent     UNRESOLVED: {error}",
            "publish    `skt publish` will REFUSE until that is fixed. Do not hand-copy "
            "the unit into another home instead.",
            f"writes     this session writes {home}. Never write another home by hand.",
        ]
    return [
        "parent     none — this IS the root home; nothing is above it",
        "publish    edited a unit here? `skt publish <unit>` — no sync leg at this tier, "
        "it goes straight to the unit's own git repo.",
        f"writes     this session writes {home}. Never write another home by hand.",
    ]


def render_text(report: dict) -> str:
    if report.get("home") is None:
        return f"skt status: {report['error']}"
    lines: list[str] = []
    checkout = report["checkout"]
    lines.append(f"skt status — {checkout['root']}")
    place = f"checkout   {checkout['kind']} repo, branch {checkout['branch']}"
    if checkout["ticket"]:
        place += f" (ticket {checkout['ticket']})"
    if checkout["epic"]:
        suffix = "" if checkout.get("on_epic_branch") else " available"
        place += f" (epic {checkout['epic']}{suffix})"
    lines.append(place)
    home_line = f"home       {report['home']} — tier: {report['tier']}, policy: {report['policy']}"
    if report["drift_pending"]:
        home_line += ", DRIFT PENDING (launch will refuse; ack with: skill-manager home drift --ack)"
    lines.append(home_line)
    lines += _migration_lines(report.get("migration"))
    lines += _promotion_lines(report)
    spec = report["spec_workflow"]
    if spec["name"]:
        open_part = (
            f"; open tickets: {', '.join(spec['open_tickets'])}"
            if spec["open_tickets"]
            else "; no open tickets"
        )
        match = spec.get("ticket_in_plan")
        if match is True:
            open_part += " — this branch's ticket IS in the plan"
        elif match is False:
            open_part += " — this branch's ticket is NOT in the plan"
        lines.append(f"spec       workflow '{spec['name']}' active{open_part}")
    sync = report.get("worktree_sync")
    if sync is not None:
        if sync["in_sync"]:
            lines.append(
                f"base       in sync with parent @{sync['parent_head']}"
                f" ({sync['ahead']} commit(s) ahead)"
            )
        else:
            lines.append(
                f"base       BASE STALE: parent @{sync['parent_head']}, worktree base "
                f"@{sync['merge_base']} (behind {sync['behind']}) — reconcile before promoting"
            )
    tools = report.get("cli_tools") or []
    if tools:
        shown = ", ".join(tools[:10]) + (f" +{len(tools)-10} more" if len(tools) > 10 else "")
        lines.append(f"cli        {shown}")
    units = report["units"]
    cm = sum(1 for u in units if u["change_managed"])
    bad = sum(1 for u in units if u["errors"])
    summary = f"units      {len(units)} installed ({cm} change-managed"
    summary += f", {bad} with errors)" if bad else ")"
    lines.append(summary)
    for unit in units[:MAX_TEXT_UNITS]:
        flags = "".join(
            [" [loaded]" if unit["loaded"] else "", " [cm]" if unit["change_managed"] else ""]
        )
        marker = " [ERRORS]" if unit["errors"] else ""
        lines.append(
            f"  {unit['name']} {unit['version']} {unit['kind'].lower()}"
            f"{flags}{marker} {unit['git_hash'] or ''}".rstrip()
        )
    if len(units) > MAX_TEXT_UNITS:
        lines.append(f"  … +{len(units) - MAX_TEXT_UNITS} more (skt status --json for all)")
    lines += monorepo.status_lines(report.get("mono_repos"))
    lines += wta_mod.status_lines(report.get("worktrees"))
    lines += _artifact_lines(report.get("artifacts"))
    lines += _cache_lines(report.get("cache"))
    lines += _cli_lines(report.get("cli"))
    plugins = report["plugins"]
    lines.append(f"plugins    {', '.join(plugins) if plugins else 'none'}")
    lines.append("next       skt check — new-version and sync notifications")
    return "\n".join(lines)


def run(as_json: bool, start: str | Path = ".") -> int:
    report = collect(start)
    print(json.dumps(report, indent=2) if as_json else render_text(report))
    if (report.get("worktrees") or {}).get("usage_error"):
        return wta_mod.USAGE_EXIT  # an override skt cannot use (SKT_STATUS_WTA_BUDGET, R2C-C4)
    return 0 if report.get("home") else 1
