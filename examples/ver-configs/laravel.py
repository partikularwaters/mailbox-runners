"""Verification verb table example: Laravel and PHP.

Copy the builders, VERBS, ARG_KEYS, and REQUIRED_TOOLS into the
CONFIG block of your installed ver-runner.py, replacing the Node
and TypeScript table.

Laravel has no honest typecheck analogue in the default stack,
so this table has no typecheck verb. That absence is the point:
a verb exists only when the project really runs the command.
The build verb is also absent; add one only when the project has
a real build step, and remember build is a check, never a
delivery step.

This file is an example table, not a runnable runner.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner_core  # noqa: E402

PHP = shutil.which("php")
PINT = "vendor/bin/pint"


def _require_php() -> str:
    if not PHP:
        raise ValueError("php not found on PATH")
    return PHP


def build_lint(args: dict) -> tuple[list[str], int]:
    return [_require_php(), PINT, "--test"], 300


def build_test(args: dict) -> tuple[list[str], int]:
    return [_require_php(), "artisan", "test"], 900


def build_test_file(args: dict) -> tuple[list[str], int]:
    raw = args.get("file")
    if not isinstance(raw, str) or not raw:
        raise ValueError("test-file needs args.file as a "
                         "non-empty string")
    candidate = (runner_core.REPO_ROOT / raw).resolve()
    if not candidate.is_relative_to(runner_core.REPO_ROOT):
        raise ValueError("test-file path must stay inside the repo")
    if not candidate.is_file():
        raise ValueError(f"test-file not found: {raw}")
    if not candidate.name.endswith("Test.php"):
        raise ValueError("test-file must name a *Test.php file")
    return [_require_php(), "artisan", "test", raw], 600


VERBS = {
    "lint": build_lint,
    "test": build_test,
    "test-file": build_test_file,
}

ARG_KEYS = {
    "lint": set(),
    "test": set(),
    "test-file": {"file"},
}

REQUIRED_TOOLS = ["php"]
