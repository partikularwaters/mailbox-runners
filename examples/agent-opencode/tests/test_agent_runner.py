"""Agent worker example tests: configuration and validation."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "agent_runner",
    pathlib.Path(__file__).parent.parent / "agent-runner.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Validate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.workdir = self.root / "project"
        self.workdir.mkdir()
        self.prompt = self.workdir / "prompt.md"
        self.prompt.write_text("Do the bounded thing.\n",
                               encoding="utf-8")
        mod.configure({
            "workdir_allowlist": [str(self.root)],
            "prompt_roots": [str(self.root)],
        })

    def tearDown(self):
        mod.WORKDIR_ALLOWLIST = []
        mod.PROMPT_ROOTS = []
        self.tmp.cleanup()

    def args(self, **overrides):
        base = {"prompt_path": str(self.prompt),
                "workdir": str(self.workdir), "model": "a/b"}
        base.update(overrides)
        return base

    def test_valid_args_pass(self):
        prompt, workdir, model, timeout = mod.validate_opencode_run(
            self.args())
        self.assertEqual(prompt, self.prompt.resolve())
        self.assertEqual(workdir, self.workdir.resolve())
        self.assertEqual(model, "a/b")

    def test_model_pattern(self):
        self.assertTrue(mod.MODEL_RE.match("provider/model-name"))
        self.assertFalse(mod.MODEL_RE.match("model-only"))
        self.assertFalse(mod.MODEL_RE.match("a/b; rm -rf"))

    def test_timeout_cap(self):
        with self.assertRaises(ValueError):
            mod.validate_opencode_run(self.args(timeout=99999))

    def test_unknown_arg(self):
        with self.assertRaises(ValueError):
            mod.validate_opencode_run(self.args(shell="x"))

    def test_workdir_allowlist(self):
        with self.assertRaises(ValueError):
            mod.validate_opencode_run(self.args(workdir="/etc"))

    def test_prompt_outside_roots(self):
        with self.assertRaises(ValueError):
            mod.validate_opencode_run(
                self.args(prompt_path="/etc/hostname"))

    def test_unconfigured_worker_refuses(self):
        mod.WORKDIR_ALLOWLIST = []
        mod.PROMPT_ROOTS = []
        with self.assertRaises(ValueError):
            mod.validate_opencode_run(self.args())

    def test_missing_config_file_refuses(self):
        with self.assertRaises(ValueError):
            mod.load_config(self.root / "agent.json")

    def test_config_unknown_keys_refuse(self):
        path = self.root / "agent.json"
        path.write_text(json.dumps({
            "workdir_allowlist": [str(self.root)],
            "shell": True,
        }), encoding="utf-8")
        with self.assertRaises(ValueError):
            mod.configure(mod.load_config(path))

    def test_argv_carries_dir_flag(self):
        argv = mod.opencode_argv(
            "opencode", "a/b", pathlib.Path("/x/y"), "hi")
        self.assertEqual(
            argv, ["opencode", "run", "--dir", "/x/y", "-m", "a/b", "hi"])

    def test_env_pwd_matches_workdir(self):
        env = mod.opencode_env(pathlib.Path("/x/y"))
        self.assertEqual(env["PWD"], "/x/y")


if __name__ == "__main__":
    unittest.main()
