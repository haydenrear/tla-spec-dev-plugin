"""The verbs that do not delete a home's work: list, manifest, add, prune, move-detect. The
destructive verbs (remove, release, close-out) announce, then delete: wta.plan.

Every mutating verb takes the store's engine lock FIRST (``<common>/wta.lock``; another holder
is WTA-STORE-BUSY, never a wait), then reads the store, then acts. ``add`` takes it too (G3:
nothing joins a store while an act holds it). A store is built in a private directory and
renamed into place (G6): a failed creation never touches a store that exists, and an add that
fails after creating its store leaves the store where it is.

No verb runs a store-wide ``git worktree prune``, a reset, or anything that waits for an answer.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any, Iterator

from wta import git
from wta.cases import WtaCase
from wta.outcome import Finding, Report, Stop, refuse
from wta.store import NAMESPACE, Record, Registration, Store, gitfile_target, load, locate, norm, same, worktree_state, write_record

_HELD: dict[str, tuple[int, int]] = {}
# An act may create a lock in a bare store inside the checkout being removed. Only
# this new file is absent from the announcement. An existing file is left intact.
_CREATED_LOCKS: set[Path] = set()


def created_locks() -> set[Path]:
    return _CREATED_LOCKS.copy()


# ---------------------------------------------------------------------- the store lock (G4)


@contextmanager
def store_lock(store: Store | Path) -> Iterator[None]:
    """The engine's lock on one store (``<common>/wta.lock``, flock, non-blocking: another
    holder is WTA-STORE-BUSY). Re-entrant within one process. Take it BEFORE store.load."""
    common = store.common if isinstance(store, Store) else norm(store)
    key = str(common)
    if key in _HELD:
        fd, n = _HELD[key]
        _HELD[key] = (fd, n + 1)
        try:
            yield
        finally:
            fd, n = _HELD[key]
            _HELD[key] = (fd, n - 1)
        return
    path = common / "wta.lock"
    try:
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
            created = True
        except FileExistsError:
            fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
            created = False
    except OSError as exc:
        raise refuse(WtaCase.STORE_BUSY, str(path), f"cannot open the engine lock: {exc}", store=str(common))
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise refuse(WtaCase.STORE_BUSY, str(path), "another wta process holds the store lock", store=str(common))
    _HELD[key] = (fd, 1)
    try:
        if created:
            _CREATED_LOCKS.add(path)
        yield
    finally:
        _CREATED_LOCKS.discard(path)
        _HELD.pop(key, None)
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def busy(store: Store, label: str = "") -> None:
    """git's own lock files: another git process is writing the store."""
    if store.locks:
        raise Stop([Finding(WtaCase.STORE_BUSY, lk, "a git lock file is present", store.remedy_fill(label))
                    for lk in store.locks])


def step(args: list[str], cwd: Path | str | None, what: str) -> git.Result:
    """A git command that changes something; failing, it is WTA-STEP-FAILED."""
    r = git.effect(args, cwd)
    if r.code != 0:
        raise refuse(WtaCase.STEP_FAILED, what, f"`{' '.join(r.argv)}` exited {r.code}: {r.err.strip()[:400]}")
    return r


# ---------------------------------------------------------------------- addressing


def store_common(path: str | Path) -> Path:
    """The common git dir a --store argument names, read without loading the store."""
    p = Path(path)
    if not p.exists():
        raise refuse(WtaCase.NOT_INSTALLED, str(path), "no store at this path", store=str(path))
    return locate(p) if not (p / "HEAD").exists() or (p / ".git").exists() else bare_common(p)


def open_store(path: str | Path) -> Store:
    return load(store_common(path))


def bare_common(p: Path) -> Path:
    r = git.run(["rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=p)
    if r.code != 0:
        raise refuse(WtaCase.REPO_UNREADABLE, str(p), r.err.strip()[:400], store=str(p))
    return norm(r.out.strip())


def known(store: Store) -> str:
    regs = ", ".join(r.label for r in store.registrations) or "none"
    homes = ", ".join(sorted(set(store.records) | set(store.namespaces()))) or "none"
    return f"registrations: {regs}; homes: {homes}"


# ---------------------------------------------------------------------- list / manifest


def do_list(args: Any, report: Report) -> None:
    st = open_store(args.store)
    wts = []
    for r in st.registrations:
        rec = st.record_for(r)
        head: dict[str, Any]
        if r.head is None:
            head = {"cannot_say": True}
        elif r.branch:
            head = {"branch": r.branch, "sha": st.refs.get(r.branch)}
        else:
            head = {"detached": r.detached}
        wts.append({"id": r.id or "(main)", "path": str(r.path) if r.path else None,
                    "state": "here" if r.exists else "missing", "main": r.main, "locked": r.locked, "head": head,
                    "home_id": rec.home_id if rec else None,
                    "case": None if r.exists or r.main else WtaCase.WT_MISSING.id})
        if r.relative:
            report.add(WtaCase.WT_RELATIVE_GITDIR, r.label, "links are relative; resolved against their files")
    report.result = {
        "store": str(st.common), "bare": st.bare, "managed": st.managed, "worktrees": wts,
        "records": [{"home_id": h, "readable": rec.data is not None, "checkout": str(rec.checkout) if rec.checkout else None,
                     "parent_home_id": (rec.data or {}).get("parent_home_id"), "base": (rec.data or {}).get("base"),
                     "error": rec.error or None} for h, rec in sorted(st.records.items())],
        "namespaces": st.namespaces(),
        "cannot_say": [{"ref": n, "case": WtaCase.REF_UNREADABLE.id, "why": e} for n, e in sorted(st.bad_refs.items())],
    }


def digest(p: Path) -> str | None:
    try:
        if p.is_symlink():
            return "symlink:" + os.readlink(p)
        h = hashlib.sha256()
        with p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 16), b""):
                h.update(chunk)
        return "sha256:" + h.hexdigest()
    except OSError:
        return None


