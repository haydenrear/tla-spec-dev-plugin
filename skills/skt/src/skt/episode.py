"""The meta-harness episode transport shared by workflow roles."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

DEFAULT_STALL_TIMEOUT = 900
# How long past its own timeout an episode client may run before it is sent
# SIGTERM (which it turns into a cancel on the server).
EPISODE_GRACE = int(os.environ.get("SKT_EPISODE_GRACE") or os.environ.get("SKT_REGRESS_EPISODE_GRACE") or 300)

class AgentError(RuntimeError):
    def __init__(self, reason: str, fix: str | None = None, code: int = 2):
        super().__init__(reason)
        self.reason, self.fix, self.code = reason, fix, code

def find_meta_harness(explicit: str | None = None) -> str:
    for value in (explicit, os.environ.get("META_HARNESS_BIN")):
        if value:
            path = Path(value).expanduser()
            if not path.is_file():
                raise AgentError(f"meta-harness binary not found at {path}")
            return str(path.resolve())
    found = shutil.which("meta-harness")
    if found:
        return found
    raise AgentError(
        "meta-harness is not on PATH",
        fix="pass --meta-harness <binary> or set META_HARNESS_BIN "
            "(cargo build -p meta-harness in the meta-harness checkout)",
    )


AUTH_ENV = ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX")


def _agent_env() -> dict:
    # A session spawned from inside another agent session must not inherit its
    # identity. Its credentials are another matter: without them the agent has
    # nothing to log in with.
    return {k: v for k, v in os.environ.items()
            if k in AUTH_ENV or not (k == "CLAUDECODE" or k.startswith("CLAUDE_CODE_"))}

def _stop_group(proc: subprocess.Popen) -> None:
    """Stop a process and everything it started that stayed in its group."""
    for sig, grace in ((signal.SIGTERM, 20), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            continue


def start_private_server(command: list[str], attempt_dir: Path, log) -> tuple[subprocess.Popen, str]:
    """Start a ``serve`` for one attempt and return it with its base URL.

    meta-harness picks the port (``--port 0``) and says when it is ready
    (``wait-ready`` reads the port back from the attempt's ``server.json`` and
    waits on ``/readyz``), so there is no free-port guess to race and no
    endpoint to poll here.
    """
    serve = subprocess.Popen(
        [*command, "serve", "--port", "0"],
        stdout=log, stderr=subprocess.STDOUT, env=_agent_env(), cwd=str(attempt_dir),
        start_new_session=True,
    )
    ready = subprocess.run([*command, "wait-ready", "--timeout-seconds", "60"],
                           capture_output=True, text=True, env=_agent_env())
    try:
        answer = json.loads(ready.stdout)
    except ValueError:
        answer = None
    if ready.returncode == 0 and isinstance(answer, dict) and answer.get("base_url"):
        return serve, answer["base_url"]
    _stop_group(serve)
    if not isinstance(answer, dict):
        # Not a failed wait: this binary has no such command.
        raise AgentError(
            "this meta-harness has no `wait-ready` command, so it predates `serve --port 0` and "
            "per-episode tool lists",
            fix="pass a newer binary: --meta-harness <path to meta-harness>", code=2)
    raise AgentError(f"meta-harness serve did not become ready: {answer.get('reason') or 'no reason given'}",
                     code=3)


def trace_of(episode: dict) -> dict | None:
    """What the agent did, from the summary meta-harness puts in the result.

    None when the episode has no summary: no session was ever opened (the
    agent failed to start, the request was refused), or the server could not
    be asked. meta-harness folds its own events into this, so nothing here
    reads an event log or knows the event schema.
    """
    summary = episode.get("summary")
    if not isinstance(summary, dict):
        return None
    calls = summary.get("toolCalls") or {}
    return {
        "events": summary.get("eventCount", 0),
        "tool_calls": calls.get("total", 0),
        "agent_messages": summary.get("agentMessages", 0),
        "tools": dict(calls.get("byName") or {}),
        "violated": list((summary.get("toolPolicy") or {}).get("violated") or []),
        "last_tool": calls.get("last"),
        "last_event": (summary.get("lastEvent") or {}).get("ts"),
        "tokens": summary.get("tokens"),
        "cost_usd": (summary.get("cost") or {}).get("amount"),
        "finished": (summary.get("finished") or {}).get("outcome"),
    }


def save_request(attempt_dir, request, private_keys=()):
    saved = dict(request)
    saved["env"] = {key: "<supplied at launch>" if key in private_keys else value
                    for key, value in request.get("env", {}).items()}
    (attempt_dir / "request.json").write_text(json.dumps(saved, indent=2) + "\n")


def check_route(binary, directory, config, model, expected):
    command = [binary, "--project-root", str(directory)]
    if config:
        command.extend(["--config", config])
    try:
        proc = subprocess.run([*command, "providers"], capture_output=True, timeout=20, env=_agent_env())
    except subprocess.TimeoutExpired:
        raise AgentError("timed out reading the meta-harness provider table", code=3) from None
    if proc.returncode:
        raise AgentError("cannot read the meta-harness provider table")
    providers = json.loads(proc.stdout)
    if not isinstance(providers, list) or not all(
        isinstance(p, dict) and isinstance(p.get("transport"), dict)
        and isinstance(p["transport"].get("kind"), str)
        and (p.get("model_prefix") is None or isinstance(p["model_prefix"], str)) for p in providers
    ):
        raise AgentError("invalid meta-harness provider table", code=3)
    matches = [p for p in providers if model.startswith(p.get("model_prefix") or "")]
    if not matches:
        raise AgentError(f"no meta-harness provider routes {model}")
    provider = max(matches, key=lambda p: len(p.get("model_prefix") or ""))
    kind = provider["transport"]["kind"]
    if kind != {"http": "open_ai_compat", "acp": "acp_stdio"}[expected]:
        raise AgentError(f"{model} routes to {kind}; the role requested {expected}")


@contextmanager
def cancel_on_termination():
    """Unwind the owner on SIGTERM so the episode client gets to cancel its session."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    def terminate(signum, _frame):
        raise SystemExit(128 + signum)
    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


