"""Measure private regular-file bytes across the same homes and stores on macOS."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import stat
import struct
import sys


METRICS = ("private_bytes", "allocated_bytes", "logical_bytes")


def apfs_reader():
    if sys.platform != "darwin":
        raise SystemExit("APFS private byte counts require macOS")
    # ATTR_CMN_RETURNED_ATTRS + ATTR_CMNEXT_PRIVATESIZE, FSOPT_NOFOLLOW |
    # FSOPT_ATTR_CMN_EXTENDED. Fail closed when the filesystem omits the field.
    attrs = struct.pack("=HHIIIII", 5, 0, 0x80000000, 0, 0, 0, 8)
    buf = ctypes.create_string_buffer(64)
    getattrlist = ctypes.CDLL(None, use_errno=True).getattrlist

    def read(path):
        if getattrlist(os.fsencode(path), attrs, buf, len(buf), 33):
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err), path)
        if struct.unpack_from("=I", buf)[0] < 32 or not struct.unpack_from("=I", buf, 20)[0] & 8:
            raise ValueError(f"private size unavailable for {path}")
        return struct.unpack_from("=Q", buf, 24)[0]

    return read


def snapshot(roots, read):
    seen = set()
    rows = {}
    for root in sorted(set(roots)):
        row = {"exists": False, "files": 0, **dict.fromkeys(METRICS, 0)}
        rows[str(root)] = row
        try:
            mode = root.lstat().st_mode
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(mode):
            raise ValueError(f"expected a directory, not a link or file at {root}")
        row["exists"] = True
        pending = [root]
        while pending:
            with os.scandir(pending.pop()) as files:
                for entry in files:
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(entry.path)
                    elif stat.S_ISREG(info.st_mode):
                        if info.st_nlink > 1:
                            key = (info.st_dev, info.st_ino)
                            if key in seen:
                                continue
                            seen.add(key)
                        row["private_bytes"] += read(entry.path)
                        row["allocated_bytes"] += info.st_blocks * 512
                        row["logical_bytes"] += info.st_size
                        row["files"] += 1
    return {"metric": "apfs-inventory-v2", "roots": rows,
            **{key: sum(row[key] for row in rows.values()) for key in METRICS}}


def compare(before, after):
    if before["metric"] != after["metric"] or before["roots"].keys() != after["roots"].keys():
        raise ValueError("measure the same inventory and stores on both passes")
    if any(row["exists"] and not after["roots"][path]["exists"]
           for path, row in before["roots"].items()):
        raise ValueError("a measured root disappeared, review the inventory before claiming savings")
    return {"saved_" + key: before[key] - after[key] for key in METRICS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--include", type=Path, action="append", required=True,
                        help="shared store and any external rollback directories, one per flag")
    parser.add_argument("--before", type=Path)
    args = parser.parse_args()
    inventory = json.loads(args.inventory.read_text())
    paths = [Path(item["home"]) for item in inventory["homes"]] + args.include
    if any(not path.is_absolute() for path in paths):
        raise SystemExit("use absolute paths for a stable inventory")
    roots = {path.parent.resolve() / path.name for path in paths}
    if any(parent in roots for root in roots for parent in root.parents):
        raise SystemExit("overlapping roots would double count bytes")
    result = snapshot(roots, apfs_reader())
    result["missing_inventory_paths"] = inventory["missing"]
    if args.before:
        result.update(compare(json.loads(args.before.read_text()), result))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