def build_manifest(root: Path) -> dict:
    """Every file under ``root`` (``.git`` aside) with its digest: what a build wrote."""
    root = norm(root)
    files: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for f in filenames:
            if f == ".git":
                continue
            d = digest(Path(dirpath) / f)
            if d:
                files[str((Path(dirpath) / f).relative_to(root))] = d
        for d in list(dirnames):
            p = Path(dirpath) / d
            if p.is_symlink():
                files[str(p.relative_to(root))] = "symlink:" + os.readlink(p)
    return {"schema": 1, "root": str(root), "files": dict(sorted(files.items()))}


def do_manifest(args: Any, report: Report) -> None:
    root = Path(args.root)
    if not root.is_dir():
        raise refuse(WtaCase.NOT_INSTALLED, args.root, "no directory at this path")
    m = build_manifest(root)
    if args.out:
        Path(args.out).write_text(json.dumps(m, indent=1) + "\n")
        report.result = {"root": m["root"], "files": len(m["files"]), "written": args.out}
    else:
        report.result = m


# ---------------------------------------------------------------------- add


def store_path_for(root: str, url: str) -> Path:
    tail = re.sub(r"\.git$", "", url.rstrip("/").rsplit("/", 1)[-1]) or "repo"
    tail = re.sub(r"[^A-Za-z0-9._-]", "-", tail)
    return Path(root) / f"{tail}-{hashlib.sha256(url.encode()).hexdigest()[:10]}.git"


