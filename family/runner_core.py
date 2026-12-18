#!/usr/bin/env python3
"""Shared mailbox loop for the repo runner family.

One core, many runners. Each runner script is thin: it names its
mailbox, declares the tools it needs on PATH, and supplies its verb
table. The core owns everything the runners share: the poll loop,
job parsing, result and status files, the audit log, the
single-instance guard, and the halt rules. It is the one place the
protocol lives, so a fix to the loop reaches every runner when
act-runner restarts them; the runners themselves carry only their
own verbs.

A job file names a verb and validated arguments; it can never carry
a command line. Verbs come in three kinds:

  - commands: one argv list and a timeout, run with shell=False.
  - handlers: a list of (argv, timeout) steps, run in order and
    stopped at the first failure, so a commit whose staging fails
    never reaches the commit step.
  - functions: an in-process Python callable returning
    (ok, exit_code, output). Used by act-runner, which manages
    processes instead of running repo commands.

A command that merely fails (red tests, a rejected commit) is
information, not a halt: its result is written and the loop
continues. An unknown verb, a malformed job, invalid arguments, or
a timeout halts the runner instead of being improvised around.

Stop a runner with Ctrl-C, or by creating a STOP file in its own
mailbox. Stopping act-runner does not stop its children: they keep
polling their own mailboxes.

Job files are strict: a job carries only "verb" and "args", and
each verb declares the argument keys it accepts. Unknown keys
halt the runner instead of being partly ignored. Job logs are
bounded; a timeout stops the whole process group.

Platform differences live in platform_adapter.py beside this
file. Native Windows support does not exist yet; runners refuse
to start on Windows. See docs/contributing-windows.md in the
mailbox-runners repository.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))

import platform_adapter

REPO_ROOT = Path(__file__).resolve().parent.parent
MAILBOX_PARENT = REPO_ROOT / "dev" / "agent-runner"

POLL_SECONDS = 0.5
REQUEST_RE = re.compile(r"^(\d{3,})\.request\.json$")
# Job logs keep at most this many characters, tail first, so a
# runaway command cannot fill the disk through its log file.
MAX_LOG_CHARS = 200_000

# Set by main() for the runner using this core.
LABEL = "runner"
MAILBOX = MAILBOX_PARENT
JOBS_DIR = MAILBOX / "jobs"
STATUS_FILE = MAILBOX / "status.json"
STOP_FILE = MAILBOX / "STOP"
AUDIT_FILE = MAILBOX / "audit.log"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def mailbox_path(name: str) -> Path:
    return MAILBOX_PARENT / name


def read_status(mailbox: Path) -> dict | None:
    try:
        data = json.loads((mailbox / "status.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def write_status(state: str, current_job: str | None, detail: str = "") -> None:
    payload = {
        "runner": LABEL,
        "state": state,
        "current_job": current_job,
        "updated_at": now_iso(),
        "pid": os.getpid(),
        "detail": detail,
    }
    tmp = STATUS_FILE.with_name(STATUS_FILE.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, STATUS_FILE)


def audit(line: str) -> None:
    with AUDIT_FILE.open("a", encoding="utf-8") as handle:
        handle.write(f"{now_iso()} {line}\n")


def bound_output(output: str) -> str:
    if len(output) <= MAX_LOG_CHARS:
        return output
    omitted = len(output) - MAX_LOG_CHARS
    return (f"[log truncated: {omitted} earlier characters omitted]\n"
            + output[-MAX_LOG_CHARS:])


def summarize(output: str, lines: int = 12) -> str:
    tail = [ln.rstrip() for ln in output.splitlines() if ln.strip()]
    return "\n".join(ln[:200] for ln in tail[-lines:])


def write_result(job_id: str, payload: dict) -> None:
    target = JOBS_DIR / f"{job_id}.result.json"
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)


def halt(job_id: str | None, verb: str | None, reason: str, write_job_result: bool = True) -> int:
    print(f"{LABEL}: HALT: {reason}", flush=True)
    audit(f"HALT job={job_id or '-'} verb={verb or '-'} reason={reason}")
    if write_job_result and job_id is not None:
        write_result(job_id, {
            "id": job_id,
            "verb": verb,
            "ok": False,
            "exit_code": None,
            "error": f"runner halted: {reason}",
            "started_at": now_iso(),
            "finished_at": now_iso(),
            "duration_s": 0,
            "summary": "",
            "log": None,
        })
    write_status("halted", None, reason)
    return 2


def run_job(
    job_id: str,
    request_path: Path,
    verbs: dict,
    handlers: dict,
    functions: dict,
    arg_keys: dict | None = None,
) -> int | None:
    """Run one job. Returns a halt exit code, or None to keep looping."""
    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return halt(job_id, None, f"malformed request JSON: {exc}")
    if not isinstance(request, dict):
        return halt(job_id, None, "request is not a JSON object")
    unknown = set(request) - {"verb", "args"}
    if unknown:
        return halt(job_id, None,
                    f"unknown job keys: {sorted(unknown)}")
    verb = request.get("verb")
    args = request.get("args", {})
    if verb not in verbs and verb not in handlers and verb not in functions:
        return halt(job_id, verb if isinstance(verb, str) else None, f"unknown verb: {verb!r}")
    if not isinstance(args, dict):
        return halt(job_id, verb, "args must be an object")
    allowed = (arg_keys or {}).get(verb, set())
    unknown_args = set(args) - set(allowed)
    if unknown_args:
        return halt(job_id, verb,
                    f"unknown args for {verb}: {sorted(unknown_args)}")

    print(f"{LABEL}: job {job_id} {verb} started", flush=True)
    write_status("running", job_id, verb)
    started_at = now_iso()
    started = time.monotonic()

    if verb in functions:
        try:
            ok, exit_code, output = functions[verb](args)
        except Exception as exc:  # a runner function failing is a runner fault: halt
            tb = traceback.format_exc()
            (JOBS_DIR / f"{job_id}.log").write_text(tb, encoding="utf-8")
            return halt(job_id, verb, f"function {verb} raised: {exc} (traceback in {job_id}.log)")
        output = bound_output(output)
        duration = round(time.monotonic() - started, 1)
        log_name = f"{job_id}.log"
        (JOBS_DIR / log_name).write_text(output, encoding="utf-8")
        write_result(job_id, {
            "id": job_id,
            "verb": verb,
            "ok": bool(ok),
            "exit_code": exit_code,
            "error": None if ok else output.splitlines()[0][:200] if output.strip() else f"{verb} refused",
            "started_at": started_at,
            "finished_at": now_iso(),
            "duration_s": duration,
            "summary": summarize(output),
            "log": log_name,
        })
        audit(f"job={job_id} verb={verb} exit={exit_code} duration={duration}s")
        print(f"{LABEL}: job {job_id} {verb} exit {exit_code} ({duration}s)", flush=True)
        write_status("idle", None)
        return None

    try:
        if verb in verbs:
            argv, timeout = verbs[verb](args)
            steps = [(argv, timeout)]
        else:
            steps = handlers[verb](args)
    except ValueError as exc:
        return halt(job_id, verb, f"invalid arguments: {exc}")

    timed_out = False
    outputs: list[str] = []
    exit_code: int | None = 0
    error = None
    for argv, step_timeout in steps:
        if len(steps) > 1:
            outputs.append(f"$ {' '.join(str(part) for part in argv)}")
        code, output, step_timed_out = platform_adapter.run_command(
            argv,
            cwd=REPO_ROOT,
            timeout=step_timeout,
            # Plain-text logs: no ANSI color codes in results.
            env={**os.environ, "NO_COLOR": "1", "FORCE_COLOR": "0"},
        )
        outputs.append(output)
        exit_code = code
        if step_timed_out:
            error = f"timed out after {step_timeout}s"
            timed_out = True
        if timed_out or exit_code != 0:
            break
    output = bound_output("\n".join(outputs))
    duration = round(time.monotonic() - started, 1)

    log_name = f"{job_id}.log"
    (JOBS_DIR / log_name).write_text(output, encoding="utf-8")
    write_result(job_id, {
        "id": job_id,
        "verb": verb,
        "ok": exit_code == 0,
        "exit_code": exit_code,
        "error": error,
        "started_at": started_at,
        "finished_at": now_iso(),
        "duration_s": duration,
        "summary": summarize(output),
        "log": log_name,
    })
    audit(f"job={job_id} verb={verb} exit={exit_code} duration={duration}s")
    print(f"{LABEL}: job {job_id} {verb} exit {exit_code} ({duration}s)", flush=True)
    if timed_out:
        return halt(job_id, verb, error or "timeout", write_job_result=False)
    write_status("idle", None)
    return None


def main(
    *,
    label: str,
    mailbox_name: str,
    verbs: dict | None = None,
    handlers: dict | None = None,
    functions: dict | None = None,
    required_tools: list[str] | None = None,
    on_start: Callable[[], None] | None = None,
    arg_keys: dict | None = None,
) -> int:
    global LABEL, MAILBOX, JOBS_DIR, STATUS_FILE, STOP_FILE, AUDIT_FILE
    LABEL = label
    MAILBOX = MAILBOX_PARENT / mailbox_name
    JOBS_DIR = MAILBOX / "jobs"
    STATUS_FILE = MAILBOX / "status.json"
    STOP_FILE = MAILBOX / "STOP"
    AUDIT_FILE = MAILBOX / "audit.log"
    verbs = verbs or {}
    handlers = handlers or {}
    functions = functions or {}
    try:
        platform_adapter.ensure_supported(label)
    except NotImplementedError as exc:
        print(str(exc), flush=True)
        return 2

    for tool in required_tools or []:
        if not shutil.which(tool):
            print(f"{LABEL}: {tool} not found on PATH; refusing to start", flush=True)
            return 1
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    prior = read_status(MAILBOX)
    if prior is not None and prior.get("state") == "running":
        pid = prior.get("pid")
        if isinstance(pid, int) and platform_adapter.pid_alive(pid):
            print(f"{LABEL}: another instance is running (pid {pid}); refusing to start", flush=True)
            return 1
    print(f"{LABEL}: repo {REPO_ROOT}", flush=True)
    print(f"{LABEL}: mailbox {MAILBOX}", flush=True)
    print(f"{LABEL}: verbs {', '.join(sorted({**verbs, **handlers, **functions}))}", flush=True)
    print(f"{LABEL}: watching for jobs; Ctrl-C or a STOP file ends the loop", flush=True)
    audit("START")
    write_status("idle", None)
    if on_start is not None:
        try:
            on_start()
        except Exception as exc:
            print(f"{LABEL}: on-start hook failed (continuing): {exc}", flush=True)
            audit(f"on-start hook failed: {exc}")
    try:
        while True:
            if STOP_FILE.exists():
                print(f"{LABEL}: STOP file found; stopping", flush=True)
                audit("STOP file")
                write_status("stopped", None, "STOP file")
                return 0
            pending = []
            for entry in JOBS_DIR.iterdir():
                match = REQUEST_RE.match(entry.name)
                if match and not (JOBS_DIR / f"{match.group(1)}.result.json").exists():
                    pending.append((int(match.group(1)), match.group(1), entry))
            if not pending:
                time.sleep(POLL_SECONDS)
                continue
            pending.sort()
            _, job_id, path = pending[0]
            outcome = run_job(job_id, path, verbs, handlers, functions,
                              arg_keys=arg_keys)
            if outcome is not None:
                return outcome
    except KeyboardInterrupt:
        print(f"\n{LABEL}: interrupted; stopping", flush=True)
        audit("STOP keyboard interrupt")
        write_status("stopped", None, "keyboard interrupt")
        return 0
