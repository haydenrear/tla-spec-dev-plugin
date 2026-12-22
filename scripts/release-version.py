"""Check or update the coordinated plugin, CLI and bundled services version."""
import argparse
import json
from pathlib import Path
import re
import tomllib

root = Path(__file__).resolve().parents[1]
engine = root / "engine/skill-manager"
version_file = engine / "version.txt"
old = version_file.read_text().strip()
parser = argparse.ArgumentParser()
parser.add_argument("--set", dest="new")
args = parser.parse_args()
new = args.new or old
if not all(re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", v) for v in (old, new)):
    parser.error("expected a three-part release number")
edits = {version_file: new + "\n"}


def replace(path, pattern):
    text = path.read_text()
    updated, count = re.subn(pattern + re.escape(old) + r'(?=")', lambda m: m[1] + new, text, flags=re.M)
    if count != 1:
        raise SystemExit(f"{path}: expected a single {old} version")
    edits[path] = updated


replace(engine / ".release-please-manifest.json", r'(^\s*"\.":\s*")')
replace(root / ".claude-plugin/plugin.json", r'(^\s*"version":\s*")')
for manifest in ("skill-project.toml", "skill-manager-plugin.toml", "skill-manager-repo.toml"):
    replace(root / manifest, r'(^version = ")')
replace(engine / "src/main/java/dev/skillmanager/cli/SkillManagerCli.java", r'(RELEASE = "skill-manager )')
replace(engine / "virtual-mcp-gateway/gateway/observability.py", r'(^SERVICE_VERSION = ")')
for name in ("virtual-mcp-gateway", "wta"):
    replace(engine / name / "pyproject.toml", r'(^version = ")')
    replace(engine / name / "uv.lock", rf'(^name = "{name}"\nversion = ")')
for path, content in edits.items():
    if path.suffix in {".toml", ".lock"}:
        tomllib.loads(content)
    elif path.suffix == ".json":
        json.loads(content)
if args.new:
    for path, content in edits.items():
        path.write_text(content)
print(new)
