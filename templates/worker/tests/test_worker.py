"""Template worker tests: verbs, refusals, and evidence files."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "template_worker",
    pathlib.Path(__file__).parent.parent / "worker.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class TemplateWorker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.mailbox = self.root / "mailbox"
        self.jobs = self.mailbox / "jobs"
        self.jobs.mkdir(parents=True)
        mod.MAILBOX = self.mailbox
        mod.JOBS_DIR = self.jobs
        mod.STATUS_FILE = self.mailbox / "status.json"
        mod.STOP_FILE = self.mailbox / "STOP"
        mod.AUDIT_FILE = self.mailbox / "audit.log"
        mod.NOTES_DIR = self.root / "notes"
        self.counter = 0

    def tearDown(self):
        self.tmp.cleanup()

    def run_job(self, payload):
        self.counter += 1
        job_id = f"{self.counter:03d}"
        request = self.jobs / f"{job_id}.request.json"
        request.write_text(json.dumps(payload), encoding="utf-8")
        outcome = mod.run_job(job_id, request)
        result = json.loads(
            (self.jobs / f"{job_id}.result.json").read_text(
                encoding="utf-8"))
        return outcome, result

    def test_ping(self):
        outcome, result = self.run_job({"verb": "ping", "args": {}})
        self.assertIsNone(outcome)
        self.assertTrue(result["ok"])
        self.assertEqual(result["summary"], "pong")

    def test_write_note_with_confirm(self):
        outcome, result = self.run_job({
            "verb": "write-note",
            "args": {"name": "hello.txt", "text": "hello\n",
                     "confirm": "write-note"}})
        self.assertIsNone(outcome)
        self.assertTrue(result["ok"], result)
        note = self.root / "notes" / "hello.txt"
        self.assertEqual(note.read_text(encoding="utf-8"), "hello\n")

    def test_write_note_missing_confirm_halts(self):
        outcome, result = self.run_job({
            "verb": "write-note",
            "args": {"name": "hello.txt", "text": "hello\n"}})
        self.assertEqual(outcome, 2)
        self.assertIn("confirm", result["error"])
        self.assertFalse((self.root / "notes").exists())

    def test_unknown_verb_halts(self):
        outcome, result = self.run_job(
            {"verb": "shell", "args": {"command": "ls"}})
        self.assertEqual(outcome, 2)
        self.assertIn("unknown verb", result["error"])

    def test_unknown_keys_halt(self):
        outcome, result = self.run_job(
            {"verb": "ping", "args": {}, "extra": True})
        self.assertEqual(outcome, 2)
        self.assertIn("unknown job keys", result["error"])
        outcome, result = self.run_job(
            {"verb": "ping", "args": {"loud": True}})
        self.assertEqual(outcome, 2)
        self.assertIn("unknown args", result["error"])

    def test_note_name_traversal_halts(self):
        outcome, result = self.run_job({
            "verb": "write-note",
            "args": {"name": "../escape.txt", "text": "x",
                     "confirm": "write-note"}})
        self.assertEqual(outcome, 2)
        self.assertFalse((self.root / "escape.txt").exists())


if __name__ == "__main__":
    unittest.main()
