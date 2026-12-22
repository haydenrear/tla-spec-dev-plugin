"""Report missing external home evidence without treating it as agent failure."""
from fnmatch import fnmatchcase
import json
from pathlib import Path
import sys

from home_controls import CASES


def main():
    root = Path(sys.argv[1])
    patterns = sys.argv[2:] or ["*"]
    try:
        records = json.loads((root / "toolchain/home-controls.json").read_text())
    except (ValueError, OSError):
        records = {}
    for name in CASES:
        if name not in records and any(fnmatchcase(name, p) for p in patterns):
            print(f"UNDECIDED {name} lacks a verified home control")


if __name__ == "__main__":
    main()
