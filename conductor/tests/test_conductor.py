#!/usr/bin/env python3
"""Conductor proof tests with stub workers.

"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONDUCTOR_DIR = HERE.parent
STUB = HERE / "fixtures" / "worker_stub.py"
sys.path.insert(0, str(CONDUCTOR_DIR))

import conductor as conductor_mod  # noqa: E402


class ConductorProof(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.root = root
        self.worker_root = root / "worker"
        self.mailbox = self.worker_root / "dev" / "agent-runner"
        self.mailbox.mkdir(parents=True)
        self.registry_path = root / "registry.json"
        self.heartbeat = root / "heartbeat.json"
        self.conductor = self.make_conductor()
        self.conductor.handle_job({
            "verb": "register",
            "args": {"confirm": "register", "entry": {
                "name": "stub", "kind": "single",
                "root": str(self.worker_root),
                "script": str(STUB),
                "mailboxes": {"main": str(self.mailbox)},
            }},
        })

    def make_conductor(self, **overrides):
        params = dict(
            registry_path=self.registry_path,
            mailbox=self.root / "conductor-mailbox",
            log_path=self.root / "conductor.log",
            heartbeat_path=self.heartbeat,
            heartbeat_seconds=0.05,
            monitor_seconds=0.1,
            start_timeout=5.0,
            stop_grace=0.5,
            backoff=(0.05, 0.05, 0.05),
            max_restarts=2,
            restart_window=60.0,
        )
        params.update(overrides)
        return conductor_mod.Conductor(**params)

    def tearDown(self):
        try:
            entry = self.conductor._entry("stub")
            if entry.get("pid"):
                self.conductor.stop(entry)
        except Exception:
            pass
        self.tmp.cleanup()

    def job(self, verb, **args):
        if verb in conductor_mod.MUTATING:
            args.setdefault("confirm", verb)
        return self.conductor.handle_job({"verb": verb, "args": args})

    def test_activate_stop_restart(self):
        state = self.job("activate", worker="stub")
        self.assertTrue(state["alive"])
        pid = state["pid"]
        state = self.job("restart", worker="stub")
        self.assertTrue(state["alive"])
        self.assertNotEqual(state["pid"], pid)
        state = self.job("stop", worker="stub")
        self.assertFalse(state["alive"])
        self.assertEqual(state["desired"], "stopped")

    def test_list_and_status(self):
        listing = self.job("list")
        self.assertEqual([w["name"] for w in listing["workers"]], ["stub"])
        state = self.job("status", worker="stub")
        self.assertFalse(state["alive"])

    def test_monitor_restarts_killed_worker(self):
        state = self.job("activate", worker="stub")
        os.kill(state["pid"], signal.SIGKILL)
        deadline = time.time() + 5
        actions = []
        while time.time() < deadline:
            actions = self.conductor.monitor_step()
            if any("restarted" in a for a in actions):
                break
            time.sleep(0.05)
        self.assertTrue(any("restarted" in a for a in actions), actions)
        self.assertTrue(self.job("status", worker="stub")["alive"])

    def test_crash_cap_engages(self):
        entry = self.conductor._entry("stub")
        entry["desired"] = "running"
        entry["pid"] = None
        entry["restart_times"] = [time.time(), time.time()]
        actions = self.conductor.monitor_step()
        self.assertEqual(actions, ["stub: cap"])
        self.assertFalse(self.job("status", worker="stub")["alive"])

    def test_registry_persistence_recovery_adopts(self):
        state = self.job("activate", worker="stub")
        pid = state["pid"]
        fresh = self.make_conductor()
        actions = fresh.recover()
        self.assertEqual(actions, ["stub: adopted"])
        self.assertEqual(fresh._entry("stub")["pid"], pid)
        self.conductor = fresh

    def test_registry_persistence_recovery_activates_dead(self):
        state = self.job("activate", worker="stub")
        os.kill(state["pid"], signal.SIGKILL)
        time.sleep(0.2)
        fresh = self.make_conductor()
        actions = fresh.recover()
        self.assertEqual(actions, ["stub: activated"])
        self.assertTrue(fresh.worker_state(fresh._entry("stub"))["alive"])
        self.conductor = fresh

    def test_pid_reuse_guard_refuses_stranger(self):
        sleeper = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            entry = self.conductor._entry("stub")
            entry["pid"] = sleeper.pid
            entry["desired"] = "running"
            with self.assertRaises(conductor_mod.Halt):
                self.conductor.stop(entry)
            self.assertIsNone(sleeper.poll(), "stranger must stay alive")
        finally:
            sleeper.kill()
            sleeper.wait()

    def test_worker_env_explicit_path(self):
        # Under a login-time supervisor the conductor inherits a
        # minimal PATH with neither Homebrew nor per-user tool
        # bins; workers that shell out to tools then refuse to
        # start. Spawn env must carry the default tool bins plus
        # system dirs, keep inherited entries, and preserve other
        # environment.
        entry = {"name": "stub"}
        with unittest.mock.patch.dict(
                os.environ, {"PATH": "/minimal:/usr/bin",
                             "KEEP_ME": "yes"}):
            env = conductor_mod.worker_env(entry, self.mailbox)
        dirs = env["PATH"].split(os.pathsep)
        self.assertIn(str(Path.home() / ".local" / "bin"), dirs)
        self.assertIn("/opt/homebrew/bin", dirs)
        self.assertIn("/usr/local/bin", dirs)
        self.assertIn("/usr/bin", dirs)
        self.assertIn("/bin", dirs)
        self.assertIn("/minimal", dirs)
        self.assertEqual(len(dirs), len(set(dirs)), "PATH deduplicated")
        self.assertEqual(env["KEEP_ME"], "yes")
        self.assertEqual(env["CONDUCTOR_WORKER_NAME"], "stub")
        self.assertEqual(env["CONDUCTOR_WORKER_MAILBOX"],
                         str(self.mailbox))

    def test_worker_path_dirs_from_registry_config(self):
        entry = {"name": "stub"}
        env = conductor_mod.worker_env(
            entry, self.mailbox, ["/opt/example-tools/bin", "~/tools"])
        dirs = env["PATH"].split(os.pathsep)
        self.assertEqual(dirs[0], "/opt/example-tools/bin")
        self.assertEqual(dirs[1], str(Path.home() / "tools"))

    def test_unknown_job_keys_halt(self):
        with self.assertRaises(conductor_mod.Halt):
            self.conductor.handle_job(
                {"verb": "list", "args": {}, "shell": "ls"})

    def test_unknown_arg_keys_halt(self):
        with self.assertRaises(conductor_mod.Halt):
            self.conductor.handle_job(
                {"verb": "status",
                 "args": {"worker": "stub", "force": True}})

    def test_unknown_verb_halts(self):
        with self.assertRaises(conductor_mod.Halt):
            self.conductor.handle_job({"verb": "shell", "args": {}})

    def test_mutating_verb_needs_confirm(self):
        with self.assertRaises(conductor_mod.Halt):
            self.conductor.handle_job(
                {"verb": "activate", "args": {"worker": "stub"}})

    def test_register_validates_paths(self):
        with self.assertRaises(conductor_mod.Halt):
            self.conductor.handle_job({
                "verb": "register",
                "args": {"confirm": "register", "entry": {
                    "name": "ghost", "kind": "single",
                    "root": str(self.root / "missing"),
                    "script": str(STUB),
                    "mailboxes": {"main": str(self.mailbox)},
                }},
            })

    def test_deregister_stopped_worker(self):
        result = self.job("deregister", worker="stub")
        self.assertEqual(result, {"deregistered": "stub"})
        names = [w["name"] for w in self.job("list")["workers"]]
        self.assertNotIn("stub", names)
        saved = json.loads(self.registry_path.read_text())
        self.assertEqual(saved["workers"], [])

    def test_deregister_refuses_running_desired(self):
        entry = self.conductor._entry("stub")
        entry["desired"] = "running"
        with self.assertRaises(conductor_mod.Halt):
            self.job("deregister", worker="stub")
        self.assertEqual(
            [w["name"] for w in self.job("list")["workers"]], ["stub"])

    def test_deregister_refuses_live_pid(self):
        entry = self.conductor._entry("stub")
        entry["pid"] = os.getpid()
        with self.assertRaises(conductor_mod.Halt):
            self.job("deregister", worker="stub")

    def test_heartbeat_freshness_and_clean_exit(self):
        proc = subprocess.Popen(
            [sys.executable, str(CONDUCTOR_DIR / "conductor.py"),
             "--heartbeat", str(self.heartbeat),
             "--registry", str(self.registry_path),
             "--mailbox", str(self.root / "live-mailbox"),
             "--log", str(self.root / "live.log")],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            deadline = time.time() + 5
            while time.time() < deadline and not self.heartbeat.exists():
                time.sleep(0.05)
            self.assertTrue(self.heartbeat.exists())
            first = json.loads(self.heartbeat.read_text())["time"]
            time.sleep(0.3)
            # Heartbeat cadence is 5s by default; freshness means the
            # file exists, names the conductor pid, and is young.
            data = json.loads(self.heartbeat.read_text())
            self.assertEqual(data["pid"], proc.pid)
            self.assertLess(time.time() - data["time"], 30)
            self.assertGreaterEqual(data["time"], first)
        finally:
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=5)
        self.assertEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
