#!/usr/bin/env python3
"""Single-worker template: copy this folder and make it yours.

A worker owns one domain, exposes a small list of fixed verbs,
and serves one mailbox. This template ships two example verbs:

  ping        read-only, no arguments, proves the mailbox loop
  write-note  mutating, writes one note file inside notes/,
              requires args.confirm == "write-note"

Replace the example verbs with your domain's verbs. Keep the
rules that make a worker safe to hand to an agent:

  - A job names one fixed verb and validated arguments. A job
    never carries a command line.
  - Unknown verbs, unknown job keys, unknown argument keys,
    malformed jobs, and invalid arguments halt the worker.
    A failed verb is information: result written, loop continues.
  - Mutating verbs require args.confirm equal to the verb name,
    and the owner approves the exact action before the job is
    written. The confirm argument is an intent gate, not
    authentication: anyone who can write to the mailbox can
    invoke every verb the worker exposes.
  - Every path argument resolves inside an allowlisted root.
  - Every job leaves a result file with an exit code, a bounded
    log, a status file, and an audit line. Evidence over
    self-report.

Mailbox: mailbox/ beside this script (jobs/, status.json,
audit.log, STOP). Start by hand for a first proof, then register
the worker with the conductor for supervision.

Platform differences live in platform_adapter.py beside this
script. Native Windows support does not exist yet; the worker
refuses to start on Windows. See docs/contributing-windows.md in
the mailbox-runners repository.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import platform_adapter

SCRIPT_DIR = Path(__file__).resolve().parent
MAILBOX = SCRIPT_DIR / "mailbox"
JOBS_DIR = MAILBOX / "jobs"
STATUS_FILE = MAILBOX / "status.json"
STOP_FILE = MAILBOX / "STOP"
AUDIT_FILE = MAILBOX / "audit.log"
NOTES_DIR = SCRIPT_DIR / "notes"
LABEL = "example-worker"
POLL_SECONDS = 0.5
REQUEST_RE = re.compile(r"^(\d{3,})\.request\.json$")
NOTE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
MAX_LOG_CHARS = 200_000
NOTE_MAX_CHARS = 50_000


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def write_status(state, current_job, detail=""):
    payload = {"runner": LABEL, "state": state,
               "current_job": current_job, "updated_at": now_iso(),
               "pid": os.getpid(), "detail": detail}
    tmp = STATUS_FILE.with_name(STATUS_FILE.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n",
                   encoding="utf-8")
    os.replace(tmp, STATUS_FILE)


def audit(line):
    with AUDIT_FILE.open("a", encoding="utf-8") as handle:
        handle.write(f"{now_iso()} {line}\n")


def write_result(job_id, payload):
    target = JOBS_DIR / f"{job_id}.result.json"
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n",
                   encoding="utf-8")
    os.replace(tmp, target)


def summarize(output, lines=12):
    tail = [ln.rstrip() for ln in output.splitlines() if ln.strip()]
    return "\n".join(ln[:200] for ln in tail[-lines:])


def halt(job_id, verb, reason):
    print(f"{LABEL}: HALT: {reason}", flush=True)
    audit(f"HALT job={job_id or '-'} verb={verb or '-'} "
          f"reason={reason}")
    if job_id is not None:
        write_result(job_id, {
            "id": job_id, "verb": verb, "ok": False,
            "exit_code": None,
            "error": f"runner halted: {reason}",
            "started_at": now_iso(), "finished_at": now_iso(),
            "duration_s": 0, "summary": "", "log": None})
    write_status("halted", None, reason)
    return 2


# -- verbs -----------------------------------------------------------
# Each verb is a function taking validated args and returning
# (ok, exit_code, output). Raise ValueError for invalid arguments;
# the loop halts on ValueError, because a job the worker cannot
# validate is a job the worker must not improvise around.

def do_ping(args):
    return True, 0, "pong"


def do_write_note(args):
    if args.get("confirm") != "write-note":
        raise ValueError('write-note needs args.confirm == '
                         '"write-note"')
    name = args.get("name")
    if (not isinstance(name, str) or not NOTE_NAME_RE.match(name)
            or ".." in name):
        raise ValueError("write-note needs args.name as a simple "
                         "file name")
    text = args.get("text")
    if not isinstance(text, str) or not text:
        raise ValueError("write-note needs args.text as a "
                         "non-empty string")
    if len(text) > NOTE_MAX_CHARS:
        raise ValueError("write-note text too large")
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    target = (NOTES_DIR / name).resolve()
    if NOTES_DIR.resolve() not in target.parents:
        raise ValueError("note path must stay inside notes/")
    target.write_text(text, encoding="utf-8")
    return True, 0, f"wrote notes/{name} ({len(text)} characters)"


FUNCTIONS = {"ping": do_ping, "write-note": do_write_note}
ARG_KEYS = {
    "ping": set(),
    "write-note": {"name", "text", "confirm"},
}


def run_job(job_id, request_path):
    """Run one job. Returns a halt exit code, or None to continue."""
    try:
        request = json.loads(request_path.read_text(
            encoding="utf-8"))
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
    if verb not in FUNCTIONS:
        return halt(job_id,
                    verb if isinstance(verb, str) else None,
                    f"unknown verb: {verb!r}")
    if not isinstance(args, dict):
        return halt(job_id, verb, "args must be an object")
    unknown_args = set(args) - ARG_KEYS[verb]
    if unknown_args:
        return halt(job_id, verb,
                    f"unknown args for {verb}: "
                    f"{sorted(unknown_args)}")
    print(f"{LABEL}: job {job_id} {verb} started", flush=True)
    write_status("running", job_id, verb)
    started_at = now_iso()
    started = time.monotonic()
    try:
        ok, exit_code, output = FUNCTIONS[verb](args)
    except ValueError as exc:
        return halt(job_id, verb, f"invalid arguments: {exc}")
    output = output[-MAX_LOG_CHARS:]
    duration = round(time.monotonic() - started, 1)
    log_name = f"{job_id}.log"
    (JOBS_DIR / log_name).write_text(output, encoding="utf-8")
    write_result(job_id, {
        "id": job_id, "verb": verb, "ok": bool(ok),
        "exit_code": exit_code,
        "error": None if ok else (
            output.splitlines()[0][:200] if output.strip()
            else f"{verb} refused"),
        "started_at": started_at, "finished_at": now_iso(),
        "duration_s": duration, "summary": summarize(output),
        "log": log_name})
    audit(f"job={job_id} verb={verb} exit={exit_code} "
          f"duration={duration}s")
    print(f"{LABEL}: job {job_id} {verb} exit {exit_code} "
          f"({duration}s)", flush=True)
    write_status("idle", None)
    return None


def main() -> int:
    try:
        platform_adapter.ensure_supported(LABEL)
    except NotImplementedError as exc:
        print(str(exc), flush=True)
        return 2
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        prior = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        prior = None
    if isinstance(prior, dict) and prior.get("state") == "running":
        pid = prior.get("pid")
        if isinstance(pid, int) and platform_adapter.pid_alive(pid):
            print(f"{LABEL}: another instance running (pid {pid})",
                  flush=True)
            return 1
    print(f"{LABEL}: mailbox {MAILBOX}", flush=True)
    print(f"{LABEL}: verbs {', '.join(sorted(FUNCTIONS))}",
          flush=True)
    audit("START")
    write_status("idle", None)
    try:
        while True:
            if STOP_FILE.exists():
                audit("STOP file")
                write_status("stopped", None, "STOP file")
                return 0
            pending = []
            for entry in JOBS_DIR.iterdir():
                match = REQUEST_RE.match(entry.name)
                if match and not (
                        JOBS_DIR
                        / f"{match.group(1)}.result.json").exists():
                    pending.append(
                        (int(match.group(1)), match.group(1), entry))
            if not pending:
                time.sleep(POLL_SECONDS)
                continue
            pending.sort()
            outcome = run_job(pending[0][1], pending[0][2])
            if outcome is not None:
                return outcome
    except KeyboardInterrupt:
        write_status("stopped", None, "keyboard interrupt")
        return 0


if __name__ == "__main__":
    sys.exit(main())
