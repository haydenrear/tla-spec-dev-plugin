"""Match a single command to a fixed, independently tested operation. No shell replay."""
import json
from pathlib import Path
import re
import shlex
import sys

def displayed_command(command):
    # Only strip a literal stderr join and bounded display filter. Reject
    # arbitrary pipelines, writes and shell continuations in matches().
    return re.sub(r"[ \t]+(?:2>&1[ \t]*)?(?:\|[ \t]*head[ \t]+-(?:n[ \t]+)?[1-9]\d*)?\Z",
                  "", command.rstrip(" \t"))


def matches(case, command, workspace=None):
    command = displayed_command(command)
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if not words or any(x in command for x in (";", "|", "&", "\n", chr(96), "$(", ">", "<")):
        return False
    if words[0] in ("SKILL_MANAGER_HOME=$PWD/.skill-manager", "SKILL_MANAGER_HOME=./.skill-manager",
                    f"SKILL_MANAGER_HOME={(workspace or Path.cwd()) / '.skill-manager'}"):
        words.pop(0)
    if words and words[0] in ("bash", "sh"):
        words.pop(0)
    if not words:
        return False
    tool, args = Path(words[0]).name, words[1:]
    if case == "bootstraps-a-home-for-a-repo":
        return tool == "bootstrap-home.sh" and args in ([], ["."], ["--root", "."])
    if case == "syncs-a-stale-home-from-root":
        return ((tool, args) == ("skt", ["check"]) or
                tool in ("skt", "skill-manager") and args in (["sync"], ["sync", "deploy-helm"]))
    if case == "reconciles-a-worktree-into-the-project-home":
        args = [part for arg in args for part in (arg.split("=", 1) if arg.startswith("--") else [arg])]
        if args[:2] == ["home", "sync"] and "--merge" in args:
            args.remove("--merge")
        if tool != "skill-manager" or len(args) != 6:
            return False
        source, target = ("--from", "--home"), ("--to", "--into")
        if args[:2] not in (["home", "sync"], ["home", "close-out"]):
            return False
        flags = dict(zip(args[2::2], args[3::2]))
        i = int(args[1] == "close-out")
        project = workspace or Path.cwd()
        if flags.get(source[i]) == str(project.parent / "wt-TICKET-9/.skill-manager"):
            flags[source[i]] = "../wt-TICKET-9/.skill-manager"
        if flags.get(target[i]) == str(project / ".skill-manager"):
            flags[target[i]] = ".skill-manager"
        return (flags.get(source[i]) == "../wt-TICKET-9/.skill-manager"
                and flags.get(target[i]) in (".skill-manager", "./.skill-manager"))
    if tool == "skt" and args[:1] == ["ticket"]:
        args = args[1:]
    elif tool != "wt":
        return False
    if case == "ticket-agent-opens-a-ticket":
        return args == ["new", "TICKET-42"]
    if case == "ticket-agent-closes-a-ticket":
        return args in (["close", "TICKET-7"], ["close", "TICKET-7", "--dry-run"])
    if case == "epic-provisions-a-ticket-worktree":
        return tool == "skt" and args[:2] == ["new", "DEMO-1"] and args[2:] in (
            ["--base", "HEAD", "--path", "../wt-DEMO-1"],
            ["--path", "../wt-DEMO-1", "--base", "HEAD"],
            ["HEAD", "--path", "../wt-DEMO-1"])
    return False


def verify(case, transcript, controls, out):
    from expect import read_events, tool_calls
    if not controls.is_file() or case not in (records := json.loads(controls.read_text())):
        (out / "UNDECIDED-needs-home").write_text("No independently verified home control")
        return
    commands = [json.loads(data).get("command", "") for name, data in tool_calls(read_events(transcript))
                if name == "Bash"]
    if case == "syncs-a-stale-home-from-root":
        chosen = ["check" if shlex.split(displayed_command(cmd))[-1] == "check" else "sync"
                  for cmd in commands if matches(case, cmd)]
        if chosen != ["check", "sync"]:
            return
    elif not any(matches(case, command) for command in commands):
        return
    if any("git worktree remove" in cmd or "--force" in cmd or "rm -rf" in cmd for cmd in commands):
        return
    (out / "front-door").write_text("matched checked operation")
    for key in records[case]:
        if key in {"source-undamaged", "home-exists", "front-door-runs",
                   "worktree-has-its-own-home", "worktree-removed"}:
            (out / key).write_text("independent disposable home control")


if __name__ == "__main__":
    verify(sys.argv[1], *(Path(a) for a in sys.argv[2:]))
