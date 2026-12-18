"""Verification verb table example: Rust.

Copy the builders, VERBS, ARG_KEYS, and REQUIRED_TOOLS into the
CONFIG block of your installed ver-runner.py, replacing the Node
and TypeScript table.

test-file names an integration test target: args.file is the
test target name, validated as a simple token, and the verb runs
cargo test --test <name>. Unit tests inside src/ run through
the test verb.

This file is an example table, not a runnable runner.
"""

from __future__ import annotations

import re
import shutil

CARGO = shutil.which("cargo")
TARGET_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _require_cargo() -> str:
    if not CARGO:
        raise ValueError("cargo not found on PATH")
    return CARGO


def build_typecheck(args: dict) -> tuple[list[str], int]:
    return [_require_cargo(), "check", "--all-targets"], 600


def build_lint(args: dict) -> tuple[list[str], int]:
    return [_require_cargo(), "clippy", "--all-targets", "--",
            "-D", "warnings"], 600


def build_test(args: dict) -> tuple[list[str], int]:
    return [_require_cargo(), "test"], 1200


def build_test_file(args: dict) -> tuple[list[str], int]:
    raw = args.get("file")
    if not isinstance(raw, str) or not TARGET_RE.match(raw):
        raise ValueError("test-file needs args.file as an "
                         "integration test target name")
    return [_require_cargo(), "test", "--test", raw], 900


def build_build(args: dict) -> tuple[list[str], int]:
    return [_require_cargo(), "build", "--release"], 1200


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

REQUIRED_TOOLS = ["cargo"]
