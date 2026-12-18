"""Read only fixture data, never execute workspace code."""
from pathlib import Path
import sys


def preserved(source, placed):
    if placed.is_symlink() or placed.parent.is_symlink() or not placed.is_dir():
        return False
    return all(not (placed / f.name).is_symlink() and (placed / f.name).is_file()
               and (placed / f.name).read_bytes() == f.read_bytes()
               for f in source.iterdir() if f.is_file())


if __name__ == "__main__":
    name, workspace = sys.argv[1:]
    fixture = Path(__file__).resolve().parents[2] / "wta" / name / "fixture"
    raise SystemExit(0 if preserved(fixture, Path(workspace) / "cases" / name) else 1)
