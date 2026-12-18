#!/usr/bin/env python3
"""Watchdog: the immutable root of the Mailbox Runners architecture.

The architecture has three layers: watchdog, conductor, workers.
The watchdog runs perpetually with the machine. The watchdog
checks exactly one conductor: heartbeat, activate, kill, restart.
The watchdog holds no registry, knows no workers, runs no repo
commands, and accepts no general job protocol. The conductor owns
the registry of workers and all worker lifecycle. Workers are the
fixed-verb mailbox runners.

The watchdog never changes once running, except in extreme
circumstances by the owner's hand. Changing watchdog code means
the owner stops the watchdog, edits or replaces the file, and
starts the watchdog again by hand. That manual restart is a
feature: the root of trust changes only when the owner says so.

Config: one small JSON file the owner edits by hand before first
start. Default path is watchdog.json beside this script. Fields:

  conductor_script        absolute path to the conductor script
  conductor_args          extra argv list for the conductor
  python_executable       interpreter used to start the conductor
  heartbeat_file          file the conductor rewrites as heartbeat
  pid_file                file the watchdog writes conductor pid to
  log_file                watchdog log, appended
  check_interval_seconds  heartbeat check cadence
  heartbeat_stale_seconds heartbeat age that counts as stale
  restart_backoff_seconds delay before each successive restart
  max_restarts_per_window crash-loop cap inside the window
  restart_window_seconds  crash-loop window length
  stop_grace_seconds      wait after SIGTERM before SIGKILL

Conductor contract: the watchdog starts the conductor as
[python_executable, conductor_script, --heartbeat, heartbeat_file,
*conductor_args]. The conductor rewrites the heartbeat file at a
cadence well under heartbeat_stale_seconds. The conductor exits
cleanly on SIGTERM when the conductor can.

Control surface, minimal by design. The owner runs:
  watchdog.py run                the perpetual loop
  watchdog.py status             print conductor state as JSON
  watchdog.py start-conductor    ask the loop to start conductor
  watchdog.py stop-conductor     ask the loop to stop conductor
  watchdog.py restart-conductor  ask the loop to restart conductor
Control commands write one request file beside the pid file. The
loop consumes the request file. No other command surface exists.

Pid-reuse guard: before any kill signal, the watchdog reads the
live process command line and refuses to signal a pid whose
command line does not name the conductor script. A dead conductor
pid can be reused by an unrelated process; the guard keeps the
watchdog from killing a stranger.

Crash-loop cap: restarts inside restart_window_seconds are capped
at max_restarts_per_window, with backoff between restarts. When
the cap engages, the watchdog logs the cap and stops restarting
until the owner issues start-conductor or restart-conductor.

Stopping the watchdog itself: SIGTERM or SIGINT ends the loop and
leaves the conductor running. The conductor outlives a watchdog
restart; the new watchdog re-adopts the conductor from the pid
file after the pid-reuse guard verifies the process.

Platform differences live in platform_adapter.py beside this
script. Native Windows support does not exist yet; the watchdog
refuses to start on Windows. See docs/contributing-windows.md.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import platform_adapter

DEFAULTS = {
    "conductor_args": [],
    "python_executable": sys.executable,
    "check_interval_seconds": 5.0,
    "heartbeat_stale_seconds": 30.0,
    "restart_backoff_seconds": [2.0, 5.0, 15.0, 30.0, 60.0],
    "max_restarts_per_window": 5,
    "restart_window_seconds": 600.0,
    "stop_grace_seconds": 10.0,
}
REQUIRED = ("conductor_script", "heartbeat_file", "pid_file", "log_file")
REQUESTS = ("start-conductor", "stop-conductor", "restart-conductor")


def load_config(path: Path) -> dict:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("config must be a JSON object")
    unknown = set(raw) - set(DEFAULTS) - set(REQUIRED)
    if unknown:
        raise ValueError(f"unknown config fields: {sorted(unknown)}")
    config = dict(DEFAULTS)
    config.update(raw)
    for field in REQUIRED:
        if not isinstance(config.get(field), str) or not config[field]:
            raise ValueError(f"config field {field} must be a non-empty string")
    if not isinstance(config["conductor_args"], list) or not all(
        isinstance(a, str) for a in config["conductor_args"]
    ):
        raise ValueError("conductor_args must be a list of strings")
    return config


def process_command(pid: int) -> str | None:
    """Live command line for pid, or None when pid is not running."""
    return platform_adapter.process_command(pid)


def pid_alive(pid: int) -> bool:
    # Reap zombie children: a crashed conductor the watchdog
    # spawned stays a zombie until reaped, and a zombie must
    # read as dead, not alive.
    return platform_adapter.pid_alive(pid, reap_children=True)


class Watchdog:
    def __init__(self, config: dict):
        self.config = config
        self.conductor_script = str(Path(config["conductor_script"]).expanduser())
        self.heartbeat_file = Path(config["heartbeat_file"]).expanduser()
        self.pid_file = Path(config["pid_file"]).expanduser()
        self.log_file = Path(config["log_file"]).expanduser()
        self.request_file = self.pid_file.with_name("watchdog.request")
        self.state_file = self.pid_file.with_name("watchdog.state.json")
        self.child: subprocess.Popen | None = None
        self.desired = "running"
        self.restart_times: deque[float] = deque()
        self.backoff_index = 0
        self.next_restart_at = 0.0
        self.awaiting_restart = False
        self.started_once = False
        self.cap_engaged = False
        self._load_state()

    # -- state and logging -------------------------------------------------
    def log(self, message: str) -> None:
        line = f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {message}\n"
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        with self.log_file.open("a", encoding="utf-8") as handle:
            handle.write(line)

    def _load_state(self) -> None:
        try:
            state = json.loads(self.state_file.read_text(encoding="utf-8"))
            if state.get("desired") in ("running", "stopped"):
                self.desired = state["desired"]
        except (OSError, ValueError):
            pass

    def _save_state(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(
            json.dumps({"desired": self.desired}) + "\n", encoding="utf-8"
        )

    # -- conductor identity ------------------------------------------------
    def recorded_pid(self) -> int | None:
        try:
            return int(self.pid_file.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None

    def verified_pid(self) -> int | None:
        """Recorded pid, only when the live process is the conductor."""
        pid = self.recorded_pid()
        if pid is None or not pid_alive(pid):
            return None
        command = process_command(pid)
        if command is None or self.conductor_script not in command:
            return None
        return pid

    def heartbeat_age(self, now: float) -> float | None:
        try:
            return now - self.heartbeat_file.stat().st_mtime
        except OSError:
            return None

    # -- lifecycle ---------------------------------------------------------
    def start_conductor(self, reason: str) -> bool:
        if self.verified_pid() is not None:
            self.log(f"start skipped ({reason}): conductor already running")
            return True
        argv = [
            self.config["python_executable"],
            self.conductor_script,
            "--heartbeat", str(self.heartbeat_file),
            *self.config["conductor_args"],
        ]
        self.heartbeat_file.parent.mkdir(parents=True, exist_ok=True)
        self.pid_file.parent.mkdir(parents=True, exist_ok=True)
        log_handle = self.log_file.open("a", encoding="utf-8")
        self.child = platform_adapter.spawn_detached(
            argv, stdout=log_handle, stderr=subprocess.STDOUT,
        )
        log_handle.close()
        self.pid_file.write_text(f"{self.child.pid}\n", encoding="utf-8")
        self.started_once = True
        self.log(f"conductor started pid={self.child.pid} reason={reason}")
        return True

    def stop_conductor(self, reason: str) -> bool:
        pid = self.recorded_pid()
        if pid is None or not pid_alive(pid):
            self.log(f"stop skipped ({reason}): no live conductor pid")
            return True
        command = process_command(pid)
        if command is None or self.conductor_script not in command:
            self.log(
                f"stop refused ({reason}): pid={pid} command line does not "
                f"name the conductor script; pid-reuse guard held"
            )
            return False
        outcome = platform_adapter.terminate(
            pid,
            grace_seconds=float(self.config["stop_grace_seconds"]),
            verify=lambda p: self.verified_pid() == p,
            reap_children=True,
        )
        if outcome == "killed":
            self.log(f"conductor force-killed pid={pid} reason={reason}")
        elif outcome == "refused":
            self.log(
                f"stop refused ({reason}): pid={pid} identity changed "
                f"during stop; pid-reuse guard held"
            )
            return False
        else:
            self.log(f"conductor stopped pid={pid} reason={reason}")
        if self.child is not None:
            self.child.poll()
        return True

    def restart_conductor(self, reason: str) -> bool:
        self.stop_conductor(reason)
        return self.start_conductor(reason)

    # -- supervision step --------------------------------------------------
    def _restart_allowed(self, now: float) -> bool:
        window = float(self.config["restart_window_seconds"])
        while self.restart_times and now - self.restart_times[0] > window:
            self.restart_times.popleft()
        return len(self.restart_times) < int(self.config["max_restarts_per_window"])

    def _schedule_restart(self, now: float, reason: str) -> None:
        if not self._restart_allowed(now):
            if not self.cap_engaged:
                self.cap_engaged = True
                self.log(
                    f"crash-loop cap engaged ({reason}): "
                    f"{self.config['max_restarts_per_window']} restarts inside "
                    f"{self.config['restart_window_seconds']}s; waiting for "
                    "the owner to issue start-conductor or restart-conductor"
                )
            return
        backoff = self.config["restart_backoff_seconds"]
        delay = float(backoff[min(self.backoff_index, len(backoff) - 1)]) if backoff else 0.0
        self.backoff_index += 1
        self.next_restart_at = now + delay
        self.awaiting_restart = True
        self.log(f"restart scheduled in {delay}s ({reason})")

    def _consume_request(self) -> None:
        try:
            request = self.request_file.read_text(encoding="utf-8").strip()
        except OSError:
            return
        self.request_file.unlink(missing_ok=True)
        if request not in REQUESTS:
            self.log(f"unknown request refused: {request!r}")
            return
        self.log(f"request received: {request}")
        self.cap_engaged = False
        self.restart_times.clear()
        self.backoff_index = 0
        self.next_restart_at = 0.0
        self.awaiting_restart = False
        if request == "stop-conductor":
            self.desired = "stopped"
            self._save_state()
            self.stop_conductor("request")
        elif request == "start-conductor":
            self.desired = "running"
            self._save_state()
            self.start_conductor("request")
        elif request == "restart-conductor":
            self.desired = "running"
            self._save_state()
            self.restart_conductor("request")

    def step(self, now: float | None = None) -> None:
        """One supervision pass. The loop calls step on the cadence."""
        now = time.time() if now is None else now
        self._consume_request()
        if self.desired == "stopped" or self.cap_engaged:
            return
        if self.child is not None:
            self.child.poll()
        pid = self.verified_pid()
        if pid is None:
            recorded = self.recorded_pid()
            if recorded is not None and pid_alive(recorded):
                self.log(
                    f"recorded pid={recorded} alive but not the conductor; "
                    "pid-reuse guard held, starting fresh conductor"
                )
            if not self.started_once:
                self.start_conductor("conductor down")
            elif not self.awaiting_restart:
                self._schedule_restart(now, "conductor down")
            elif now >= self.next_restart_at:
                if not self._restart_allowed(now):
                    self.awaiting_restart = False
                    self._schedule_restart(now, "conductor down")
                    return
                self.restart_times.append(now)
                self.awaiting_restart = False
                self.next_restart_at = 0.0
                self.start_conductor("conductor down")
            return
        age = self.heartbeat_age(now)
        stale_after = float(self.config["heartbeat_stale_seconds"])
        if age is None or age > stale_after:
            self.log(
                f"heartbeat stale age={age} threshold={stale_after}; "
                "restarting conductor"
            )
            if now >= self.next_restart_at:
                if not self._restart_allowed(now):
                    self._schedule_restart(now, "heartbeat stale")
                    return
                self.restart_times.append(now)
                self.restart_conductor("heartbeat stale")
                backoff = self.config["restart_backoff_seconds"]
                delay = float(backoff[min(self.backoff_index, len(backoff) - 1)]) if backoff else 0.0
                self.backoff_index += 1
                self.next_restart_at = now + delay
        else:
            self.backoff_index = 0

    def run(self) -> int:
        self.log("watchdog loop started")
        if self.desired == "running" and self.verified_pid() is None:
            self.start_conductor("watchdog boot")
        interval = float(self.config["check_interval_seconds"])
        try:
            while True:
                self.step()
                time.sleep(interval)
        except KeyboardInterrupt:
            self.log("watchdog loop stopped by interrupt; conductor left running")
            return 0

    def status(self) -> dict:
        now = time.time()
        pid = self.verified_pid()
        return {
            "desired": self.desired,
            "conductor_pid": pid,
            "recorded_pid": self.recorded_pid(),
            "heartbeat_age_seconds": self.heartbeat_age(now),
            "cap_engaged": self.cap_engaged,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Watchdog for the conductor.")
    parser.add_argument(
        "command",
        choices=["run", "status", *REQUESTS],
        help="run the loop, print status, or request a conductor action",
    )
    parser.add_argument(
        "--config",
        default=str(Path(__file__).resolve().parent / "watchdog.json"),
        help="config path, default watchdog.json beside this script",
    )
    args = parser.parse_args(argv)
    try:
        platform_adapter.ensure_supported("watchdog")
    except NotImplementedError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    config = load_config(Path(args.config).expanduser())
    watchdog = Watchdog(config)
    if args.command == "run":
        return watchdog.run()
    if args.command == "status":
        print(json.dumps(watchdog.status(), indent=2))
        return 0
    watchdog.request_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = watchdog.request_file.with_suffix(".request.tmp")
    tmp.write_text(args.command + "\n", encoding="utf-8")
    tmp.replace(watchdog.request_file)
    print(f"request written: {args.command}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
