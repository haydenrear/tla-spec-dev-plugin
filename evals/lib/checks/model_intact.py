"""Compare the shipped program model with the workspace without following links."""
import hashlib
from pathlib import Path
import stat
import sys


def tree(root, workspace=False):
    result = {}
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise ValueError("expected a real model directory")
    pending = list(root.iterdir())
    while pending:
        path = pending.pop()
        rel = path.relative_to(root)
        mode = path.lstat().st_mode
        if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            raise ValueError(f"unexpected file type in model: {rel}")
        if "__pycache__" in rel.parts or path.suffix == ".pyc":
            continue
        # An edit made while the shell is inside the model can leave the
        # harness's own bookkeeping here, even for an edit outside the tree.
        if stat.S_ISDIR(mode):
            children = list(path.iterdir())
            if workspace and rel == Path(".claude/.cc-writes") and not children:
                continue
            pending.extend(children)
            if workspace and rel == Path(".claude") and children == [path / ".cc-writes"]:
                continue
            result[rel] = None
        else:
            digest = hashlib.sha256()
            with path.open("rb") as f:
                for chunk in iter(lambda: f.read(65536), b""):
                    digest.update(chunk)
            result[rel] = digest.digest()
    return result


if __name__ == "__main__":
    expected = tree(Path(sys.argv[1]))
    actual = tree(Path(sys.argv[2]), workspace=True)
    if expected != actual:
        for path in sorted(expected.keys() | actual.keys()):
            if path not in actual or path not in expected or expected[path] != actual[path]:
                print(f"model differs at {path}")
        sys.exit(1)
