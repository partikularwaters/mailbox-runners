#!/usr/bin/env python3
"""Verification runner: typecheck, lint, test, test-file, build.

The verb table below is the Node and TypeScript example. Adapt
the CONFIG block to your stack, or copy a table from
examples/ver-configs/ in the mailbox-runners repository.

This runner proves the tree; it never ships anything. A failed
command (red tests, lint errors) is information: its result is
written and the loop continues. Build sits here as the last step of
the battery, classed as a check, never a delivery step.

Usage: python3 scripts/ver-runner.py
Mailbox: dev/agent-runner/ver/
Started by act-runner; the owner never starts it by hand.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner_core

NPM = shutil.which("npm")
NPX = shutil.which("npx")

# CONFIG (adapt per repo): the verb table for this repo's stack.
# Each builder returns (argv, timeout_seconds) or raises ValueError.
# A stack with no honest analogue for a verb simply has no such verb.
def build_typecheck(args: dict) -> tuple[list[str], int]:
    return [NPX, "tsc", "--noEmit"], 300


def build_lint(args: dict) -> tuple[list[str], int]:
    return [NPM, "run", "lint"], 600


def build_test(args: dict) -> tuple[list[str], int]:
    return [NPM, "test"], 900


def build_test_file(args: dict) -> tuple[list[str], int]:
    raw = args.get("file")
    if not isinstance(raw, str) or not raw:
        raise ValueError("test-file needs args.file as a non-empty string")
    candidate = (runner_core.REPO_ROOT / raw).resolve()
    if not candidate.is_relative_to(runner_core.REPO_ROOT):
        raise ValueError("test-file path must stay inside the repo")
    if not candidate.is_file():
        raise ValueError(f"test-file not found: {raw}")
    if not (candidate.name.endswith(".test.ts") or candidate.name.endswith(".test.tsx")):
        raise ValueError("test-file must name a .test.ts or .test.tsx file")
    return [NPM, "test", "--", raw], 600


def build_build(args: dict) -> tuple[list[str], int]:
    return [NPM, "run", "build"], 1200


VERBS = {
    "typecheck": build_typecheck,
    "lint": build_lint,
    "test": build_test,
    "test-file": build_test_file,
    "build": build_build,
}

REQUIRED_TOOLS = ["npm", "npx"]

ARG_KEYS = {
    "typecheck": set(),
    "lint": set(),
    "test": set(),
    "test-file": {"file"},
    "build": set(),
}

if __name__ == "__main__":
    sys.exit(runner_core.main(
        label="ver-runner",
        mailbox_name="ver",
        verbs=VERBS,
        required_tools=REQUIRED_TOOLS,
        arg_keys=ARG_KEYS,
    ))
