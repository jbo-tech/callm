"""Transport for the opencode agent CLI (the `cli` extra, standard library only).

Two modes:
- `write`: the agent edits the working directory.
- `read_only`: the agent runs under an injected agent profile where `edit`,
  `bash` and `task` (subagents) are denied. Tests on opencode 2.0.12 showed
  that the built-in `plan` agent still lets the shell write, and that a
  subagent escapes a profile that only denies `edit` and `bash`. callm also
  compares the directory before and after, and reports a violation as an error.

In both modes `files_changed` lists the files created, modified or deleted
during the run (not-ignored files only), whatever state the tree was in before.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
from pathlib import Path

from callm.catalog import OpencodeEntry
from callm.result import Result, Usage

READ_ONLY_AGENT = "callm-readonly"
READ_ONLY_CONFIG = {
    "agent": {
        READ_ONLY_AGENT: {
            "mode": "primary",
            "description": "Read-only: no edits, no shell, no subagents",
            "permission": {"edit": "deny", "bash": "deny", "task": "deny"},
        }
    }
}


def binary() -> str:
    return os.environ.get("CALLM_OPENCODE_BIN", "opencode")


def call(
    name: str,
    entry: OpencodeEntry,
    prompt: str,
    workdir: Path,
    mode: str = "write",
    timeout: int | None = None,
) -> Result:
    if mode not in ("write", "read_only"):
        raise ValueError(f"Unknown mode {mode!r} (expected 'write' or 'read_only')")
    timeout = timeout or entry.timeout
    before = _snapshot(workdir)

    # --standalone: a private server per run, so the injected read-only
    # profile applies even when a background opencode service is running.
    command = [binary(), "run", "--format", "json", "--auto", "--standalone", "-m", entry.model]
    # opencode takes its working directory from $PWD, not from the process
    # cwd: without this, it works in the caller's directory.
    env = {**os.environ, "PWD": str(workdir)}
    if mode == "read_only":
        command += ["--agent", READ_ONLY_AGENT]
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(READ_ONLY_CONFIG)

    timed_out = False
    try:
        process = subprocess.Popen(
            command,
            cwd=workdir,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as exc:
        return _result(
            name, entry, status="error", error=f"cannot start {binary()}: {exc}"
        )
    try:
        stdout, stderr = process.communicate(prompt, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(process)
        stdout, stderr = process.communicate()

    events = _events(stdout)
    texts = [
        e["part"].get("text", "")
        for e in events
        if e.get("type") == "text" and e.get("part")
    ]
    errors = [_error_message(e) for e in events if e.get("type") == "error"]
    session_id = next((e["sessionID"] for e in events if e.get("sessionID")), None)
    usage, reported_cost, session_dir = _session_metrics(session_id, workdir)

    result = _result(
        name,
        entry,
        status="ok",
        text="\n\n".join(t for t in texts if t),
        usage=usage,
        cost=reported_cost if entry.billing == "token" else None,
        session_id=session_id,
    )
    if timed_out:
        result.status, result.error = (
            "timeout",
            f"killed after {timeout}s, the work may be partial",
        )
    elif errors:
        result.status, result.error = "error", "; ".join(errors)
    elif process.returncode != 0:
        result.status, result.error = (
            "error",
            f"exit {process.returncode}: {stderr.strip()[-500:]}",
        )
    elif not result.text:
        result.status, result.error = "error", "no text in the agent output"
    if session_dir is not None and Path(session_dir).resolve() != workdir.resolve():
        result.status = "error"
        result.error = f"opencode worked in {session_dir}, not in {workdir}"

    after = _snapshot(workdir)
    result.files_changed = sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))
    if mode == "read_only" and result.files_changed:
        result.status = "error"
        result.error = "read_only violated: the working directory changed"
    return result


def _result(name: str, entry: OpencodeEntry, **fields) -> Result:
    return Result(
        name=name,
        transport="opencode",
        model=entry.model,
        billing=entry.billing,
        **fields,
    )


def _kill_group(process: subprocess.Popen) -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
            process.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            continue
        except ProcessLookupError:
            return


def _events(stdout: str) -> list[dict]:
    events = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _error_message(event: dict) -> str:
    error = event.get("error")
    if isinstance(error, dict):
        return error.get("message") or error.get("type") or "unknown error"
    return str(error or "unknown error")


def _session_metrics(
    session_id: str | None, workdir: Path
) -> tuple[Usage, float | None, str | None]:
    """Read tokens, cost and directory of the session opencode just recorded.

    Best effort: anything unreadable comes back as None.
    """
    if not session_id:
        return Usage(), None, None
    try:
        proc = subprocess.run(
            [binary(), "session", "export", session_id],
            cwd=workdir,
            env={**os.environ, "PWD": str(workdir)},
            capture_output=True,
            text=True,
            timeout=30,
        )
        info = json.loads(proc.stdout).get("info", {})
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError, AttributeError):
        return Usage(), None, None
    tokens = info.get("tokens") or {}
    cache = tokens.get("cache") or {}
    usage = Usage(
        input_tokens=tokens.get("input"),
        output_tokens=tokens.get("output"),
        cache_read_tokens=cache.get("read"),
        cache_write_tokens=cache.get("write"),
    )
    cost = info.get("cost")
    directory = (info.get("location") or {}).get("directory")
    return usage, float(cost) if isinstance(cost, (int, float)) else None, directory


def _git(workdir: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(
            ["git", *args], cwd=workdir, capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout if proc.returncode == 0 else None


def _snapshot(workdir: Path) -> dict[str, tuple[int, int]]:
    """Path -> (size, mtime_ns) for every file that is not git-ignored."""
    listing = _git(workdir, "ls-files", "-co", "--exclude-standard", "-z")
    if listing is not None:
        paths = [p for p in listing.split("\0") if p]
    else:
        paths = []
        for root, dirs, files in os.walk(workdir):
            if ".git" in dirs:
                dirs.remove(".git")
            paths += [str(Path(root, f).relative_to(workdir)) for f in files]
    snapshot = {}
    for path in paths:
        try:
            stat = (workdir / path).stat()
        except OSError:
            continue
        snapshot[path] = (stat.st_size, stat.st_mtime_ns)
    return snapshot
