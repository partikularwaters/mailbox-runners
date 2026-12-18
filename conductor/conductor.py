#!/usr/bin/env python3
"""Conductor: registers, activates, stops, and monitors workers.

Mailbox Runners has three layers: watchdog, conductor, workers.
The watchdog checks exactly one conductor. The conductor owns the
registry of all workers as data, and workers are the fixed-verb
mailbox runners.

Watchdog contract: the watchdog starts the conductor as
``python conductor.py --heartbeat <heartbeat_file>``. The conductor
rewrites the heartbeat file on a cadence well inside the watchdog
stale threshold, and exits cleanly on SIGTERM, leaving workers
running. The next conductor re-adopts workers from the registry
after pid guard verification.

Jobs arrive in the conductor mailbox as numbered request files
naming fixed verbs: list, status, activate, stop, restart,
register, deregister. Mutating verbs carry args.confirm equal to
the verb. Unknown verbs, unknown job keys, unknown argument keys,
and malformed jobs halt the conductor and log why. Fail closed,
never improvise.

Registry entry shape:

  {"name": "example-app", "kind": "family",
   "root": "/path/to/example-app",
   "script": "/path/to/example-app/scripts/act-runner.py",
   "mailboxes": {"act": "/path/to/example-app/dev/agent-runner/act",
                 "git": "/path/to/example-app/dev/agent-runner/git",
                 "ver": "/path/to/example-app/dev/agent-runner/ver"},
   "desired": "stopped", "pid": null, "restart_times": []}

Family kind names the act-runner script and act, git, ver
mailboxes. Single kind names one worker script and one main
mailbox. Desired state persists in the registry, so a conductor
restart recovers desired-running workers.

The registry may also carry a top-level "worker_path_dirs" list:
PATH directories prepended when spawning workers. When the list
is absent, the platform adapter defaults apply. See
registry.example.json.

The conductor registers existing workers only. Building new
worker scripts from templates is future work; the register verb
validates paths before an entry lands, and the conductor never
writes worker code.

Platform differences live in platform_adapter.py beside this
script. Native Windows support does not exist yet; the conductor
refuses to start on Windows. See docs/contributing-windows.md.
"""

from __future__ import annotations

import argparse
import json
import os
import py_compile
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import platform_adapter

HERE = Path(__file__).resolve().parent
VERBS = {"list", "status", "activate", "stop", "restart", "register",
         "deregister"}
MUTATING = {"activate", "stop", "restart", "register", "deregister"}
# Strict argument keys per verb. An argument the verb does not
# declare halts the conductor instead of being partly ignored.
VERB_ARG_KEYS = {
    "list": set(),
    "status": {"worker"},
    "activate": {"worker", "confirm"},
    "stop": {"worker", "confirm"},
    "restart": {"worker", "confirm"},
    "register": {"entry", "confirm"},
    "deregister": {"worker", "confirm"},
}
ENTRY_KEYS = {"name", "kind", "root", "script", "mailboxes",
              "desired", "pid", "restart_times", "args"}
REGISTRY_KEYS = {"workers", "worker_path_dirs"}
KINDS = {"family", "single"}
NAME_OK = set("abcdefghijklmnopqrstuvwxyz0123456789-_")


class Halt(Exception):
    """Fail-closed stop: unknown verb or malformed job."""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def expand(path: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(path)))


# Workers shell out to tools. Under a login-time supervisor such
# as launchd, the watchdog, and therefore the conductor, inherits
# a minimal PATH that names neither Homebrew nor per-user tool
# bins, so workers refuse to start after a restart even though
# the same workers start fine from a terminal. The conductor
# therefore spawns every worker with an explicit PATH: configured
# tool bins first, then whatever PATH the conductor itself
# inherited, deduplicated. Other environment is preserved. The
# owner configures the tool bins as "worker_path_dirs" in the
# registry; the platform adapter supplies documented defaults.

def worker_env(entry: dict, primary: Path,
               path_dirs=None) -> dict:
    env = dict(os.environ)
    if path_dirs is None:
        path_dirs = platform_adapter.default_worker_path_dirs()
    dirs = [str(expand(d)) for d in path_dirs]
    dirs += [d for d in env.get("PATH", "").split(os.pathsep) if d]
    seen = set()
    unique = []
    for d in dirs:
        if d not in seen:
            seen.add(d)
            unique.append(d)
    env["PATH"] = os.pathsep.join(unique)
    env["CONDUCTOR_WORKER_NAME"] = entry["name"]
    env["CONDUCTOR_WORKER_MAILBOX"] = str(primary)
    return env


