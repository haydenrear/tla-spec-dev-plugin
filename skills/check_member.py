"""Verify a member can be packaged and its public skill name resolves."""
from pathlib import Path
import re
import tomllib

root = Path.cwd()
tomllib.loads((root / "skill-manager.toml").read_text())
_, header, body = (root / "SKILL.md").read_text().split("---", 2)
if not re.search(rf"^name: +{re.escape(root.name)} *$", header, re.M) or not body.strip():
    raise SystemExit(f"Invalid skill {root.name}")
