#!/usr/bin/env python3
"""Activation runner: starts and restarts the repo's other runners.

This runner runs no repo commands. It owns the other runners'
processes. One verb, `activate`, with a target argument: git, ver,
or all. A job also carries args.confirm == "activate", so the verb
can never fire from a malformed job.

  {"verb": "activate", "args": {"target": "all", "confirm": "activate"}}

For each target it compile-checks the child's script first and
refuses to touch a healthy instance when the script does not parse.
Then it stops the old process through the child's own STOP file
(the runner's designed stop path: it finishes its current job,
then exits on its own) and starts a fresh one, detached, with its
output appended to the child's runner.log. The child's own
status.json stays the source of truth for whether it is up; act
also records each spawn in the child's child.json (pid,
started_at). A child that will not stop after ten seconds gets
SIGTERM, then SIGKILL, to its pid only, never its process group,
because group signalling to a detached child can be refused with
EPERM on macOS. A stop failure is reported as refused, never a
crash: act keeps looping.

On its own boot act-runner starts whichever children are down and
leaves running ones alone; restarting a live child is what an
activate job is for. Stopping act-runner does not stop its
children: they keep polling their own mailboxes.

Usage: python3 scripts/act-runner.py
Mailbox: dev/agent-runner/act/
This is the one runner the owner starts by hand. It is also the
only runner whose script an edit can reach without its own
restart: after editing act-runner.py itself, the owner restarts it
by hand, and it re-activates the children from there.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import platform_adapter
import runner_core

SCRIPTS_DIR = runner_core.REPO_ROOT / "scripts"
CHILDREN = {"git": "git-runner.py", "ver": "ver-runner.py"}
STOP_WAIT_SECONDS = 10
START_WAIT_SECONDS = 5


def alive(pid: int) -> bool:
    # Reap our own children first: a child that stopped itself
    # stays a zombie until its parent reaps it, and a liveness
    # probe reports a zombie as alive. The adapter reaps before
    # probing, so a cleanly stopped child reads as dead.
    return platform_adapter.pid_alive(pid, reap_children=True)


def child_pid(name: str) -> int | None:
    mailbox = runner_core.mailbox_path(name)
    status = runner_core.read_status(mailbox)
    pid = status.get("pid") if status else None
    if isinstance(pid, int) and alive(pid):
        return pid
    try:
        record = json.loads((mailbox / "child.json").read_text(encoding="utf-8"))
        pid = record.get("pid")
        if isinstance(pid, int) and alive(pid):
            return pid
    except (OSError, json.JSONDecodeError, AttributeError):
        pass
    return None


def child_log(name: str) -> Path:
    return runner_core.mailbox_path(name) / "runner.log"


def stop_child(name: str, pid: int) -> str:
    """Stop a child through its own STOP file; escalate only if it
    will not go. Returns "" on a clean stop, or a reason string when
    the child is still alive. Never raises: a child that will not
    stop is reported, never a crash."""
    mailbox = runner_core.mailbox_path(name)
    stop_file = mailbox / "STOP"
    try:
        stop_file.write_text("", encoding="utf-8")
    except OSError as exc:
        return f"could not write STOP file: {exc}"
    deadline = time.monotonic() + STOP_WAIT_SECONDS
    while time.monotonic() < deadline:
        if not alive(pid):
            break
        time.sleep(0.2)
    if alive(pid):
        platform_adapter.terminate(
            pid, grace_seconds=5, kill_grace_seconds=2,
            reap_children=True)
    try:
        stop_file.unlink()
    except OSError:
        pass
    if alive(pid):
        return f"pid {pid} would not stop"
    return ""


def spawn_child(name: str) -> int:
    script = SCRIPTS_DIR / CHILDREN[name]
    mailbox = runner_core.mailbox_path(name)
    mailbox.mkdir(parents=True, exist_ok=True)
    log_path = child_log(name)
    with open(log_path, "ab") as handle:
        proc = platform_adapter.spawn_detached(
            [sys.executable, str(script)],
            cwd=runner_core.REPO_ROOT,
            stdout=handle,
            stderr=handle,
        )
    (mailbox / "child.json").write_text(
        json.dumps({"pid": proc.pid, "started_at": runner_core.now_iso()}),
        encoding="utf-8",
    )
    return proc.pid


def wait_child_up(name: str, pid: int, timeout: float = START_WAIT_SECONDS) -> bool:
    mailbox = runner_core.mailbox_path(name)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = runner_core.read_status(mailbox)
        if (
            status is not None
            and status.get("pid") == pid
            and status.get("state") in ("idle", "running")
        ):
            return True
        if not alive(pid):
            return False
        time.sleep(0.2)
    return alive(pid)


def activate_one(name: str, *, restart: bool) -> tuple[str, str]:
    script = SCRIPTS_DIR / CHILDREN[name]
    try:
        source = script.read_text(encoding="utf-8")
        compile(source, str(script), "exec")
    except (OSError, SyntaxError) as exc:
        return "refused", f"{CHILDREN[name]} does not compile: {exc}"
    try:
        pid = child_pid(name)
        if pid is not None:
            if not restart:
                return "already-running", f"pid {pid}"
            reason = stop_child(name, pid)
            if reason:
                return "refused", reason
        pid = spawn_child(name)
    except Exception as exc:
        return "refused", f"{type(exc).__name__}: {exc}"
    if not wait_child_up(name, pid):
        return "started-but-exited", f"pid {pid} did not come up; see {child_log(name)}"
    return ("restarted" if restart else "started"), f"pid {pid}"


def do_activate(args: dict) -> tuple[bool, int | None, str]:
    if args.get("confirm") != "activate":
        raise ValueError('activate needs args.confirm == "activate"')
    target = args.get("target")
    if target not in ("git", "ver", "all"):
        raise ValueError("activate needs args.target: git, ver, or all")
    names = ["git", "ver"] if target == "all" else [target]
    lines: list[str] = []
    ok = True
    for name in names:
        outcome, detail = activate_one(name, restart=True)
        lines.append(f"{name}: {outcome} {detail}")
        if outcome == "refused":
            ok = False
    return ok, 0 if ok else 1, "\n".join(lines)


def boot() -> None:
    for name in CHILDREN:
        outcome, detail = activate_one(name, restart=False)
        print(f"act-runner: boot {name}: {outcome} {detail}", flush=True)
        runner_core.audit(f"boot {name}: {outcome} {detail}")


FUNCTIONS = {"activate": do_activate}
ARG_KEYS = {"activate": {"target", "confirm"}}

if __name__ == "__main__":
    sys.exit(runner_core.main(
        label="act-runner",
        mailbox_name="act",
        functions=FUNCTIONS,
        on_start=boot,
        arg_keys=ARG_KEYS,
    ))
