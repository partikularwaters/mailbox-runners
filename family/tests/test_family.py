"""Runner family protocol tests.

The refusals are the product: unknown verbs, malformed jobs,
unknown keys, path traversal, missing confirms, and write verbs
disabled by default must all halt or refuse. A read-only job in
a real temporary git repository must succeed with evidence.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

FAMILY_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(FAMILY_DIR))

import platform_adapter  # noqa: E402
import runner_core  # noqa: E402


def load_module(name, filename):
    spec = importlib.util.spec_from_file_location(
        name, FAMILY_DIR / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


git_runner = load_module("git_runner", "git-runner.py")
ver_runner = load_module("ver_runner", "ver-runner.py")
act_runner = load_module("act_runner", "act-runner.py")


class FamilyProtocol(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.mailbox = self.root / "mailbox"
        self.jobs = self.mailbox / "jobs"
        self.jobs.mkdir(parents=True)
        runner_core.LABEL = "test-runner"
        runner_core.MAILBOX = self.mailbox
        runner_core.JOBS_DIR = self.jobs
        runner_core.STATUS_FILE = self.mailbox / "status.json"
        runner_core.STOP_FILE = self.mailbox / "STOP"
        runner_core.AUDIT_FILE = self.mailbox / "audit.log"
        self._old_repo_root = runner_core.REPO_ROOT
        runner_core.REPO_ROOT = self.repo
        self.counter = 0

    def tearDown(self):
        runner_core.REPO_ROOT = self._old_repo_root
        git_runner.ENABLE_WRITE_VERBS = False
        self.tmp.cleanup()

    def run_job(self, payload, *, verbs=None, handlers=None,
                functions=None, arg_keys=None):
        self.counter += 1
        job_id = f"{self.counter:03d}"
        request = self.jobs / f"{job_id}.request.json"
        if isinstance(payload, str):
            request.write_text(payload, encoding="utf-8")
        else:
            request.write_text(json.dumps(payload), encoding="utf-8")
        outcome = runner_core.run_job(
            job_id, request, verbs or {}, handlers or {},
            functions or {}, arg_keys=arg_keys)
        result_path = self.jobs / f"{job_id}.result.json"
        result = (json.loads(result_path.read_text(encoding="utf-8"))
                  if result_path.exists() else None)
        return outcome, result, job_id

    def git_job(self, payload):
        return self.run_job(payload, handlers=git_runner.HANDLERS,
                            arg_keys=git_runner.ARG_KEYS)

    # -- refusals ---------------------------------------------------

    def test_unknown_verb_halts(self):
        outcome, result, _ = self.git_job(
            {"verb": "shell", "args": {"command": "ls"}})
        self.assertEqual(outcome, 2)
        self.assertFalse(result["ok"])
        self.assertIn("unknown verb", result["error"])

    def test_malformed_job_halts(self):
        outcome, result, _ = self.git_job("{not json")
        self.assertEqual(outcome, 2)
        self.assertIn("malformed", result["error"])

    def test_unknown_top_level_key_halts(self):
        outcome, result, _ = self.git_job(
            {"verb": "git-status", "args": {}, "shell": "ls"})
        self.assertEqual(outcome, 2)
        self.assertIn("unknown job keys", result["error"])

    def test_unknown_arg_key_halts(self):
        outcome, result, _ = self.git_job(
            {"verb": "git-status", "args": {"force": True}})
        self.assertEqual(outcome, 2)
        self.assertIn("unknown args", result["error"])

    def test_path_traversal_halts(self):
        outcome, result, _ = self.git_job(
            {"verb": "git-diff",
             "args": {"files": ["../outside.txt"]}})
        self.assertEqual(outcome, 2)
        self.assertIn("inside the repo", result["error"])

    def test_write_verbs_disabled_by_default(self):
        self.assertFalse(git_runner.ENABLE_WRITE_VERBS)
        outcome, result, _ = self.git_job({
            "verb": "commit",
            "args": {"files": ["a.txt"], "subject": "x",
                     "confirm": "commit"}})
        self.assertEqual(outcome, 2)
        self.assertIn("write verbs are disabled", result["error"])

    def test_write_verb_missing_confirm_halts(self):
        git_runner.ENABLE_WRITE_VERBS = True
        (self.repo / "a.txt").write_text("hi\n", encoding="utf-8")
        outcome, result, _ = self.git_job({
            "verb": "commit",
            "args": {"files": ["a.txt"], "subject": "x"}})
        self.assertEqual(outcome, 2)
        self.assertIn("confirm", result["error"])

    def test_write_verb_wrong_confirm_halts(self):
        git_runner.ENABLE_WRITE_VERBS = True
        (self.repo / "a.txt").write_text("hi\n", encoding="utf-8")
        outcome, result, _ = self.git_job({
            "verb": "push",
            "args": {"branch": "main", "confirm": "commit"}})
        self.assertEqual(outcome, 2)
        self.assertIn("confirm", result["error"])

    def test_act_missing_confirm_halts(self):
        outcome, result, _ = self.run_job(
            {"verb": "activate", "args": {"target": "all"}},
            functions=act_runner.FUNCTIONS,
            arg_keys=act_runner.ARG_KEYS)
        self.assertEqual(outcome, 2)
        self.assertIn("confirm", result["error"])

    def test_ver_test_file_traversal_halts(self):
        outcome, result, _ = self.run_job(
            {"verb": "test-file",
             "args": {"file": "../outside.test.ts"}},
            verbs=ver_runner.VERBS, arg_keys=ver_runner.ARG_KEYS)
        self.assertEqual(outcome, 2)
        self.assertIn("inside the repo", result["error"])

    # -- success and bounds ------------------------------------------

    def make_git_repo(self):
        env = {**os.environ,
               "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "Test",
               "GIT_COMMITTER_EMAIL": "t@t"}
        subprocess.run(["git", "init", "-q"], cwd=self.repo,
                       check=True, env=env)
        (self.repo / "README.md").write_text("sample\n",
                                             encoding="utf-8")
        subprocess.run(["git", "add", "README.md"], cwd=self.repo,
                       check=True, env=env)
        subprocess.run(["git", "commit", "-q", "-m", "initial"],
                       cwd=self.repo, check=True, env=env)

    def test_read_only_git_status_succeeds(self):
        self.make_git_repo()
        outcome, result, job_id = self.git_job(
            {"verb": "git-status", "args": {}})
        self.assertIsNone(outcome)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["exit_code"], 0)
        log = (self.jobs / f"{job_id}.log").read_text(
            encoding="utf-8")
        self.assertIn("initial", log)

    def test_failed_command_is_information_not_halt(self):
        def fail(args):
            return [sys.executable, "-c", "raise SystemExit(3)"], 30
        outcome, result, _ = self.run_job(
            {"verb": "check", "args": {}},
            verbs={"check": fail}, arg_keys={"check": set()})
        self.assertIsNone(outcome)
        self.assertFalse(result["ok"])
        self.assertEqual(result["exit_code"], 3)

    def test_job_log_is_bounded(self):
        def loud(args):
            return True, 0, "x" * (runner_core.MAX_LOG_CHARS + 5000)
        outcome, result, job_id = self.run_job(
            {"verb": "loud", "args": {}},
            functions={"loud": loud}, arg_keys={"loud": set()})
        self.assertIsNone(outcome)
        log = (self.jobs / f"{job_id}.log").read_text(
            encoding="utf-8")
        self.assertLessEqual(
            len(log), runner_core.MAX_LOG_CHARS + 100)
        self.assertIn("log truncated", log)

    def test_timeout_stops_process_group(self):
        pid_file = self.root / "grandchild.pid"
        script = (
            "import subprocess, sys, time;"
            "p = subprocess.Popen([sys.executable, '-c',"
            " 'import time; time.sleep(30)']);"
            f"open({str(pid_file)!r}, 'w').write(str(p.pid));"
            "time.sleep(30)")

        def slow(args):
            return [sys.executable, "-c", script], 1
        outcome, result, _ = self.run_job(
            {"verb": "slow", "args": {}},
            verbs={"slow": slow}, arg_keys={"slow": set()})
        self.assertEqual(outcome, 2)
        self.assertIn("timed out", result["error"])
        grandchild = int(pid_file.read_text(encoding="utf-8"))
        deadline = time.time() + 5
        while time.time() < deadline and platform_adapter.pid_alive(
                grandchild, reap_children=True):
            time.sleep(0.05)
        self.assertFalse(
            platform_adapter.pid_alive(grandchild,
                                       reap_children=True),
            "grandchild survived the timeout")


if __name__ == "__main__":
    unittest.main()
