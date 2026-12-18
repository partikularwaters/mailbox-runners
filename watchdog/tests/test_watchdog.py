"""Watchdog proof tests.

Scenarios proved: watchdog starts the conductor stub, a fresh
heartbeat keeps the watchdog quiet, killing the stub triggers a
restart after backoff, a stale heartbeat triggers a restart, the
crash-loop cap engages, stop leaves the stub down, and the
pid-reuse guard refuses a wrong process.

"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

WATCHDOG_DIR = Path(__file__).resolve().parent.parent
STUB = Path(__file__).resolve().parent / "fixtures" / "conductor_stub.py"
sys.path.insert(0, str(WATCHDOG_DIR))

import watchdog as watchdog_module  # noqa: E402


def wait_until(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


class WatchdogProof(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.config = {
            "conductor_script": str(STUB),
            "conductor_args": [],
            "python_executable": sys.executable,
            "heartbeat_file": str(root / "heartbeat.json"),
            "pid_file": str(root / "conductor.pid"),
            "log_file": str(root / "watchdog.log"),
            "check_interval_seconds": 0.1,
            "heartbeat_stale_seconds": 1.0,
            "restart_backoff_seconds": [0.2, 0.2, 0.2],
            "max_restarts_per_window": 3,
            "restart_window_seconds": 60.0,
            "stop_grace_seconds": 2.0,
        }
        self.watchdog = watchdog_module.Watchdog(self.config)

    def tearDown(self):
        self.watchdog.stop_conductor("test teardown")
        if self.watchdog.child is not None:
            try:
                self.watchdog.child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.watchdog.child.kill()
        self.tmp.cleanup()

    def drive(self, seconds=1.0):
        deadline = time.time() + seconds
        while time.time() < deadline:
            self.watchdog.step()
            time.sleep(0.05)

    def test_starts_stub_and_fresh_heartbeat_stays_quiet(self):
        self.watchdog.step()
        pid = self.watchdog.verified_pid()
        self.assertIsNotNone(pid)
        self.assertTrue(wait_until(
            lambda: Path(self.config["heartbeat_file"]).exists()))
        self.drive(0.6)
        self.assertEqual(self.watchdog.verified_pid(), pid)
        self.assertEqual(len(self.watchdog.restart_times), 0)

    def test_killed_stub_restarts_after_backoff(self):
        self.watchdog.step()
        first_pid = self.watchdog.verified_pid()
        self.assertIsNotNone(first_pid)
        os.kill(first_pid, signal.SIGKILL)
        self.drive(1.5)
        second_pid = self.watchdog.verified_pid()
        self.assertIsNotNone(second_pid)
        self.assertNotEqual(second_pid, first_pid)

    def test_stale_heartbeat_restarts_conductor(self):
        self.config["conductor_args"] = ["--freeze"]
        self.watchdog = watchdog_module.Watchdog(self.config)
        self.watchdog.step()
        first_pid = self.watchdog.verified_pid()
        self.assertIsNotNone(first_pid)
        self.assertTrue(wait_until(
            lambda: Path(self.config["heartbeat_file"]).exists()))
        # Age the heartbeat past the stale threshold.
        old = time.time() - 10
        os.utime(self.config["heartbeat_file"], (old, old))
        self.watchdog.step()
        second_pid = self.watchdog.verified_pid()
        self.assertIsNotNone(second_pid)
        self.assertNotEqual(second_pid, first_pid)

    def test_crash_loop_cap_engages(self):
        self.config["conductor_args"] = ["--crash"]
        self.config["max_restarts_per_window"] = 2
        self.watchdog = watchdog_module.Watchdog(self.config)
        self.drive(3.0)
        self.assertTrue(self.watchdog.cap_engaged)
        log = Path(self.config["log_file"]).read_text(encoding="utf-8")
        self.assertIn("crash-loop cap engaged", log)

    def test_stop_leaves_stub_down(self):
        self.watchdog.step()
        pid = self.watchdog.verified_pid()
        self.assertIsNotNone(pid)
        self.watchdog.request_file.write_text("stop-conductor\n", encoding="utf-8")
        self.watchdog.step()
        self.assertTrue(wait_until(lambda: not watchdog_module.pid_alive(pid)))
        self.drive(0.6)
        self.assertIsNone(self.watchdog.verified_pid())
        self.assertEqual(self.watchdog.desired, "stopped")

    def test_pid_reuse_guard_refuses_wrong_process(self):
        sleeper = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            Path(self.config["pid_file"]).write_text(
                f"{sleeper.pid}\n", encoding="utf-8")
            self.assertIsNone(self.watchdog.verified_pid())
            refused = self.watchdog.stop_conductor("test")
            self.assertFalse(refused)
            self.assertTrue(watchdog_module.pid_alive(sleeper.pid))
        finally:
            sleeper.kill()
            sleeper.wait(timeout=3)

    def test_config_rejects_unknown_fields(self):
        bad = Path(self.tmp.name) / "bad.json"
        bad.write_text(
            '{"conductor_script": "x", "heartbeat_file": "h",'
            ' "pid_file": "p", "log_file": "l", "registry": {}}',
            encoding="utf-8")
        with self.assertRaises(ValueError):
            watchdog_module.load_config(bad)


if __name__ == "__main__":
    unittest.main()
