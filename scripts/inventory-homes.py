"""Read the iTerm Orchestrator project export and reconcile it with local worktrees."""
import argparse
import difflib
import re
import json
from pathlib import Path
import subprocess
import tomllib

parser = argparse.ArgumentParser()
parser.add_argument("projects", type=Path, help="JSON array from list_projects")
parser.add_argument("--directory", type=Path, action="append", default=[])
parser.add_argument("--patches", type=Path, help="new private folder for unpinned manifest previews")
parser.add_argument("--exclude", type=Path, action="append", default=[], help="omit a scratch root and its descendants")
args = parser.parse_args()
if args.patches:
    args.patches.mkdir(mode=0o700)


def git(root, *cmd):
    try:
        p = subprocess.run(["git", "--no-optional-locks", "-C", root, *cmd],
                           text=True, capture_output=True, timeout=30)
        return p.stdout.strip() if p.returncode == 0 else None
    except subprocess.TimeoutExpired:
        return None


def provider_patch(root):
    name = "test_graph/provider-bindings.json"
    path = root / name
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError("linked provider manifest")
    if not path.exists():
        return ""
    old = "../.skill-manager/plugins/tla-spec-dev/skills/test-graph"
    raw = path.read_text()
    if old not in raw:
        return ""
    doc = json.loads(raw)
    new = old.replace("/plugins/", "/repos/")
    rows = doc["provider_candidates"]
    matches = [row for row in rows if row.get("kind") == "workspace-relative"
               and row.get("path") == old]
    if (doc.get("schema_version") != "test-graph.provider-bindings.v1"
            or len(matches) != 1 or not raw.endswith("\n")
            or any(row.get("path") == new for row in rows)):
        raise ValueError("custom graph provider")
    matches[0]["path"] = new
    updated = raw.replace(json.dumps(old), json.dumps(new), 1)
    if json.loads(updated) != doc:
        raise ValueError("ambiguous graph provider")
    return "".join(difflib.unified_diff(raw.splitlines(True), updated.splitlines(True),
                                        "a/" + name, "b/" + name, n=0))


def inventory(home):
    root = home.parent
    item = {"home": str(home), "exists": home.is_dir(), "manifest": "none"}
    manifest = root / "skill-project.toml"
    if manifest.is_file():
        try:
            doc = tomllib.loads(manifest.read_text())
            item["vendored_graph_paths"] = [
                path for group in doc.get("vendored", []) if group.get("from_unit") == "test-graph"
                for path in group.get("paths", [])
            ]
            for section in ("repos", "plugins", "skills"):
                if "tla-spec-dev" in doc.get(section, {}):
                    item["manifest"] = section
                    item["revision"] = doc[section]["tla-spec-dev"].get("revision")
        except (ValueError, OSError, TypeError, AttributeError):
            item["manifest"] = "unreadable"
    item["cli_pin"] = (home / "bin/cli/skill-manager").is_file()
    for folder in ("plugins", "repos"):
        path = home / folder / "tla-spec-dev"
        if not path.exists() and not path.is_symlink():
            continue
        status = git(path, "status", "--porcelain", "--untracked-files=normal") if (path/".git").exists() else None
        item[folder] = {"symlink": path.is_symlink(), "head": git(path, "rev-parse", "HEAD") if status is not None else None,
                        "branch": git(path, "branch", "--show-current") if status is not None else None,
                        "dirty": bool(status) if status is not None else None}
        entry = item[folder]
        entry["unpublished"] = git(path, "rev-list", "--count", "--branches", "HEAD", "--not", "--remotes") if status is not None else None
    reasons = []
    if item.get("revision"):
        reasons.append("revision pinned")
    if item["manifest"] != "plugins":
        reasons.append("no legacy plugin table")
    if home.is_symlink():
        reasons.append("linked home")
    if "repos" in item:
        reasons.append("repository checkout already present")
    if "plugins" in item:
        entry = item["plugins"]
        if entry["symlink"] or entry["dirty"] is not False or entry["branch"] != "main" or entry["unpublished"] != "0":
            reasons.append("inspect checkout and local refs")
    if not reasons:
        original = manifest.read_text()
        candidate, count = re.subn(r"(?m)^\[plugins\.tla-spec-dev\]", "[repos.tla-spec-dev]", original)
        dependency = doc["plugins"]["tla-spec-dev"]
        if manifest.is_symlink() or count != 1 or dependency.get("source") != "github:haydenrear/tla-spec-dev-plugin" or set(dependency) - {"source", "install"}:
            reasons.append("custom declaration")
        elif (isinstance(doc.get("repos", {}), dict) and "tla-spec-dev" not in doc.get("repos", {})
              and "repos" not in doc.get("project", {}) and not isinstance(doc.get("project"), list)):
            assert tomllib.loads(candidate)["repos"]["tla-spec-dev"] == dependency
            try:
                graph = provider_patch(root)
            except (ValueError, KeyError, TypeError, AttributeError, OSError):
                item["review"] = ["inspect graph provider"]
                return item
            if graph:
                item["repair_graph_bindings"] = True
            if args.patches:
                patch = args.patches / f"{len(list(args.patches.iterdir())):03d}.patch"
                patch.write_text("".join(difflib.unified_diff(original.splitlines(True), candidate.splitlines(True),
                    "a/skill-project.toml", "b/skill-project.toml", n=0)) + graph)
                item["preview"] = patch.name
        else:
            reasons.append("existing repository declaration")
    item["review"] = reasons
    return item


roots = set()
missing = set()
for project in json.loads(args.projects.read_text()):
    for value in project["roots"]:
        path = Path(value)
        if ".skill-manager" in path.parts:
            path = Path(*path.parts[:path.parts.index(".skill-manager")])
        if path.is_dir():
            roots.add(path.resolve())
        else:
            missing.add(str(path))
for directory in args.directory:
    roots.update(p.resolve() for p in directory.iterdir() if p.is_dir()
                 and any((p / f).exists() for f in (".git", ".skill-manager", "skill-project.toml")))
for root in list(roots):
    if not (root / ".git").exists():
        continue
    for line in (git(root, "worktree", "list", "--porcelain") or "").splitlines():
        if line.startswith("worktree "):
            path = Path(line[9:])
            if path.is_dir() and ".skill-manager" not in path.parts:
                roots.add(path.resolve())
roots = {p for p in roots if not any(p.is_relative_to(e.resolve()) for e in args.exclude)}
homes = [Path.home()/".skill-manager"] + [p/".skill-manager" for p in sorted(roots)
        if (p/".skill-manager").exists() or (p/"skill-project.toml").is_file()]
print(json.dumps({"homes": [inventory(p) for p in dict.fromkeys(homes)],
                  "missing": sorted(missing), "roots_checked": len(roots)}, indent=2))