def process_command(pid: int) -> str:
    return platform_adapter.process_command(pid) or ""


def pid_alive(pid) -> bool:
    return platform_adapter.pid_alive(pid, reap_children=True)


def pid_matches(pid, script: Path) -> bool:
    """Pid-reuse guard: live command line must name the script."""
    if not pid_alive(pid):
        return False
    command = process_command(pid)
    return str(script) in command or script.name in command


class Conductor:
    def __init__(self, registry_path: Path, mailbox: Path,
                 log_path: Path, heartbeat_path: Path | None = None,
                 heartbeat_seconds: float = 5.0,
                 monitor_seconds: float = 2.0,
                 start_timeout: float = 10.0,
                 stop_grace: float = 10.0,
                 backoff=(2.0, 5.0, 15.0, 30.0, 60.0),
                 max_restarts: int = 5,
                 restart_window: float = 600.0,
                 python_executable: str | None = None):
        self.registry_path = registry_path
        self.mailbox = mailbox
        self.jobs_dir = mailbox / "jobs"
        self.log_path = log_path
        self.heartbeat_path = heartbeat_path
        self.heartbeat_seconds = heartbeat_seconds
        self.monitor_seconds = monitor_seconds
        self.start_timeout = start_timeout
        self.stop_grace = stop_grace
        self.backoff = list(backoff)
        self.max_restarts = max_restarts
        self.restart_window = restart_window
        self.python = python_executable or sys.executable
        self.stopping = False
        self.registry = self._load_registry()
        self.worker_path_dirs = self.registry.get("worker_path_dirs")

    # ----- registry data -----

    def _load_registry(self) -> dict:
        if self.registry_path.exists():
            data = json.loads(self.registry_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(
                    data.get("workers"), list):
                raise Halt("registry malformed: workers list missing")
            unknown = set(data) - REGISTRY_KEYS
            if unknown:
                raise Halt(f"registry malformed: unknown keys "
                           f"{sorted(unknown)}")
            path_dirs = data.get("worker_path_dirs")
            if path_dirs is not None and (
                    not isinstance(path_dirs, list)
                    or not all(isinstance(d, str) and d
                               for d in path_dirs)):
                raise Halt("registry malformed: worker_path_dirs "
                           "must be a list of non-empty strings")
            for entry in data["workers"]:
                self._validate_entry(entry)
            return data
        return {"workers": []}

    def _save_registry(self) -> None:
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.registry_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.registry, indent=2) + "\n",
                       encoding="utf-8")
        tmp.replace(self.registry_path)

    def _validate_entry(self, entry) -> dict:
        if not isinstance(entry, dict):
            raise Halt("registry entry malformed: not an object")
        unknown = set(entry) - ENTRY_KEYS
        if unknown:
            raise Halt(f"registry entry malformed: unknown keys "
                       f"{sorted(unknown)}")
        name = entry.get("name")
        if (not isinstance(name, str) or not name
                or any(c not in NAME_OK for c in name)):
            raise Halt(f"registry entry malformed: bad name {name!r}")
        if entry.get("kind") not in KINDS:
            raise Halt(f"{name}: kind must be family or single")
        for field in ("root", "script"):
            if not isinstance(entry.get(field), str) or not entry[field]:
                raise Halt(f"{name}: {field} path missing")
        mailboxes = entry.get("mailboxes")
        if not isinstance(mailboxes, dict) or not mailboxes:
            raise Halt(f"{name}: mailboxes missing")
        required = {"act", "git", "ver"} if entry["kind"] == "family" \
            else {"main"}
        if set(mailboxes) != required:
            raise Halt(f"{name}: mailboxes must be {sorted(required)}")
        for key, value in mailboxes.items():
            if not isinstance(value, str) or not value:
                raise Halt(f"{name}: mailbox {key} path missing")
        if entry.get("desired", "stopped") not in ("running", "stopped"):
            raise Halt(f"{name}: desired must be running or stopped")
        args = entry.get("args", [])
        if not isinstance(args, list) or not all(
                isinstance(a, str) for a in args):
            raise Halt(f"{name}: args must be a list of strings")
        entry.setdefault("desired", "stopped")
        entry.setdefault("pid", None)
        entry.setdefault("restart_times", [])
        entry.setdefault("args", [])
        return entry

    def _entry(self, name: str) -> dict:
        for entry in self.registry["workers"]:
            if entry["name"] == name:
                return entry
        raise Halt(f"unknown worker {name!r}")

    def log(self, line: str) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(f"{now_iso()} {line}\n")

    # ----- worker state -----

    def _primary_mailbox(self, entry: dict) -> Path:
        key = "act" if entry["kind"] == "family" else "main"
        return expand(entry["mailboxes"][key])

    def _read_status(self, entry: dict) -> dict | None:
        path = self._primary_mailbox(entry) / "status.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def worker_state(self, entry: dict) -> dict:
        script = expand(entry["script"])
        pid = entry.get("pid")
        status = self._read_status(entry)
        alive = pid_matches(pid, script)
        return {
            "name": entry["name"],
            "kind": entry["kind"],
            "desired": entry["desired"],
            "pid": pid if alive else None,
            "alive": alive,
            "status": status,
        }

    # ----- lifecycle -----

    def activate(self, entry: dict, reason: str = "job") -> dict:
        script = expand(entry["script"])
        root = expand(entry["root"])
        if pid_matches(entry.get("pid"), script):
            entry["desired"] = "running"
            self._save_registry()
            self.log(f"activate {entry['name']} ({reason}): already running")
            return self.worker_state(entry)
        if not script.is_file():
            raise Halt(f"{entry['name']}: script missing {script}")
        try:
            py_compile.compile(str(script), doraise=True)
        except py_compile.PyCompileError as exc:
            raise Halt(f"{entry['name']}: script does not compile: {exc}")
        for mailbox in entry["mailboxes"].values():
            box = expand(mailbox)
            box.mkdir(parents=True, exist_ok=True)
            stop = box / "STOP"
            if stop.exists():
                stop.unlink()
        primary = self._primary_mailbox(entry)
        spawn_log = primary / "conductor-spawn.log"
        env = worker_env(entry, primary, self.worker_path_dirs)
        with spawn_log.open("ab") as handle:
            proc = platform_adapter.spawn_detached(
                [self.python, str(script), *entry.get("args", [])],
                cwd=str(root), stdout=handle, stderr=handle, env=env)
        entry["pid"] = proc.pid
        entry["desired"] = "running"
        self._save_registry()
        self.log(f"activate {entry['name']} ({reason}): pid {proc.pid}")
        deadline = time.time() + self.start_timeout
        while time.time() < deadline:
            status = self._read_status(entry)
            if (status and status.get("pid") == proc.pid
                    and status.get("state") in ("idle", "running")):
                return self.worker_state(entry)
            if not pid_alive(proc.pid):
                break
            time.sleep(0.05)
        raise Halt(
            f"{entry['name']}: started pid {proc.pid} but status.json "
            f"did not confirm idle or running within "
            f"{self.start_timeout}s")

    def stop(self, entry: dict, reason: str = "job") -> dict:
        script = expand(entry["script"])
        pid = entry.get("pid")
        entry["desired"] = "stopped"
        self._save_registry()
        for mailbox in entry["mailboxes"].values():
            box = expand(mailbox)
            box.mkdir(parents=True, exist_ok=True)
            (box / "STOP").write_text(now_iso() + "\n", encoding="utf-8")
        self.log(f"stop {entry['name']} ({reason}): STOP written")
        if not pid_alive(pid):
            entry["pid"] = None
            self._save_registry()
            return self.worker_state(entry)
        deadline = time.time() + self.stop_grace
        while time.time() < deadline and pid_alive(pid):
            time.sleep(0.05)
        if pid_alive(pid):
            outcome = platform_adapter.terminate(
                pid, grace_seconds=self.stop_grace,
                kill_grace_seconds=self.stop_grace,
                verify=lambda p: pid_matches(p, script),
                reap_children=True)
            if outcome == "refused":
                raise Halt(
                    f"{entry['name']}: pid {pid} command line does not "
                    f"name {script.name}; refusing to signal a stranger")
            self.log(f"stop {entry['name']}: {outcome} pid {pid}")
        entry["pid"] = None
        self._save_registry()
        return self.worker_state(entry)

    def restart(self, entry: dict, reason: str = "job") -> dict:
        self.stop(entry, reason)
        return self.activate(entry, reason)

    # ----- monitor -----

    def monitor_step(self) -> list[str]:
        actions = []
        now = time.time()
        for entry in self.registry["workers"]:
            if entry["desired"] != "running":
                continue
            script = expand(entry["script"])
            if pid_matches(entry.get("pid"), script):
                continue
            times = [t for t in entry.get("restart_times", [])
                     if now - t < self.restart_window]
            entry["restart_times"] = times
            if len(times) >= self.max_restarts:
                self.log(f"monitor {entry['name']}: crash cap engaged, "
                         f"{len(times)} restarts in window; waiting")
                actions.append(f"{entry['name']}: cap")
                continue
            if times:
                wait = self.backoff[min(len(times) - 1,
                                        len(self.backoff) - 1)]
                if now - times[-1] < wait:
                    actions.append(f"{entry['name']}: backoff")
                    continue
            entry["restart_times"].append(now)
            self._save_registry()
            self.log(f"monitor {entry['name']}: dead, restarting")
            try:
                self.activate(entry, reason="monitor")
                actions.append(f"{entry['name']}: restarted")
            except Halt as exc:
                self.log(f"monitor {entry['name']}: restart failed: {exc}")
                actions.append(f"{entry['name']}: restart-failed")
        return actions

    def recover(self) -> list[str]:
        actions = []
        for entry in self.registry["workers"]:
            if entry["desired"] != "running":
                continue
            script = expand(entry["script"])
            if pid_matches(entry.get("pid"), script):
                self.log(f"recover {entry['name']}: re-adopted "
                         f"pid {entry['pid']}")
                actions.append(f"{entry['name']}: adopted")
            else:
                self.log(f"recover {entry['name']}: desired running, "
                         f"activating")
                try:
                    self.activate(entry, reason="recover")
                    actions.append(f"{entry['name']}: activated")
                except Halt as exc:
                    self.log(f"recover {entry['name']}: failed: {exc}")
                    actions.append(f"{entry['name']}: failed")
        return actions

    # ----- jobs -----

    def handle_job(self, job) -> dict:
        if not isinstance(job, dict):
            raise Halt("job malformed: not an object")
        unknown = set(job) - {"verb", "args"}
        if unknown:
            raise Halt(f"job malformed: unknown keys {sorted(unknown)}")
        verb = job.get("verb")
        args = job.get("args", {})
        if verb not in VERBS:
            raise Halt(f"unknown verb {verb!r}")
        if not isinstance(args, dict):
            raise Halt(f"{verb}: args must be an object")
        unknown_args = set(args) - VERB_ARG_KEYS[verb]
        if unknown_args:
            raise Halt(f"{verb}: unknown args {sorted(unknown_args)}")
        if verb in MUTATING and args.get("confirm") != verb:
            raise Halt(f"{verb}: args.confirm must equal {verb!r}")
        self.log(f"job {verb} {json.dumps(args, sort_keys=True)}")
        if verb == "list":
            return {"workers": [self.worker_state(e)
                                for e in self.registry["workers"]]}
        if verb == "register":
            entry = self._validate_entry(args.get("entry"))
            if any(e["name"] == entry["name"]
                   for e in self.registry["workers"]):
                raise Halt(f"register: {entry['name']} already registered")
            if not expand(entry["root"]).is_dir():
                raise Halt(f"register: root missing {entry['root']}")
            if not expand(entry["script"]).is_file():
                raise Halt(f"register: script missing {entry['script']}")
            self.registry["workers"].append(entry)
            self._save_registry()
            self.log(f"register {entry['name']}: {entry['kind']}")
            return {"registered": entry["name"]}
        name = args.get("worker")
        if not isinstance(name, str) or not name:
            raise Halt(f"{verb}: args.worker required")
        entry = self._entry(name)
        if verb == "deregister":
            # Removal is for stale entries only: a worker that is
            # desired running or still alive must be stopped first,
            # in its own job, so deregister never orphans a process.
            if entry["desired"] != "stopped":
                raise Halt(f"deregister: {name} desired is "
                           f"{entry['desired']}; stop it first")
            if pid_alive(entry.get("pid")):
                raise Halt(f"deregister: {name} pid {entry.get('pid')} "
                           f"still alive; stop it first")
            self.registry["workers"] = [
                e for e in self.registry["workers"]
                if e["name"] != name]
            self._save_registry()
            self.log(f"deregister {name}: removed")
            return {"deregistered": name}
        if verb == "status":
            return self.worker_state(entry)
        if verb == "activate":
            return self.activate(entry)
        if verb == "stop":
            return self.stop(entry)
        return self.restart(entry)

    # ----- loop -----

    def _write_status(self, state: str, detail: str = "") -> None:
        self.mailbox.mkdir(parents=True, exist_ok=True)
        (self.mailbox / "status.json").write_text(json.dumps({
            "runner": "conductor", "state": state,
            "current_job": None, "updated_at": now_iso(),
            "pid": os.getpid(), "detail": detail,
        }, indent=2) + "\n", encoding="utf-8")

    def _audit(self, line: str) -> None:
        self.mailbox.mkdir(parents=True, exist_ok=True)
        with (self.mailbox / "audit.log").open("a", encoding="utf-8") as fh:
            fh.write(f"{now_iso()} {line}\n")

    def _heartbeat_loop(self) -> None:
        while not self.stopping:
            if self.heartbeat_path is not None:
                self.heartbeat_path.parent.mkdir(parents=True,
                                                 exist_ok=True)
                self.heartbeat_path.write_text(json.dumps({
                    "pid": os.getpid(), "time": time.time(),
                }) + "\n", encoding="utf-8")
            time.sleep(self.heartbeat_seconds)

    def run(self) -> int:
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._write_status("idle")
        self.log(f"conductor start pid {os.getpid()}")
        self._audit("start")
        thread = threading.Thread(target=self._heartbeat_loop,
                                  daemon=True)
        thread.start()
        self.recover()
        seen: set[str] = set()
        for path in self.jobs_dir.glob("*.result.json"):
            seen.add(path.name.replace(".result.json", ""))
        last_monitor = 0.0
        try:
            while not self.stopping:
                if (self.mailbox / "STOP").exists():
                    self.log("STOP file; exiting, workers left running")
                    self._write_status("stopped", "STOP file")
                    return 0
                for path in sorted(self.jobs_dir.glob("*.request.json")):
                    job_id = path.name.replace(".request.json", "")
                    if job_id in seen:
                        continue
                    seen.add(job_id)
                    try:
                        job = json.loads(path.read_text(encoding="utf-8"))
                        result = self.handle_job(job)
                        payload = {"ok": True, "result": result}
                        self._audit(f"{job_id} {job.get('verb')} ok")
                    except Halt as exc:
                        payload = {"ok": False, "halt": str(exc)}
                        (self.jobs_dir / f"{job_id}.result.json").write_text(
                            json.dumps(payload, indent=2) + "\n",
                            encoding="utf-8")
                        self._audit(f"{job_id} HALT {exc}")
                        self.log(f"HALT {exc}")
                        self._write_status("halted", str(exc))
                        return 1
                    except json.JSONDecodeError as exc:
                        payload = {"ok": False,
                                   "halt": f"job malformed JSON: {exc}"}
                        (self.jobs_dir / f"{job_id}.result.json").write_text(
                            json.dumps(payload, indent=2) + "\n",
                            encoding="utf-8")
                        self._audit(f"{job_id} HALT malformed JSON")
                        self._write_status("halted", "malformed job JSON")
                        return 1
                    (self.jobs_dir / f"{job_id}.result.json").write_text(
                        json.dumps(payload, indent=2) + "\n",
                        encoding="utf-8")
                    self._write_status("idle")
                if time.time() - last_monitor >= self.monitor_seconds:
                    self.monitor_step()
                    last_monitor = time.time()
                time.sleep(0.1)
        finally:
            self.stopping = True
        self._write_status("stopped", "SIGTERM")
        self.log("conductor exit on SIGTERM; workers left running")
        return 0


def main() -> int:
    try:
        platform_adapter.ensure_supported("conductor")
    except NotImplementedError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    parser = argparse.ArgumentParser(description="Mailbox Runners conductor")
    parser.add_argument("--heartbeat", required=True,
                        help="heartbeat file the watchdog checks")
    parser.add_argument("--registry", default=str(HERE / "registry.json"))
    parser.add_argument("--mailbox", default=str(HERE / "mailbox"))
    parser.add_argument("--log", default=str(HERE / "conductor.log"))
    args = parser.parse_args()
    conductor = Conductor(
        registry_path=expand(args.registry),
        mailbox=expand(args.mailbox),
        log_path=expand(args.log),
        heartbeat_path=expand(args.heartbeat))

    def on_term(signum, frame):
        conductor.stopping = True

    platform_adapter.install_stop_handlers(on_term)
    return conductor.run()


if __name__ == "__main__":
    sys.exit(main())
