"""Project branches have their own names. Only WTA owns checkout mutations."""
from pathlib import Path
import shlex
import sys
import subprocess

from . import wta


def request(start, args):
    try:
        engine = wta.locate(wta._session_home(start))
        catalog = wta.catalog_meaning(engine.catalog())
        timeout = wta.passthrough_deadline()
    except wta.WtaNotFound as exc:
        return {"client_case": "SKM-WTA-UNAVAILABLE", "skt_error": exc.message()}
    except Exception as exc:
        return {"client_case": "SKM-WTA-DISAGREES", "skt_error": str(exc)}
    doc = wta.run_json(engine, args, timeout=timeout, catalog=catalog)
    if "skt_error" not in doc and wta.exit_code_for(doc, catalog):
        doc["skt_error"] = "\n".join(wta.refusal_lines(doc, catalog)) or str(doc.get("cases"))
    return doc


def create(start, path, branch, commit):
    target = Path(path).resolve()
    doc = request(start, ["add-project", "--store", str(Path(start).resolve()),
                          "--path", str(target), "--branch", branch, "--from", commit])
    result = doc.get("result", {})
    if (doc.get("outcome") != "ok" or doc.get("skt_error")
            or result.get("checkout") != str(target) or result.get("branch") != "refs/heads/" + branch):
        from .wt import WtError
        raise WtError(doc.get("skt_error", "unexpected WTA checkout identity"),
                      exit_code=doc.get("exit_code") or 21, cases=doc.get("cases", []))


def retirement(start, path, command, *, yes=False, plan=None, reviewed=None):
    """Close a nested home and the worktree in separate, individually reviewed steps."""
    target = Path(path).absolute()
    home = target / ".skill-manager"
    from . import lifecycle, ticket_integrity
    from .sweep import gates_off
    pointer = target / ".git"
    if not pointer.exists():
        return 20, False, [f"pointer_missing: inspect {target} and use git worktree repair"]
    if (target.is_symlink() or home.is_symlink() or pointer.is_symlink()
            or not pointer.is_file() or (home.exists() and not home.is_dir())):
        return 20, False, ["Cannot verify the linked checkout at " + str(target)]
    def identity(directory, flag):
        proc = subprocess.run(["git", "-C", str(directory), "rev-parse", "--path-format=absolute", flag],
                              capture_output=True, text=True, timeout=10)
        return Path(proc.stdout.strip()).resolve() if not proc.returncode and proc.stdout.strip() else None
    common = identity(start, "--git-common-dir")
    if (not common or identity(target, "--git-common-dir") != common
            or identity(target, "--show-toplevel") != target.resolve()
            or Path.cwd().resolve().is_relative_to(target.resolve())):
        return 20, False, ["Refusing a foreign checkout or a close from inside its target."]
    if bool(plan) != yes:
        return 2, False, ["Confirmation requires both --yes and --plan DIGEST."]
    check = ticket_integrity.check(start, target)
    if not gates_off() and (not check.intact or check.retained):
        lines = ["integrity recheck", *check.summary_lines(), *check.fixes()]
        if check.retained:
            lines.append("Move retained evidence outside the ticket before retirement.")
        return 20, False, lines
    # A plugin's external state refuses before the home goes, so a refusal keeps both.
    gate = lifecycle.Gate(target)
    refused = gate.run("check")
    if refused:
        return lifecycle.REFUSED_EXIT, False, refused
    nested = home.is_dir()
    args = ["close-out", "--home", str(home)] if nested else ["close-out", "--worktree", str(target)]
    released = []
    if yes and gate and not nested:
        # Release only for the reviewed set: wta would refuse a changed one after the release.
        now = request(start, args)
        if "skt_error" in now:
            return now.get("exit_code") or 21, False, [now.get("client_case", ""), now["skt_error"]]
        ann = wta.announcement_of(now["result"], required=True)
        if ann["plan"] != plan:
            return 20, False, ["The deletion set is no longer the reviewed plan. Nothing was released or deleted.",
                               *wta.announcement_lines("close-out", ann,
                                                       shlex.join([*command, "--yes", "--plan", ann["plan"]]))]
        refused = gate.run("release")
        if refused:
            return lifecycle.REFUSED_EXIT, False, refused
        released = [f"Plugin state for {target} is already released. Closing again repeats the release."]
    if yes:
        args.extend(["--yes", "--plan", plan])
    doc = request(start, args)
    if "skt_error" in doc:
        return doc.get("exit_code") or 21, False, [doc.get("client_case", ""), doc["skt_error"], *released]
    if doc["outcome"] == "announced":
        ann = wta.announcement_of(doc["result"], required=True)
        if reviewed is not None:
            reviewed.append(ann["plan"])
        confirm = shlex.join([*command, "--yes", "--plan", ann["plan"]])
        return 0, False, wta.announcement_lines("close-out", ann, confirm)
    if not yes or doc["outcome"] != "ok" or (home if nested else target).exists():
        return 21, False, ["WTA did not confirm removal of the selected path.", *released]
    if nested:
        if check.manifest:
            ticket_integrity.declare(start, target, home_closed=True)
        return 0, False, ["Home closed. Review the remaining checkout with " + shlex.join(command)]
    return 0, True, [f"Closed {target}"]


def close(start, path, command, **kwargs):
    rc, removed, lines = retirement(start, path, command, **kwargs)
    print("\n".join(lines), file=sys.stderr if rc else sys.stdout)
    return rc, removed
