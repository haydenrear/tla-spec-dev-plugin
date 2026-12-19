#!/usr/bin/env python3
"""Build-and-test cost of tla-spec-dev in a fresh worktree home, with matching direct and Moon arms.

GOAL-moon-cache-savings baseline (epic monorepo-cache, MRC-29 #518; rerun by
MRC-40 #529 on the integrated tip).

Use a disposable source home. Pin the plugin to the same clean Git commit
in both arms. Each invocation allocates a fresh scratch directory and shares
only its own tool caches between the first and second homes. The Moon arm
repeats the Moon tasks in the first home before measuring the second one.
Both arms include the WTA tests. Plugin-level pytest and graph discovery run
directly in both arms. Home clone cost is reported separately.

A dedicated APFS volume isolates the free-space measurement from concurrent
writes. Host mode records idle noise alongside each reading. A linked source
can receive worktree registrations, so retain it for review after the run.

    python3 results/epic-monorepo-cache/baseline/moon/measure_tla_spec_dev.py \
        --source-home <fixture> --plugin-commit <sha> --out <direct>

Repeat with a new output directory, --moon <absolute executable> and
--baseline <direct>/reading.json. Use --only for a diagnostic subset.

Writes ``<out>/reading.json`` and per-step logs under ``<out>/logs/``.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "tla-spec-dev-build-cost/v1"
PLUGIN = "tla-spec-dev"

# (name, cwd relative to the plugin root, argv). The plugin README's own
# recipes; a step's exit code is recorded, a red test does not stop the run.
STEPS = [
    ("skt-pytest", "skills/skt",
     ["uv", "run", "--group", "dev", "pytest", "-q", "-p", "no:cacheprovider"]),
    ("plugin-pytest", ".",
     ["uv", "run", "--with", "pytest", "--with", "pyyaml", "-m", "pytest", "tests", "-q",
      "-p", "no:cacheprovider"]),
    ("git-epic-workflow-pytest", ".",
     ["uv", "run", "--with", "pytest", "--with", "pyyaml", "-m", "pytest",
      "skills/git-epic-workflow/scripts/tests", "-q", "-p", "no:cacheprovider"]),
    ("test-graph-scripts-pytest", ".",
     ["uv", "run", "--with", "pytest", "--with", "pyyaml", "-m", "pytest",
      "skills/test-graph/scripts/tests", "-q", "-p", "no:cacheprovider"]),
    ("graph-describe", ".",
     ["python3", "skills/test-graph/scripts/discover.py", "--test-graph-root", "test_graph",
      "sktHooks"]),
]


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def free_kib(path: Path) -> int:
    subprocess.run(["sync"], check=False)
    out = subprocess.run(["df", "-kP", str(path)], capture_output=True, text=True,
                         check=True).stdout.strip().splitlines()[-1].split()
    return int(out[3])


def idle(path: Path, samples: int = 5, gap: float = 1.0) -> dict:
    values = []
    for i in range(samples):
        values.append(free_kib(path))
        if i < samples - 1:
            time.sleep(gap)
    return {"samples": samples, "gap_s": gap, "spread_kib": max(values) - min(values),
            "drift_kib": values[0] - values[-1]}


def run(argv, cwd: Path, env: dict, log: Path, timeout: int) -> tuple[int, int]:
    log.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with log.open("w") as fh:
        fh.write(f"$ (cd {cwd} && {' '.join(argv)})\n")
        fh.flush()
        try:
            exit_code = subprocess.run(argv, cwd=cwd, env=env, stdout=fh,
                                       stderr=subprocess.STDOUT, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            exit_code = 124
            fh.write(f"\n[measure] timed out after {timeout}s\n")
        except FileNotFoundError as missing:
            exit_code = 127
            fh.write(f"\n[measure] {missing}\n")
    return exit_code, int((time.monotonic() - started) * 1000)


def tail(log: Path, n: int = 3) -> list[str]:
    try:
        return [l for l in log.read_text(errors="replace").splitlines() if l.strip()][-n:]
    except OSError:
        return []


def make_env(scratch: Path, home: Path, workspace: Path) -> dict:
    tools = scratch / "tool-caches"
    env = {k: v for k, v in os.environ.items()
           if k not in {"SKILL_MANAGER_HOME", "VIRTUAL_ENV", "PYTHONPATH"}}
    env.update({
        "SKILL_MANAGER_HOME": str(home),
        "CLAUDE_HOME": str(workspace),
        "CODEX_HOME": str(workspace / ".codex"),
        "GEMINI_HOME": str(workspace / ".gemini"),
        "SKILL_MANAGER_SHARED_STORE": str(tools / "sm-shared-store"),
        "MOON_HOME": str(tools / "moon"),
        "PROTO_HOME": str(tools / "proto"),
        "MOON_TELEMETRY": "false",
        "UV_CACHE_DIR": str(tools / "uv"),
        "UV_PYTHON_INSTALL_DIR": str(tools / "uv-python"),
        "UV_TOOL_DIR": str(tools / "uv-tools"),
        "PIP_CACHE_DIR": str(tools / "pip"),
        "npm_config_cache": str(tools / "npm"),
        "GRADLE_USER_HOME": str(tools / "gradle"),
        "GRADLE_OPTS": "-Dorg.gradle.daemon=false",
        "JBANG_DIR": str(tools / "jbang"),
        "JBANG_REPO": str(tools / "m2"),
        "JAVA_TOOL_OPTIONS": "-Djava.net.preferIPv6Addresses=true",
        "XDG_CACHE_HOME": str(tools / "xdg"),
    })
    return env


def plugin_root(home):
    linked = home / "repos" / PLUGIN
    return linked if linked.is_dir() else home / "plugins" / PLUGIN


def verified_commit(root, expected):
    def git(*argv):
        return subprocess.check_output(["git", "-C", str(root), *argv], text=True).strip()
    if Path(git("rev-parse", "--show-toplevel")).resolve() != root.resolve():
        raise ValueError(f"{root} is not a repository root")
    if git("rev-parse", "HEAD") != expected or git("status", "--porcelain"):
        raise ValueError(f"{root} must be clean at {expected}")


def steps_for(args):
    targets = {"skt-pytest": "skt:test", "git-epic-workflow-pytest": "git-epic-workflow:test",
               "test-graph-scripts-pytest": "test-graph:test"}
    for name, rel, argv in STEPS:
        if args.moon and name in targets:
            yield name, ".", [args.moon, "run", targets[name]]
        else:
            yield name, rel, argv
    yield "wta-test", "@engine", ([args.moon, "run", "wta:test"] if args.moon else
        ["uv", "run", "--project", "wta", "--frozen", "--group", "dev",
         "python", "-m", "pytest", "-q", "wta/tests"])


def measure_home(label: str, args, scratch: Path, out: Path) -> dict:
    workspace = scratch / f"home-{label}"
    home = workspace / ".skill-manager"
    for sub in (".claude", ".codex", ".gemini"):
        (workspace / sub).mkdir(parents=True, exist_ok=True)
    env = make_env(scratch, home, workspace)
    logs = out / "logs" / label
    record = {"label": label, "home": str(home), "idle_before": idle(scratch)}

    before = free_kib(scratch)
    code, ms = run([str(args.cli), "home", "clone", "--from", str(args.source_home),
                    "--to", str(home)], args.checkout, env, logs / "home-clone.log",
                   args.timeout)
    after = free_kib(scratch)
    record["clone"] = {"exit": code, "wall_ms": ms, "df_delta_kib": before - after,
                       "tail": tail(logs / "home-clone.log")}
    plugin = plugin_root(home)
    record["plugin_present"] = plugin.is_dir()
    if code or not plugin.is_dir():
        record["steps"] = []
        return record

    verified_commit(plugin, args.plugin_commit)
    engine = workspace / "engine"
    for directory in ("wta", ".moon"):
        shutil.copytree(args.checkout / directory, engine / directory,
                        ignore=shutil.ignore_patterns(".venv", "__pycache__", ".pytest_cache", "dist", ".git", "cache"))
    env["SKT_WTA"] = str(engine / "wta")
    env["SKT_REAL_WTA"] = env["SKT_WTA"]
    env["SKT_TG_GIW"] = str(plugin / "skills/git-issue-workflow")
    record["idle_before_steps"] = idle(scratch)
    steps = []
    start_free = free_kib(scratch)
    free = start_free
    total_ms = 0
    for name, rel, argv in steps_for(args):
        if args.only and name not in args.only:
            continue
        cwd = engine if rel == "@engine" else plugin / rel
        code, ms = run(argv, cwd, env, logs / f"{name}.log", args.timeout)
        now_free = free_kib(scratch)
        steps.append({"name": name, "cwd": rel, "argv": argv, "exit": code, "wall_ms": ms,
                      "df_delta_kib": free - now_free, "tail": tail(logs / f"{name}.log")})
        free = now_free
        total_ms += ms
    record["steps"] = steps
    record["build_test"] = {"wall_ms": total_ms, "df_delta_kib": start_free - free,
                            "every_step_exited_zero": all(s["exit"] == 0 for s in steps)}
    if label == "cold" and args.moon:
        repeat = []
        for step in steps:
            if step["argv"][0] != args.moon:
                continue
            log = logs / (step["name"] + "-repeat.log")
            code, ms = run(step["argv"], engine if step["cwd"] == "@engine" else plugin, env, log, args.timeout)
            repeat.append({"name": step["name"], "exit": code, "wall_ms": ms,
                           "first_ms": step["wall_ms"], "cached": "cached" in log.read_text(errors="replace")})
        record["repeat"] = repeat
    return record


def attach_volume(base: Path, size: str) -> Path:
    if not shutil.which("hdiutil"):
        raise SystemExit("--volume dedicated needs hdiutil (macOS); use --volume host")
    base.mkdir(parents=True, exist_ok=True)
    image, mnt = base / "volume.dmg", base / "mnt"
    mnt.mkdir(exist_ok=True)
    subprocess.run(["hdiutil", "create", "-size", size, "-fs", "APFS", "-type", "UDIF",
                    "-volname", "tla-spec-dev-cost", "-quiet", str(image)], check=True)
    subprocess.run(["hdiutil", "attach", str(image), "-mountpoint", str(mnt), "-nobrowse",
                    "-owners", "on", "-quiet"], check=True)
    return mnt


def detach_volume(base: Path) -> None:
    mnt = base / "mnt"
    subprocess.run(["hdiutil", "detach", str(mnt), "-quiet"], check=True)
    (base / "volume.dmg").unlink(missing_ok=True)
    try:
        mnt.rmdir()
    except OSError:
        pass


def main() -> int:
    here = Path(__file__).resolve()
    checkout = here.parents[4]
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--checkout", type=Path, default=checkout,
                   help="skill-manager checkout whose raw build drives the clone")
    p.add_argument("--source-home", type=Path, default=checkout / ".skill-manager",
                   help="home the fresh homes are cloned from (must hold plugins/tla-spec-dev)")
    p.add_argument("--scratch", type=Path, default=checkout / "build" / "tla-spec-dev-cost",
                   help="where the volume (or, with --volume host, the homes) live")
    p.add_argument("--volume", choices=["dedicated", "host"],
                   default="dedicated" if sys.platform == "darwin" else "host")
    p.add_argument("--volume-size", default="12g")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--timeout", type=int, default=3600, help="per step, seconds")
    p.add_argument("--only", nargs="*", help="run only these step names")
    p.add_argument("--keep", action="store_true", help="leave the homes and the volume")
    p.add_argument("--plugin-commit", required=True, help="same full clean plugin SHA for both arms")
    p.add_argument("--moon", help="absolute pinned Moon binary, omit for the direct baseline")
    p.add_argument("--baseline", type=Path, help="direct reading.json for the second-home comparison")
    args = p.parse_args()
    if args.moon and not Path(args.moon).is_absolute():
        p.error("--moon needs an absolute path")
    if args.baseline and not args.moon:
        p.error("--baseline compares the Moon arm to a direct run")
    args.checkout = args.checkout.resolve()
    args.source_home = args.source_home.resolve()
    args.cli = args.checkout / "skill-manager"
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    plugin_src = plugin_root(args.source_home)
    verified_commit(plugin_src, args.plugin_commit)
    baseline = json.loads(args.baseline.read_text()) if args.baseline else None
    if baseline and (baseline["moon"] or baseline["plugin_commit"] != args.plugin_commit
                     or baseline.get("only") != args.only):
        p.error("baseline must be direct and match the selected plugin commit and steps")

    allowed = {name for name, _, _ in steps_for(args)}
    if args.only is not None and (not args.only or set(args.only) - allowed):
        p.error(f"choose steps from {sorted(allowed)}")
    args.scratch.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="measurement-", dir=args.scratch.resolve()))
    if args.volume == "dedicated":
        scratch = attach_volume(base, args.volume_size).resolve() / "run"
    else:
        scratch = base / "run"
    scratch.mkdir(parents=True)

    def git(*a):
        return subprocess.run(["git", "-C", str(args.checkout), *a], capture_output=True,
                              text=True).stdout.strip()

    reading = {
        "schema": SCHEMA,
        "started_at": now(),
        "commit": git("rev-parse", "HEAD"),
        "dirty": bool(git("status", "--porcelain")),
        "plugin_commit": subprocess.run(["git", "-C", str(plugin_src), "rev-parse", "HEAD"],
                                        capture_output=True, text=True).stdout.strip() or None,
        "platform": {"os": platform.system(), "release": platform.release(),
                     "arch": platform.machine()},
        "volume": {"kind": args.volume, "size": args.volume_size if args.volume == "dedicated"
                   else None},
        "load_average_1m_start": os.getloadavg()[0],
        "moon": bool(args.moon), "only": args.only,
        "runner": (subprocess.check_output([args.moon, "--version"], text=True,
                   env=make_env(scratch, scratch / "version-home", scratch)).strip() if args.moon else None),
        "method": {
            "disk": "sync; df -kP on the scratch volume before and after each step; free-space "
                    "delta in KiB (positive = consumed); never du",
            "wall_time": "time.monotonic around each subprocess",
            "cold": "first fresh home cloned from the source home; every tool cache empty",
            "warm": "second fresh home cloned the same way; tool caches (uv, pip, gradle, "
                    "jbang, maven, Moon and proto) retained from the cold home",
            "steps": [{"name": n, "cwd": c, "argv": a} for n, c, a in steps_for(args)],
        },
        "homes": {},
    }
    try:
        for label in ("cold", "warm"):
            reading["homes"][label] = measure_home(label, args, scratch, args.out)
            reading["homes"][label]["load_average_1m_after"] = os.getloadavg()[0]
    finally:
        reading["finished_at"] = now()
        cold = reading["homes"].get("cold", {}).get("build_test", {})
        warm = reading["homes"].get("warm", {}).get("build_test", {})
        reading["summary"] = {
            "cold_wall_ms": cold.get("wall_ms"), "cold_df_delta_kib": cold.get("df_delta_kib"),
            "warm_wall_ms": warm.get("wall_ms"), "warm_df_delta_kib": warm.get("df_delta_kib"),
        }
        repeat = reading["homes"].get("cold", {}).get("repeat", [])
        if repeat and all(x["cached"] and not x["exit"] for x in repeat) and cold.get("every_step_exited_zero"):
            first_ms = sum(x["first_ms"] for x in repeat)
            if first_ms:
                reading["summary"]["repeat_wall_ratio"] = sum(x["wall_ms"] for x in repeat) / first_ms
        if (baseline and baseline["commit"] == reading["commit"] and baseline["volume"] == reading["volume"]
                and not reading["dirty"] and not baseline["dirty"]
                and baseline["homes"]["cold"].get("build_test", {}).get("every_step_exited_zero")
                and cold.get("every_step_exited_zero") and "build_test" in baseline["homes"]["warm"]):
            direct = baseline["homes"]["warm"]["build_test"]
            if warm.get("every_step_exited_zero") and direct["every_step_exited_zero"]:
                for metric in ("wall_ms", "df_delta_kib"):
                    if direct[metric] > 0 and warm[metric] >= 0:
                        reading["summary"]["second_home_ratio_" + metric] = warm[metric] / direct[metric]
        (args.out / "reading.json").write_text(json.dumps(reading, indent=2) + "\n")
        if not args.keep:
            if args.volume == "dedicated":
                detach_volume(base)
            else:
                subprocess.run(["chmod", "-R", "u+w", str(scratch)], check=False)
                shutil.rmtree(scratch, ignore_errors=True)
    print(json.dumps(reading["summary"], indent=2))
    return 0 if all(home.get("build_test", {}).get("every_step_exited_zero")
                    for home in reading["homes"].values()) and all(not r["exit"] for r in repeat) else 1


if __name__ == "__main__":
    sys.exit(main())