@contextmanager
def creating_store(spath: Path, url: str, *, filtered: bool = False) -> Iterator[bool]:
    """Create the store at ``spath`` (G6). Yields whether this run created it; while the context
    is open the new store's engine lock is held.

    The store is built in a private directory beside ``spath`` whose ``wta.lock`` this run holds
    from the start, fetched there, and renamed into place: nothing at ``spath`` is ever written
    or removed by a creation. A failed creation discards only its own private directory. If
    another run created ``spath`` meanwhile, the rename fails, this run's copy is discarded and
    the existing store is used untouched."""
    spath = Path(os.path.abspath(spath))
    if spath.exists():
        yield False
        return
    spath.parent.mkdir(parents=True, exist_ok=True)
    tmp = spath.parent / f".{spath.name}.wta-creating-{os.getpid()}-{secrets.token_hex(3)}"

    def discard() -> None:
        shutil.rmtree(tmp, ignore_errors=True)  # this run's private directory, never ``spath``

    try:
        step(["init", "-q", "--bare", str(tmp)], None, "create the store")
        step(["--git-dir", str(tmp), "config", "remote.origin.url", url], None, "configure origin")
        step(["--git-dir", str(tmp), "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"], None,
             "configure origin")
    except Stop:
        discard()
        raise
    fd = os.open(tmp / "wta.lock", os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # nobody else knows this directory
    key = str(norm(tmp))
    _HELD[key] = (fd, 1)
    created = False
    try:
        # Git records the promisor remote on a filtered fetch. Servers without
        # filter support return all objects, but the checkout stays sparse.
        options = ["--filter=blob:none"] if filtered else []
        r = git.effect(["--git-dir", str(tmp), "fetch", "-q", *options, "origin"])
        if r.code != 0:
            discard()
            raise refuse(WtaCase.STEP_FAILED, f"fetch {url}", f"`{' '.join(r.argv)}` exited {r.code}: "
                         f"{r.err.strip()[:400]}")
        git.effect(["--git-dir", str(tmp), "remote", "set-head", "origin", "--auto"])
        (tmp / "wta").mkdir(exist_ok=True)
        (tmp / "wta" / "store.json").write_text(json.dumps({"schema": 1, "url": url, "created": time.time()}) + "\n")
        try:
            os.rename(tmp, spath)
            created = True
        except OSError:
            discard()  # another run created the store meanwhile: use theirs, untouched
        _HELD.pop(key, None)
        if created:
            key = str(norm(spath))
            _HELD[key] = (fd, 1)
        yield created
    finally:
        _HELD.pop(key, None)
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _default_start(st: Store) -> str | None:
    for cand in ("refs/remotes/origin/HEAD", "refs/remotes/origin/main", "refs/remotes/origin/master", "HEAD"):
        r = git.run(["--git-dir", str(st.common), "rev-parse", "--verify", "-q", f"{cand}^{{commit}}"])
        if r.code == 0 and r.out.strip():
            return r.out.strip()
    return None


def _tree_digest(p: Path) -> str:
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in sorted(os.walk(p)):
        dirnames.sort()
        for f in sorted(filenames):
            h.update(str(Path(dirpath, f).relative_to(p)).encode())
            h.update((digest(Path(dirpath, f)) or "").encode())
    return "sha256:" + h.hexdigest()


def _overlap(a: Path, b: Path) -> bool:
    """Resolved directories, including aliases on case-insensitive filesystems."""
    return same(a, b) or any(same(a, p) for p in b.parents) or any(same(b, p) for p in a.parents)


def _shared_layout(st: Store, hid: str, path: Path, home: Path | None) -> None:
    """Keep shared checkouts, homes and the store independently removable.
    Check before the ordinary add path can move an occupied destination aside."""
    targets = [path] if home is None else [path, home]
    if not st.bare or any(_overlap(st.common, p) for p in targets):
        raise refuse(WtaCase.USAGE_INVALID, str(path), "a shared bare store must live outside home checkouts")
    # The store's registrations cannot see a different repository's checkout.
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise refuse(WtaCase.USAGE_INVALID, str(path), "shared checkout destination must be absent or empty")
    for directory in path.parents:
        admin = gitfile_target(directory)
        if admin and admin.parent.name == "worktrees" and (admin.parent.parent / "wta/shared").exists():
            raise refuse(WtaCase.USAGE_INVALID, str(path), f"inside shared checkout {directory}")
    for reg in st.registrations:
        if not reg.main and reg.path and any(_overlap(reg.path, p) for p in targets):
            raise refuse(WtaCase.USAGE_INVALID, str(path), f"shared checkout overlaps {reg.path}")
    for other, rec in st.records.items():
        if rec.data is None:
            raise refuse(WtaCase.REC_UNREADABLE, str(rec.file), rec.error, store=str(st.common))
        if other != hid and rec.home and any(_overlap(rec.home, p) for p in targets):
            raise refuse(WtaCase.USAGE_INVALID, str(path), f"shared home overlaps {rec.home}")
        if rec.home and _overlap(st.common, rec.home):
            raise refuse(WtaCase.USAGE_INVALID, str(path), f"store overlaps existing home {rec.home}")


def _registered(st: Store, checkout: str) -> Record:
    path = norm(checkout)
    reg = st.registration_at(path)
    rec = st.record_for(reg) if reg else None
    if not reg or reg.main or not reg.exists or not rec or not rec.data or not same(rec.checkout, path) or (
            not reg.branch or reg.branch != rec.data.get("branch") or reg.branch not in st.refs
            or worktree_state(st.common, reg.id, path) != "present"):
        raise refuse(WtaCase.USAGE_INVALID, checkout, "expected a live home on its recorded branch in this store")
    return rec


def _parent(st: Store, checkout: str, hid: str) -> Record:
    parent = _registered(st, checkout)
    if parent.home is None:
        raise refuse(WtaCase.USAGE_INVALID, checkout, "the parent must have a recorded --home directory")
    seen = {hid}
    current = parent.home_id
    while current is not None:
        if not isinstance(current, str) or current in seen or current not in st.records or not st.records[current].data:
            raise refuse(WtaCase.USAGE_INVALID, checkout, "cyclic or incomplete home ancestry")
        seen.add(current)
        current = st.records[current].data.get("parent_home_id")
    return parent


def do_reparent(args: Any, report: Report) -> None:
    common = locate(args.checkout)
    with store_lock(common):
        st = load(common)
        busy(st, args.checkout)
        rec = _registered(st, args.checkout)
        if not rec.data.get("parent_home_id") or not rec.data.get("base") or rec.home is None:
            raise refuse(WtaCase.USAGE_INVALID, args.checkout, "only a child home can be reparented")
        parent = _parent(st, args.parent_checkout, rec.home_id)
        if _overlap(rec.home, parent.home):
            raise refuse(WtaCase.USAGE_INVALID, args.checkout, "parent and child need separate home directories")
        write_record(st, rec.home_id, {**rec.data, "parent_home_id": parent.home_id})
        report.result = {"home_id": rec.home_id, "parent_home_id": parent.home_id, "base": rec.data["base"]}


def is_shared(st: Store) -> bool:
    return (st.wta_dir / "shared").exists() or any(
        (r.data or {}).get("parent_home_id") for r in st.records.values())


def namespace_owner(ref: str | None) -> str | None:
    """The home whose namespace ``ref`` is in (``refs/heads/home/<id>/...``), or None."""
    if ref and ref.startswith(NAMESPACE) and "/" in ref[len(NAMESPACE):]:
        return ref[len(NAMESPACE):].split("/", 1)[0]
    return None


def require_leaf(st: Store, hid: str | None, reg: Registration | None = None) -> None:
    if hid is None and reg is not None:
        # An interrupted act or external edit may leave only the namespace.
        hid = namespace_owner(reg.branch)
    if not hid or not is_shared(st):
        return
    for child, rec in st.records.items():
        if rec.data is None:
            raise refuse(WtaCase.REC_UNREADABLE, str(rec.file), rec.error, store=str(st.common))
        if rec.data.get("parent_home_id") == hid:
            raise refuse(WtaCase.USAGE_INVALID, hid, f"close or reparent child {child} first ({rec.checkout})")


def do_add_project(args: Any, report: Report) -> None:
    """A ticket uses a real project branch, outside the managed home namespace."""
    branch = args.branch
    ref = "refs/heads/" + branch
    if (branch.startswith("-") or ref.startswith(NAMESPACE) or branch == "HEAD"
            or git.run(["check-ref-format", ref]).code):
        raise refuse(WtaCase.USAGE_INVALID, branch, "invalid or reserved project branch")
    path = Path(args.path).absolute()
    common = store_common(Path(args.store))
    with store_lock(common):
        st = open_store(str(common))
        busy(st, str(path))
        if os.path.lexists(path) or _overlap(norm(path), common):
            raise refuse(WtaCase.USAGE_INVALID, str(path), "choose a new checkout path outside the Git directory")
        # HEAD and its ancestors are relative to the supplied worktree. The
        # common directory is shared for locking and creating branches only.
        sha = git.query(["-C", str(args.store), "rev-parse", "--verify", "--end-of-options",
                         f"{args.start}^{{commit}}"], subject=args.start).out.strip()
        step(["--git-dir", str(common), "worktree", "add", "-q", "-b", branch, "--", str(path), sha],
             None, f"create project worktree {path}")
        report.result = {"checkout": str(path), "branch": ref, "head": sha, "store": str(common)}


def do_sync_local(args: Any, report: Report) -> None:
    """Use a temporary index. Git fast-forwards the real checkout and protects ignored files."""
    from tempfile import TemporaryDirectory
    src, dest = norm(args.source), norm(args.checkout)
    common = store_common(dest)
    with store_lock(common), TemporaryDirectory() as tmp:
        st = open_store(str(common))
        busy(st, str(dest))
        reg = st.registration_at(dest)
        if (not is_shared(st) or not reg or reg.main or not src.is_dir() or _overlap(src, dest)
                or _overlap(src, common) or os.path.lexists(src / ".git")
                or not (common / "wta/local").is_file()):
            raise refuse(WtaCase.USAGE_INVALID, str(dest), "select a local snapshot and a plain source directory")
        ref = git.query(["symbolic-ref", "HEAD"], dest).out.strip()
        if not ref.startswith(NAMESPACE) or git.query(["status", "--porcelain", "-uall"], dest).out:
            raise refuse(WtaCase.USAGE_INVALID, str(dest), "save work and select the clean home branch first")
        head = git.query(["rev-parse", "HEAD"], dest).out.strip()
        prefix = ["--git-dir", str(common), "--work-tree", str(src)]
        def index(*argv):
            result = git.run([*prefix, *argv], src, env={"GIT_INDEX_FILE": str(Path(tmp) / "index")})
            if result.code:
                raise refuse(WtaCase.STEP_FAILED, str(src), result.err.strip()[:400])
            return result.out
        index("add", "-f", "-A", "--", ".")
        if any(row.startswith("160000 ") for row in index("ls-files", "--stage", "-z").split("\0")):
            raise refuse(WtaCase.USAGE_INVALID, str(src), "a nested repository cannot be imported as a file")
        tree = index("write-tree").strip()
        if tree != git.query(["rev-parse", "HEAD^{tree}"], dest).out.strip():
            commit = step(["-c", "user.name=skill-manager", "-c", "user.email=skill-manager@localhost",
                           "commit-tree", tree, "-p", head, "-m", "Refresh local unit"], dest, "snapshot local changes")
            step(["merge", "--ff-only", "--no-overwrite-ignore", commit.out.strip()], dest, "refresh local snapshot")
        report.result = {"checkout": str(dest), "head": git.query(["rev-parse", "HEAD"], dest).out.strip()}


def _import_local(args: Any, report: Report) -> None:
    """Build the import entirely outside the source. No origin points at a disposable stage."""
    source, root, dest = norm(args.local_dir), norm(args.store_root), norm(args.path)
    if (not source.is_dir() or _overlap(root, source) or _overlap(dest, source)
            or _overlap(root, dest) or (args.home and _overlap(root, norm(args.home)))
            or os.path.lexists(dest) or os.path.lexists(source / ".git")):
        raise refuse(WtaCase.USAGE_INVALID, str(source), "use a plain source and separate store and checkout paths")
    root.mkdir(parents=True, exist_ok=True)
    store = root / ("local-" + secrets.token_hex(16) + ".git")
    store.mkdir(mode=0o700)
    prefix = ["--git-dir", str(store)]
    try:
        step(["init", "-q", "--bare", "-b", "main", str(store)], None, "create local store")
        step([*prefix, "--work-tree", str(source), "add", "-f", "-A", "--", "."], source, "snapshot local files")
        index = git.query([*prefix, "ls-files", "--stage", "-z"]).out
        if any(entry.startswith("160000 ") for entry in index.split("\0")):
            raise refuse(WtaCase.USAGE_INVALID, str(source), "a nested repository cannot be imported as a file")
        tree = step([*prefix, "write-tree"], None, "write local tree").out.strip()
        commit = step([*prefix, "-c", "user.name=skill-manager", "-c", "user.email=skill-manager@localhost",
                       "commit-tree", tree, "-m", "Local unit snapshot"], None, "commit local tree").out.strip()
        step([*prefix, "update-ref", "refs/heads/main", commit, ""], None, "record local snapshot")
        (store / "index").unlink(missing_ok=True)
        (store / "wta").mkdir()
        (store / "wta/local").touch()
        (store / "wta/store.json").write_text(json.dumps({"schema": 1, "url": "", "created": time.time()}) + "\n")
    except (Stop, OSError):
        shutil.rmtree(store, ignore_errors=True)
        raise
    args.store, args.start, args.shared = str(store), commit, True
    _, head, branch = _add_locked(args, report, store, dest, args.home_id)
    report.result = {"store": str(store), "created_store": True, "home_id": args.home_id,
                     "checkout": str(dest), "branch": branch, "head": head}


def do_add(args: Any, report: Report) -> None:
    hid = args.home_id
    if not git.valid_ref_component(hid):
        raise refuse(WtaCase.USAGE_INVALID, hid, "a home id must be one valid ref component (no '/')")
    if not git.valid_ref_component(args.branch):
        raise refuse(WtaCase.USAGE_INVALID, args.branch, "a branch name must be one valid ref component")
    exclusions = getattr(args, "exclude_path", ())
    for item in exclusions:
        if (not item or any(part in ("", ".", "..", ".git") for part in item.split("/"))
                or any(c in item for c in "\r\n*?[]\\") or item != item.strip()):
            raise refuse(WtaCase.USAGE_INVALID, item, "a sparse exclusion must be a literal relative path")
    if exclusions and (getattr(args, "local_dir", None) or getattr(args, "import_clone", None)):
        raise refuse(WtaCase.USAGE_INVALID, "--exclude-path", "use exclusions only for repository checkouts")
    if getattr(args, "local_dir", None):
        if (not args.store_root or args.url or args.store or args.start or args.parent_checkout or args.import_clone):
            raise refuse(WtaCase.USAGE_INVALID, args.local_dir, "use --local-dir with --store-root and no other source")
        return _import_local(args, report)
    if args.store:
        spath = Path(args.store)
    elif args.store_root and args.url:
        spath = store_path_for(args.store_root, args.url)
    else:
        raise refuse(WtaCase.USAGE_INVALID, "--store", "name --store, or --store-root with --url")
    path = norm(args.path)
    if getattr(args, "parent_checkout", None) and not spath.exists():
        raise refuse(WtaCase.USAGE_INVALID, str(spath), "a parent checkout requires its existing store")
    if getattr(args, "shared", False) and not spath.exists():
        # Reject unsafe placement before creating directories or fetching into a new store.
        proposed = norm(spath)
        if _overlap(proposed, path) or (args.home and _overlap(proposed, norm(args.home))):
            raise refuse(WtaCase.USAGE_INVALID, str(spath), "a shared bare store must live outside home checkouts")
    legacy = getattr(args, "import_clone", None)
    if legacy:
        source = norm(legacy)
        if (args.start or args.parent_checkout or not args.url or not args.shared
                or not (source / ".git").is_dir() or (source / ".git").is_symlink()
                or Path(legacy).is_symlink() or _overlap(source, path) or _overlap(source, norm(spath))
                or os.path.lexists(path)):
            raise refuse(WtaCase.USAGE_INVALID, legacy, "use a standalone clone and a new path outside it with --shared and --url")
        if git.query(["-C", str(source), "config", "--get", "remote.origin.url"]).out.strip() != args.url:
            raise refuse(WtaCase.USAGE_INVALID, legacy, "the clone and store must have the same origin")
    with ExitStack() as held:
        created = False
        if not spath.exists():
            if not args.url:
                raise refuse(WtaCase.NOT_INSTALLED, str(spath), "no store here; pass --url to create it",
                             store=str(spath))
            created = held.enter_context(creating_store(spath, args.url, filtered=bool(exclusions)))
        st, head, branch = _add_locked(args, report, spath, path, hid, refresh=not created and bool(args.url))
    report.result = {"store": str(st.common), "created_store": created, "home_id": hid, "checkout": str(path),
                     "branch": branch, "head": head}
    if legacy:
        from types import SimpleNamespace
        from wta import plan
        preview = Report("release")
        plan.run_verb("release", SimpleNamespace(checkout=str(source), store=None, home_id=None,
                      worktree=None, yes=False, plan=None), preview)
        report.result.update(import_refs=args.import_refs, original=str(source), release=preview.result)
        report.findings.extend(preview.findings)


def _add_locked(args: Any, report: Report, spath: Path, path: Path, hid: str, *, refresh: bool = False) -> tuple[Store, str, str]:
    with store_lock(store_common(spath)):  # G3: nothing joins a store while an act holds it
        st = open_store(str(spath))
        busy(st, str(path))
        rec = st.records.get(hid)
        if rec is not None and rec.data is None:
            raise refuse(WtaCase.REC_UNREADABLE, str(rec.file), rec.error, store=str(st.common))
        branch = f"{NAMESPACE}{hid}/{args.branch}"
        if branch in st.bad_refs:
            raise refuse(WtaCase.REF_UNREADABLE, branch, st.bad_refs[branch], store=str(st.common), ref=branch)
        # git's own "checked out": HEAD, or a rebase or bisect in progress (DEF-MRC51-002)
        holder = next((r for r in st.registrations if branch in r.holds), None)
        if holder is not None:
            if not holder.exists:
                raise refuse(WtaCase.WT_MISSING, holder.label, f"{branch} is checked out there",
                             store=str(st.common), checkout=holder.label)
            raise refuse(WtaCase.WT_BRANCH_CHECKED_OUT, holder.label, f"{branch} is checked out at {holder.label}",
                         store=str(st.common), checkout=holder.label)
        if rec is not None and rec.checkout is not None:
            other = st.registration_at(rec.checkout)
            if other is not None:
                case = WtaCase.WT_BRANCH_CHECKED_OUT if other.exists else WtaCase.WT_MISSING
                raise refuse(case, other.label, f"home {hid} already holds this repository there",
                             store=str(st.common), checkout=other.label)
        if refresh:
            # Use only the reviewed origin and remote-tracking namespace. Never
            # apply a repository's arbitrary configured fetch refspec here.
            prefix = ["--git-dir", str(st.common)]
            if git.query([*prefix, "config", "--get", "remote.origin.url"]).out.strip() != args.url:
                raise refuse(WtaCase.USAGE_INVALID, str(spath), "stored origin differs from requested URL")
            step([*prefix, "fetch", "--no-tags", "--no-write-fetch-head", "--refmap=", "origin",
                  "+refs/heads/*:refs/remotes/origin/*"], None, "refresh origin")
            st = open_store(str(spath))
        parent_path = getattr(args, "parent_checkout", None)
        shared = getattr(args, "shared", False) or parent_path or is_shared(st)
        if parent_path and not args.home:
            raise refuse(WtaCase.USAGE_INVALID, hid, "a child needs its own --home directory")
        if shared:
            _shared_layout(st, hid, path, norm(args.home) if args.home else None)
        parent = _parent(st, parent_path, hid) if parent_path else None
        if parent and (args.start or branch in st.refs or rec):
            raise refuse(WtaCase.USAGE_INVALID, hid, "a child needs a new branch and takes its start from its parent")
        if shared:
            if args.home:
                marker = Path(args.home) / HOME_MARKER
                if marker.is_symlink() or (marker.exists() and set(read_home_marker(Path(args.home)) or {}) != {hid}):
                    raise refuse(WtaCase.USAGE_INVALID, str(marker), "invalid home marker")
            st.wta_dir.mkdir(exist_ok=True)
            (st.wta_dir / "shared").touch(exist_ok=True)
        if getattr(args, "import_clone", None):
            if branch in st.refs or rec or os.path.lexists(path):
                raise refuse(WtaCase.USAGE_INVALID, hid, "choose a new namespace and checkout for the import")
            # The imported refs outlive release of this home. A fresh namespace
            # prevents a later migration from overwriting an earlier branch.
            args.import_refs = f"refs/imports/{secrets.token_hex(16)}"
            args.start = args.import_refs + "/HEAD"
            step(["--git-dir", str(st.common), "fetch", "--atomic", "--no-tags", "--no-write-fetch-head",
                  "--refmap=", "--", str(norm(args.import_clone)),
                  "refs/heads/*:" + args.import_refs + "/heads/*", "HEAD:" + args.start],
                 None, "preserve local branches and HEAD")
        kept = None
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            if shared:
                raise refuse(WtaCase.USAGE_INVALID, str(path), "shared checkout destination became occupied")
            d = digest(path) if path.is_file() else _tree_digest(path)
            kept = path.with_name(f"{path.name}.kept-{(d or 'x').split(':')[-1][:12]}")
            os.rename(path, kept)
            report.add(WtaCase.CHECKOUT_PATH_OCCUPIED, str(path), f"kept aside at {kept}", checkout=str(path))
        made: str | None = None
        if branch not in st.refs:
            start = st.refs[parent.data["branch"]] if parent else args.start or _default_start(st)
            if not start:
                raise refuse(WtaCase.GIT_QUERY_FAILED, str(st.common), "the store has no commit to start a branch from")
            sha = git.query(["--git-dir", str(st.common), "rev-parse", "--verify", f"{start}^{{commit}}"],
                            subject=start).out.strip()
            step(["--git-dir", str(st.common), "update-ref", "-m", f"wta add: home {hid}", branch, sha, ""],
                 None, f"create {branch}")
            made = sha
        path.parent.mkdir(parents=True, exist_ok=True)
        exclusions = getattr(args, "exclude_path", ())
        checkout_options = ["--no-checkout"] if exclusions else []
        try:
            step(["--git-dir", str(st.common), "worktree", "add", "-q", *checkout_options,
                  str(path), branch[len("refs/heads/"):]],
                 None, f"add the worktree at {path}")
        except Stop:
            # Undo only what this add made: the branch it created (still at the commit it made it
            # at) and the path it kept aside. The store stays, created by this run or not (G6).
            if made is not None:
                git.effect(["--git-dir", str(st.common), "update-ref", "-d", branch, made])
            if kept is not None and not path.exists():
                os.rename(kept, path)
            raise
        head = git.query(["rev-parse", "HEAD"], cwd=path).out.strip()
        write_record(st, hid, {"checkout": str(path), "branch": branch, "home": str(norm(args.home)) if args.home else None,
                               "parent_home_id": parent.home_id if parent else (rec.data.get("parent_home_id") if rec else None),
                               "base": rec.data.get("base", head) if rec and not made else head, "added": time.time()})
        if args.home:
            write_home_marker(Path(args.home), hid, st.common)
            if shared and str(st.common) not in (read_home_marker(Path(args.home)) or {}).get(hid, []):
                raise refuse(WtaCase.STEP_FAILED, str(path), "checkout registered but home marker was not saved")
        if exclusions:
            # Register first so a failed materialization remains accounted for.
            # Only this new worktree gets sparse patterns and an index.
            step(["sparse-checkout", "set", "--no-cone", "/*", *["!/" + p for p in exclusions]],
                 path, "configure the declared install exclusions")
            step(["read-tree", "-mu", "HEAD"], path, "populate the sparse checkout")
        # A fresh checkout can leave thousands of entries with timestamps
        # indistinguishable from the index write. Let Git refresh this new
        # worktree's stat cache once. A missed optimization is harmless:
        # later read-only custody checks still ask Git for the full status.
        if (path / "skill-manager-repo.toml").is_file():
            git.run(["-c", "core.fsmonitor=false", "status", "--porcelain", "--untracked-files=no",
                     "--ignore-submodules=all"], cwd=path, env={"GIT_OPTIONAL_LOCKS": "1"})
    return st, head, branch


#: MRC-56 (R2G-E8): the file ``wta add --home H`` writes in H, so a home is found by what is in its
#: own directory -- not only through a record in a store the walk happens to reach.
HOME_MARKER = ".wta-home.json"


def read_home_marker(home: Path) -> dict[str, list[str]] | None:
    """``{home_id: [store, ...]}`` from ``home``'s marker; None when there is none or it cannot be
    parsed (the walk still names the home: the file is there)."""
    try:
        data = json.loads((home / HOME_MARKER).read_text())
        homes = data.get("homes") if isinstance(data, dict) else None
        if not isinstance(homes, dict):
            return None
        return {str(k): [str(x) for x in v] for k, v in homes.items() if isinstance(v, list)}
    except (OSError, ValueError):
        return None


def write_home_marker(home: Path, hid: str, common: Path) -> None:
    """Record in ``home`` that home ``hid`` holds a worktree of ``common``. Additive, written
    atomically. MRC-58 (R2H-E4): when ``home`` does not exist yet, the add creates it, marker first,
    so a home made after its first ``wta add --home`` is still found by its own directory."""
    try:
        home.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    homes = read_home_marker(home) or {}
    stores = homes.setdefault(hid, [])
    if str(common) not in stores:
        stores.append(str(common))
    tmp = home / f".{HOME_MARKER}.{os.getpid()}.tmp"
    try:
        tmp.write_text(json.dumps({"schema": 1, "homes": homes}, indent=2, sort_keys=True) + "\n")
        os.replace(tmp, home / HOME_MARKER)
    except OSError:
        tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------------- prune


def do_prune(args: Any, report: Report) -> None:
    """Forget registrations the operator names gone (``--gone``), never store-wide. Without
    --gone, name every missing registration and forget none."""
    if not args.store:
        raise refuse(WtaCase.USAGE_INVALID, "--store", "prune needs --store")
    common = store_common(args.store)
    with store_lock(common):
        st = load(common)
        busy(st)
        stale = st.stale()
        targets: list[Registration] = []
        findings: list[Finding] = []
        for g in [norm(x) for x in (args.gone or [])]:
            reg = st.registration_at(g) or st.registration_id(g.name)
            if reg is None or reg.main:
                findings.append(Finding(WtaCase.NOT_INSTALLED, str(g), "no registration recorded at this path; "
                                        + known(st), {"store": str(st.common)}))
            elif reg.exists:
                findings.append(Finding(WtaCase.NOT_INSTALLED, str(g), "its directory exists: a present worktree is "
                                        "removed (announce, then confirm), not pruned", {"store": str(st.common)}))
            else:
                rec = st.record_for(reg)
                require_leaf(st, rec.home_id if rec else None, reg)
                targets.append(reg)
        if not args.gone:
            findings += [Finding(WtaCase.WT_MISSING, r.label, f"HEAD {r.head or 'unreadable'}", st.remedy_fill(r.label))
                         for r in stale if r.locked is None]
        if findings:
            raise Stop(findings)
        for r in targets:
            rec = st.record_for(r)
            if rec is not None and rec.data is not None:
                write_record(st, rec.home_id, {**{k: v for k, v in rec.data.items() if k not in ("schema", "home_id")},
                                               "checkout": None})
            if r.admin.is_dir():
                try:
                    shutil.rmtree(r.admin)
                except OSError as exc:
                    raise refuse(WtaCase.STEP_FAILED, r.label, f"cannot remove {r.admin}: {exc}")
        for r in stale:
            if r not in targets:
                report.add(WtaCase.PRUNE_SIBLING_KEPT, r.label, "left in place: not named gone",
                           store=str(st.common))
    report.result = {"store": str(st.common), "pruned": [r.label for r in targets],
                     "kept_locked": [r.label for r in stale if r.locked is not None]}


# ---------------------------------------------------------------------- move-detect


def relink(admin: Path, new: Path, what: str) -> None:
    """Re-link a moved worktree: its ``.git`` file already names ``admin``; point
    ``admin/gitdir`` back at ``new/.git`` (relative when the registration was relative).

    This is the one link `git worktree repair` fixes for a moved worktree, written directly:
    `git worktree repair` also checks every OTHER registration of the store and exits 1 when
    any is broken, after it has already fixed this one, so its exit code says neither yes nor
    no about the target (found by the MRC-42 property run). Verified both ways afterwards; on
    failure the old link is put back."""
    gitdir_file = admin / "gitdir"
    old = gitdir_file.read_text() if gitdir_file.exists() else None
    target = new / ".git"
    value = os.path.relpath(target, admin) if (old and not Path(old.strip()).is_absolute()) else str(target)
    tmp = admin / ".gitdir.wta-tmp"
    tmp.write_text(value + "\n")
    os.replace(tmp, gitdir_file)
    try:
        written = gitdir_file.read_text().strip()
    except OSError as exc:
        written = f"(unreadable: {exc})"
    back = norm(Path(written) if Path(written).is_absolute() else admin / written) if written else None
    gd = git.run(["rev-parse", "--path-format=absolute", "--git-dir"], cwd=new)
    if back != norm(target) or gd.code != 0 or norm(gd.out.strip()) != norm(admin):
        if old is not None:
            gitdir_file.write_text(old)
        raise refuse(WtaCase.STEP_FAILED, what, f"after re-linking, {gitdir_file} names {written or 'nothing'} "
                     f"(want {target}) and git in {new} answers {gd.out.strip() or gd.err.strip()[:200]} "
                     f"(want {admin})")


def _gitfiles(roots: list[str], max_depth: int = 8) -> Iterator[Path]:
    for root in roots:
        base = norm(root)
        if not base.is_dir():
            continue
        depth0 = len(base.parts)
        for dirpath, dirnames, filenames in os.walk(base, onerror=lambda e: None):
            d = Path(dirpath)
            if ".git" in filenames:
                yield d / ".git"
            dirnames[:] = [x for x in dirnames if x not in (".git", "node_modules", ".venv")
                           and len(d.parts) - depth0 < max_depth]


def do_move_detect(args: Any, report: Report) -> None:
    """Find the directories that point back at stale registrations. Read only without --repair
    (no lock is taken). --repair takes the store's lock, refuses git locks (WTA-STORE-BUSY), a
    registration two directories claim (WTA-WT-MOVED, both named), a locked registration
    (WTA-WT-LOCKED), and re-links a directory only when git, asked from it, answers with that
    registration's admin directory."""
    common = store_common(args.store)
    if not args.repair:
        _move_detect(load(common), args, report)
        return
    with store_lock(common):
        st = load(common)
        busy(st)
        _move_detect(st, args, report)


def _move_detect(st: Store, args: Any, report: Report) -> None:
    stale = {str(r.admin): r for r in st.stale()}
    found: dict[str, list[Path]] = {}
    orphans: list[str] = []
    wroot = norm(st.common / "worktrees")
    for gf in _gitfiles(args.search or []):
        try:
            text = gf.read_text().strip()
        except OSError:
            continue
        if not text.startswith("gitdir:"):
            continue
        target = Path(text[len("gitdir:"):].strip())
        if not target.is_absolute():
            target = gf.parent / target
        target = norm(target)
        if str(target) in stale:
            if gf.parent not in found.setdefault(str(target), []):
                found[str(target)].append(gf.parent)
        elif target.parent == wroot and not target.exists():
            orphans.append(str(gf.parent))
    entries = []
    repairs: list[tuple[Registration, Path, dict[str, Any]]] = []
    findings: list[Finding] = []
    for admin, reg in sorted(stale.items()):
        cands = sorted(found.get(admin, []))
        e: dict[str, Any] = {"id": reg.id, "recorded": reg.label, "head": reg.head}
        if not cands:
            e.update(state="missing", case=WtaCase.WT_MISSING.id)
        else:
            e.update(state="moved", found_at=str(cands[0]), case=WtaCase.WT_MOVED.id, repaired=False)
            if len(cands) > 1:
                e["also_found_at"] = [str(c) for c in cands[1:]]
                if args.repair:
                    findings.append(Finding(WtaCase.WT_MOVED, reg.label, "two or more directories point back at this "
                                            "registration (copies); the engine does not pick one: "
                                            + ", ".join(str(c) for c in cands), st.remedy_fill(str(cands[0]))))
            elif args.repair and reg.locked is not None:
                findings.append(Finding(WtaCase.WT_LOCKED, reg.label, f"locked: {reg.locked}; found at {cands[0]}",
                                        st.remedy_fill(reg.label)))
            elif args.repair:
                gd = git.run(["rev-parse", "--path-format=absolute", "--git-dir"], cwd=cands[0])
                if gd.code != 0 or norm(gd.out.strip()) != norm(reg.admin):
                    findings.append(Finding(WtaCase.WT_MOVED, reg.label, f"{cands[0]} points back at this registration "
                                            f"but git does not answer from it as that worktree: {gd.err.strip()[:200]}",
                                            st.remedy_fill(str(cands[0]))))
                else:
                    repairs.append((reg, cands[0], e))
        entries.append(e)
    report.result = {"store": str(st.common), "registrations": entries,
                     "orphaned": [{"checkout": o, "case": WtaCase.WT_ORPHANED.id} for o in sorted(set(orphans))]}
    if findings:
        raise Stop(findings, result=report.result)
    for reg, new, e in repairs:
        relink(reg.admin, new, f"repair the worktree at {new}")
        e["repaired"] = True
        rec = st.record_for(reg)
        if rec is not None and rec.data is not None:
            write_record(st, rec.home_id, {**{k: v for k, v in rec.data.items() if k not in ("schema", "home_id")},
                                           "checkout": str(new)})
