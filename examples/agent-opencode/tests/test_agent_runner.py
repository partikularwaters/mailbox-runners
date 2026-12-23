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


class ValidateAgy(unittest.TestCase):
    """agy verbs: validation, argv shape, refusals. Fixture only,
    no agy binary is invoked."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.workdir = self.root / "project"
        self.workdir.mkdir()
        self.prompt = self.workdir / "prompt.md"
        self.prompt.write_text("Audit the bounded thing.\n",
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
                "workdir": str(self.workdir),
                "model": "example-model-medium"}
        base.update(overrides)
        return base

    def test_valid_args_pass_defaults(self):
        prompt, workdir, model, effort, timeout = \
            mod.validate_agy_run(self.args())
        self.assertEqual(prompt, self.prompt.resolve())
        self.assertEqual(workdir, self.workdir.resolve())
        self.assertEqual(effort, "medium")
        self.assertEqual(timeout, mod.TIMEOUT_DEFAULT)

    def test_effort_levels(self):
        for effort in ("low", "medium", "high", "xhigh"):
            mod.validate_agy_run(self.args(effort=effort))
        with self.assertRaises(ValueError):
            mod.validate_agy_run(self.args(effort="max"))

    def test_model_pattern(self):
        self.assertTrue(mod.AGY_MODEL_RE.match("model name (v2)"))
        self.assertFalse(mod.AGY_MODEL_RE.match("a; rm -rf"))
        with self.assertRaises(ValueError):
            mod.validate_agy_run(self.args(model="a; rm -rf"))

    def test_unknown_arg_and_timeout_cap(self):
        with self.assertRaises(ValueError):
            mod.validate_agy_run(self.args(shell="x"))
        with self.assertRaises(ValueError):
            mod.validate_agy_run(self.args(timeout=99999))

    def test_allowlist_and_unconfigured_refuse(self):
        with self.assertRaises(ValueError):
            mod.validate_agy_run(self.args(workdir="/etc"))
        with self.assertRaises(ValueError):
            mod.validate_agy_run(
                self.args(prompt_path="/etc/hostname"))
        mod.WORKDIR_ALLOWLIST = []
        mod.PROMPT_ROOTS = []
        with self.assertRaises(ValueError):
            mod.validate_agy_run(self.args())

    def test_argv_is_plan_mode(self):
        argv = mod.agy_argv("agy", "m", "high",
                            pathlib.Path("/x/y"), 60, "hi")
        self.assertEqual(argv, ["agy", "--model", "m",
                                "--effort", "high",
                                "--mode", "plan",
                                "--add-dir", "/x/y",
                                "--print-timeout", "60s",
                                "-p", "hi"])

    def test_agy_models_takes_no_args(self):
        with self.assertRaises(ValueError):
            mod.run_agy_models({"model": "m"})

    def test_verbs_registered(self):
        self.assertIn("agy-run", mod.FUNCTIONS)
        self.assertIn("agy-models", mod.FUNCTIONS)


if __name__ == "__main__":
    unittest.main()
