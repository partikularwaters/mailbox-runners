"""Repository invariants: adapter copies and the installer."""

from __future__ import annotations

import hashlib
import importlib.util
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADAPTER_COPIES = (
    "watchdog/platform_adapter.py",
    "conductor/platform_adapter.py",
    "family/platform_adapter.py",
    "examples/agent-opencode/platform_adapter.py",
    "templates/worker/platform_adapter.py",
)

spec = importlib.util.spec_from_file_location(
    "install_family", ROOT / "scripts" / "install-family.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class AdapterCopies(unittest.TestCase):
    def test_adapter_copies_are_byte_identical(self):
        digests = {}
        for relative in ADAPTER_COPIES:
            data = (ROOT / relative).read_bytes()
            digests[relative] = hashlib.sha256(data).hexdigest()
        self.assertEqual(
            len(set(digests.values())), 1,
            f"platform_adapter.py copies diverged: {digests}. "
            f"Edit every copy in the same change.")


class Installer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = pathlib.Path(self.tmp.name) / "repo"
        self.repo.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_install_copies_family_and_gitignore(self):
        copied = installer.install(self.repo, ROOT / "family")
        self.assertEqual(len(copied), len(installer.FAMILY_FILES))
        for name in installer.FAMILY_FILES:
            self.assertTrue((self.repo / "scripts" / name).is_file())
        gitignore = (self.repo / ".gitignore").read_text(
            encoding="utf-8")
        self.assertIn("dev/agent-runner/", gitignore)

    def test_install_refuses_overwrite(self):
        installer.install(self.repo, ROOT / "family")
        with self.assertRaises(ValueError):
            installer.install(self.repo, ROOT / "family")

    def test_install_refuses_missing_target(self):
        with self.assertRaises(ValueError):
            installer.install(self.repo / "missing", ROOT / "family")


if __name__ == "__main__":
    unittest.main()
