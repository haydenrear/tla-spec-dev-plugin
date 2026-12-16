"""One-hop sync between registered homes. A dry run never changes either index."""
from typing import Any
import tempfile

from wta import git
from wta.cases import WtaCase
from wta.ops import _registered, busy, step, store_lock
from wta.outcome import Report, refuse
from wta.store import load, locate


def do_sync(args: Any, report: Report) -> None:
    common = locate(args.checkout)
    with store_lock(common):
        st = load(common)
        busy(st, args.checkout)
        src = _registered(st, args.source)
        dst = _registered(st, args.checkout)
        if src.data.get("parent_home_id") != dst.home_id and dst.data.get("parent_home_id") != src.home_id:
            raise refuse(WtaCase.USAGE_INVALID, args.checkout, "sync only between a child and its immediate parent")
        source, target = (st.refs[r.data["branch"]] for r in (src, dst))

        def answer(status: str, detail: str) -> None:
            report.result = {"status": status, "detail": detail, "from": source, "to": target}
        for path in (src.checkout, dst.checkout):
            if git.query(["--no-optional-locks", "status", "--porcelain", "--untracked-files=all",
                          "--ignore-submodules=none"], cwd=path).out:
                return answer("HELD_BACK", f"commit or save changes in {path} before syncing")

        def ancestor(a: str, b: str) -> bool:
            return git.query(["merge-base", "--is-ancestor", a, b], cwd=dst.checkout, allow_codes=(0, 1)).code == 0
        if ancestor(source, target):
            return answer("UNCHANGED", "destination already contains the source commit")
        ff = ancestor(target, source)
        # merge-ort can overwrite ignored files even with --no-overwrite-ignore.
        # read-tree --dry-run also skips some ignored paths. Check the
        # resulting tree against all untracked files, including ignored ones.
        def safe_update(tree: str, env=None) -> bool:
            local = set(git.query(["ls-files", "--others", "-z"], cwd=dst.checkout).out.split("\0"))
            local.discard("")
            if not local:
                return True
            incoming = git.run(["diff-tree", "-r", "--no-renames", "--name-only", "-z", target, tree],
                               cwd=dst.checkout, env=env)
            if incoming.code or incoming.err:
                return False

            def parents(paths):
                return {path[:i] for path in paths for i, char in enumerate(path) if char == "/"}

            changed = set(incoming.out.split("\0"))
            return not (local & (changed | parents(changed)) or changed & parents(local))

        if ff and not safe_update(source):
            return answer("HELD_BACK", "destination contains files that would be overwritten")
        if not ff:
            if not args.merge:
                return answer("HELD_BACK", "branches diverged, review and use --merge")
            if git.version() < (2, 38):
                return answer("HELD_BACK", "merge preview needs Git 2.38 or newer")
            # merge-tree writes new objects even for a conflict. Keep the preview
            # out of the shared store, including during a close-out/dry run.
            with tempfile.TemporaryDirectory() as objects:
                env = {"GIT_OBJECT_DIRECTORY": objects,
                       "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(common / "objects")}
                check = git.run(["merge-tree", "--write-tree", target, source], cwd=dst.checkout,
                                env=env)
                if not check.code and not safe_update(check.out.splitlines()[0], env):
                    return answer("HELD_BACK", "destination contains files that would be overwritten")
            if check.code not in (0, 1):
                raise refuse(WtaCase.GIT_QUERY_FAILED, args.checkout, check.err[:400], checkout=args.checkout)
            if check.code:
                return answer("CONFLICTED", "merge conflicts, both checkouts unchanged")
        if not args.check:
            step(["-c", "user.name=skill-manager", "-c", "user.email=skill-manager@localhost",
                  "merge", "--no-edit", "--no-overwrite-ignore", "--ff-only" if ff else "--no-ff", source], dst.checkout, "sync home branch")
        answer("UPDATED" if ff else "MERGED", f"{'fast-forward' if ff else 'merge'} from {source}")