@cancel_on_termination()
def run_episode(binary: str, attempt_dir: Path, request: dict, base_url: str | None,
                stall_timeout: int = DEFAULT_STALL_TIMEOUT, harness_config: str | None = None, *,
                private_keys=(), transport=None) -> tuple[dict, str]:
    """Drive one episode. Starts a private ``serve`` unless ``base_url`` names one.

    Stopping an episode is meta-harness's job. An agent that goes quiet for
    ``stall_timeout`` seconds is ended by the request's ``idleTimeoutSeconds``,
    and one that runs past ``timeoutSeconds`` by the episode's own timeout;
    both come back as an outcome in the result. This function only waits. If
    the episode process itself overstays, it is sent SIGTERM, which it turns
    into a cancel on the server and a result that says ``cancelled``.

    The private server runs in its own process group, and the group is stopped
    when the episode ends, so nothing the agent started outlives the run unless
    it detached itself.
    """
    if stall_timeout and "idleTimeoutSeconds" not in request:
        request = {**request, "idleTimeoutSeconds": stall_timeout}
    command = [binary, "--project-root", str(attempt_dir)]
    if harness_config:
        command.extend(["--config", harness_config])
    request_path = attempt_dir / "request.json"
    result_path = attempt_dir / "episode.json"
    save_request(attempt_dir, request, private_keys)
    result_path.unlink(missing_ok=True)
    if transport and base_url is None:
        check_route(binary, attempt_dir, harness_config, request["model"], transport)
    if transport == "http" and base_url:
        raise AgentError("read-only HTTP review needs private serve with a verifiable provider config")
    serve = client = log = None
    launch_input = None
    try:
        if base_url is None:
            log = open(attempt_dir / "serve.log", "w")
            serve, base_url = start_private_server(command, attempt_dir, log)
        if private_keys:
            launch_input = tempfile.NamedTemporaryFile(mode="w", encoding="utf8", prefix="skt-episode-")
            json.dump(request, launch_input)
            launch_input.flush()
            request_path = Path(launch_input.name)
        client = subprocess.Popen(
            [*command, "episode", "--base-url", base_url,
             "--request", str(request_path), "--output", str(result_path)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            client.wait(timeout=request["timeoutSeconds"] + EPISODE_GRACE)
        except subprocess.TimeoutExpired:
            client.send_signal(signal.SIGTERM)   # the episode cancels on the server and reports it
            try:
                client.wait(timeout=90)
            except subprocess.TimeoutExpired:
                pass
    finally:
        if client is not None and client.poll() is None:
            client.terminate()
            try:
                client.wait(timeout=15)
            except subprocess.TimeoutExpired:
                client.kill()
                client.wait()
        if launch_input is not None:
            launch_input.close()
        if serve is not None:
            _stop_group(serve)
        if log is not None:
            log.close()
    try:
        result = json.loads(result_path.read_text())
        if not isinstance(result, dict):
            raise ValueError("expected episode object")
        if client.returncode and result.get("outcome") == "succeeded":
            result.update(outcome="failed", error=f"episode exited {client.returncode}")
        return result, base_url
    except (OSError, ValueError):
        return {"outcome": "failed", "error": "meta-harness episode wrote no result"}, base_url
