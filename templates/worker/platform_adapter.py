#!/usr/bin/env python3
"""Platform adapter: the one place operating-system differences live.

Mailbox Runners is proven on macOS and expected to work on Linux.
Native Windows support is contributor-led and does not exist yet:
on Windows every function here fails closed with a clear message
instead of signalling processes unsafely. If you run Windows and
want to build the adapter, see docs/contributing-windows.md in the
mailbox-runners repository. A pull request is the recommended
route.

This file is duplicated byte-identical into each component that
needs process functions (watchdog, conductor, runner family,
examples, templates), because each component must stay readable
and runnable on its own after it is copied into a repository.
A test in the repository root proves the copies stay identical.
Edit every copy in the same change, or the test fails.

The adapter owns exactly the operations where operating systems
disagree:

  - process identity: the live command line for a pid, so callers
    can refuse to signal a stranger that reused the pid
  - pid liveness, including reaping zombie children
  - spawning a detached process that outlives its parent
  - terminate escalation: graceful signal, grace wait, identity
    re-verification, force kill
  - running a command with a timeout that stops the whole
    process group, so a timed-out job leaves no orphans
  - installing SIGTERM/SIGINT handlers
  - the default worker PATH directories

Everything above this layer, the mailbox protocol and the verb
contract, is identical on every platform.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

WINDOWS_MESSAGE = (
    "Mailbox Runners does not support native Windows yet. "
    "Windows support is contributor-led: see "
    "docs/contributing-windows.md in the mailbox-runners "
    "repository and consider sending a pull request."
)


def is_windows() -> bool:
    return sys.platform == "win32"


def ensure_supported(component: str = "Mailbox Runners") -> None:
    """Refuse to start on Windows, clearly and before any work."""
    if is_windows():
        raise NotImplementedError(f"{component}: {WINDOWS_MESSAGE}")


def _require_posix() -> None:
    if is_windows():
        raise NotImplementedError(WINDOWS_MESSAGE)


def process_command(pid: int) -> str | None:
    """Live command line for pid, or None when pid is not running."""
    _require_posix()
    proc_cmdline = Path(f"/proc/{pid}/cmdline")
    try:
        data = proc_cmdline.read_bytes()
        if data:
            return data.replace(b"\0", b" ").decode(
                "utf-8", "replace").strip()
    except OSError:
        pass
    try:
        out = subprocess.run(
            ["ps", "-o", "command=", "-p", str(pid)],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    command = out.stdout.strip()
    return command or None


def pid_alive(pid, *, reap_children: bool = False) -> bool:
    """True when pid names a live process.

    With reap_children, a zombie child of this process is reaped
    first and reported dead, because kill(pid, 0) reports a zombie
    as alive even though the child has already exited.
    """
    _require_posix()
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if reap_children:
        try:
            done, _ = os.waitpid(pid, os.WNOHANG)
            if done == pid:
                return False
        except (ChildProcessError, OSError):
            pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def spawn_detached(argv, *, cwd=None, stdout=None, stderr=None,
                   env=None) -> subprocess.Popen:
    """Start a process in its own session, detached from the parent."""
    _require_posix()
    return subprocess.Popen(
        argv, cwd=cwd, stdout=stdout, stderr=stderr,
        stdin=subprocess.DEVNULL, start_new_session=True, env=env,
    )


def _wait_dead(pid: int, seconds: float, reap_children: bool) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not pid_alive(pid, reap_children=reap_children):
            return True
        time.sleep(0.05)
    return not pid_alive(pid, reap_children=reap_children)


def terminate(pid: int, *, grace_seconds: float,
              kill_grace_seconds: float = 2.0,
              verify=None, reap_children: bool = False) -> str:
    """Escalating stop for one pid. Returns the outcome:

      "already-dead"  pid was not alive; nothing was signalled
      "refused"       verify(pid) failed; nothing (more) signalled
      "stopped"       the graceful signal ended the process
      "killed"        the force kill ended the process
      "alive"         the process survived both signals

    verify, when given, is called before each signal and must
    return True only when the live process is still the expected
    one. Identity is re-verified before the force kill, because
    the process could exit and the pid be reused during the grace
    wait. Only the pid is signalled, never its process group:
    group signalling to a detached child is refused with EPERM on
    macOS in some configurations, and the pid is the identity the
    caller verified.
    """
    _require_posix()
    if not pid_alive(pid, reap_children=reap_children):
        return "already-dead"
    if verify is not None and not verify(pid):
        return "refused"
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return "already-dead"
    except PermissionError:
        return "refused"
    if _wait_dead(pid, grace_seconds, reap_children):
        return "stopped"
    if verify is not None and not verify(pid):
        return "refused"
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return "stopped"
    except PermissionError:
        return "refused"
    if _wait_dead(pid, kill_grace_seconds, reap_children):
        return "killed"
    return "alive"


def run_command(argv, *, cwd=None, env=None, timeout=None):
    """Run argv with shell=False. Returns (returncode, output,
    timed_out). On timeout the whole process group is stopped,
    graceful signal first, force kill after a short wait, so a
    timed-out job cannot leave orphan grandchildren behind.
    returncode is None when the command timed out.
    """
    _require_posix()
    proc = subprocess.Popen(
        argv, cwd=cwd, env=env, shell=False,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    try:
        output, _ = proc.communicate(timeout=timeout)
        return proc.returncode, output or "", False
    except subprocess.TimeoutExpired:
        pass
    # The command runs in its own session, so its process group id
    # is its pid. Signal the group; fall back to the pid alone if
    # the platform refuses the group signal.
    for sig, wait in ((signal.SIGTERM, 2.0), (signal.SIGKILL, 2.0)):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.send_signal(sig)
            except (ProcessLookupError, OSError):
                break
        try:
            output, _ = proc.communicate(timeout=wait)
            return None, output or "", True
        except subprocess.TimeoutExpired:
            continue
    try:
        output, _ = proc.communicate(timeout=2)
    except subprocess.TimeoutExpired:
        output = ""
    return None, output or "", True


def install_stop_handlers(callback) -> None:
    """Call callback(signum, frame) on SIGTERM and SIGINT."""
    _require_posix()
    signal.signal(signal.SIGTERM, callback)
    signal.signal(signal.SIGINT, callback)


def default_worker_path_dirs() -> tuple[str, ...]:
    """PATH directories prepended for spawned workers by default.

    A login-time supervisor such as launchd gives the watchdog,
    and therefore the conductor, a minimal PATH that names neither
    Homebrew nor per-user tool bins. Workers that shell out to
    tools then refuse to start after a restart, even though the
    same workers start fine from a terminal. Spawning workers with
    an explicit PATH fixes that class of failure. The owner can
    override this list in the conductor registry; these defaults
    are the common macOS and Linux locations.
    """
    return (
        "~/.local/bin",
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
    )
