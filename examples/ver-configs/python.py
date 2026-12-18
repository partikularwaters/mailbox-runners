"""Verification verb table example: Python.

Copy the builders, VERBS, ARG_KEYS, and REQUIRED_TOOLS into the
CONFIG block of your installed ver-runner.py, replacing the Node
and TypeScript table. Adapt the tools to your project: the table
below assumes mypy, ruff, and pytest. A stack with no honest
analogue for a verb simply has no such verb; delete the builder
instead of inventing a command your project does not run. A
standard-library project can reduce the table to one verb: a test
builder returning [sys.executable, "-m", "unittest", "discover"],
ARG_KEYS with only the test entry, and REQUIRED_TOOLS empty.

This file is an example table, not a runnable runner. It expects
runner_core beside the installed ver-runner.py, exactly as the
family ships.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner_core  # noqa: E402

PYTHON = sys.executable
MYPY = shutil.which("mypy")
RUFF = shutil.which("ruff")
PYTEST = shutil.which("pytest")


def build_typecheck(args: dict) -> tuple[list[str], int]:
    if not MYPY:
        raise ValueError("mypy not found on PATH")
    return [MYPY, "."], 300


def build_lint(args: dict) -> tuple[list[str], int]:
    if not RUFF:
        raise ValueError("ruff not found on PATH")
    return [RUFF, "check", "."], 300


def build_test(args: dict) -> tuple[list[str], int]:
    if not PYTEST:
        raise ValueError("pytest not found on PATH")
    return [PYTEST, "-q"], 900


def build_test_file(args: dict) -> tuple[list[str], int]:
    if not PYTEST:
        raise ValueError("pytest not found on PATH")
    raw = args.get("file")
    if not isinstance(raw, str) or not raw:
        raise ValueError("test-file needs args.file as a "
                         "non-empty string")
    candidate = (runner_core.REPO_ROOT / raw).resolve()
    if not candidate.is_relative_to(runner_core.REPO_ROOT):
        raise ValueError("test-file path must stay inside the repo")
    if not candidate.is_file():
        raise ValueError(f"test-file not found: {raw}")
    if not (candidate.name.startswith("test_")
            and candidate.name.endswith(".py")):
        raise ValueError("test-file must name a test_*.py file")
    return [PYTEST, "-q", raw], 600


def build_build(args: dict) -> tuple[list[str], int]:
    return [PYTHON, "-m", "build"], 600


VERBS = {
    "typecheck": build_typecheck,
    "lint": build_lint,
    "test": build_test,
    "test-file": build_test_file,
    "build": build_build,
}

ARG_KEYS = {
    "typecheck": set(),
    "lint": set(),
    "test": set(),
    "test-file": {"file"},
    "build": set(),
}

REQUIRED_TOOLS = ["mypy", "ruff", "pytest"]
