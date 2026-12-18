#!/usr/bin/env python3
"""Git runner: read-only git verbs, plus gated write verbs.

Git enters only through these fixed verbs: see the state before
drafting, and change it only on the owner's word. Read-only verbs
are free to use:

  git-status, git-diff, git-diff-staged, git-log, git-branch,
  git-show, git-remote, git-stash-list, git-fetch

Write verbs are disabled by default. The owner enables them by
setting ENABLE_WRITE_VERBS = True below, after deciding that this
repository should accept history-changing jobs at all. Even when
enabled, each write verb requires args.confirm equal to the verb
name, and the owner approves the exact action before the job is
written. The confirm argument is an intent gate, not
authentication: anyone who can write to the mailbox can invoke
every verb the runner exposes.

  commit   - stages exactly the files its job lists and commits
             with exactly the message its job carries.
  amend    - rewrites the last commit's message (and staged files
             when its job lists them) with exactly the message its
             job carries.
  push     - pushes one named branch to one named remote. Never
             force, never --force-with-lease.
  checkout - switches to one named branch. Git itself refuses
             when the switch would lose work.
  restore  - discards uncommitted changes in the files its job
             lists, or unstages them when args.staged is true.
             Only when the owner says to discard those changes.

There is no merge, rebase, stash push/pop, tag, or branch
create/delete verb. Merges and review stay with the owner.

Usage: python3 scripts/git-runner.py
Mailbox: dev/agent-runner/git/
Started by act-runner; the owner never starts it by hand.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner_core

GIT = shutil.which("git")

# CONFIG (owner decision): write verbs stay disabled until the
# owner sets this to True for this repository. Read-only verbs
# are unaffected. Enabling write verbs is a deliberate act: a
# mailbox writer can then commit, amend, push, checkout, and
# restore through jobs, gated by the confirm argument and by the
# owner's approval of each exact action.
ENABLE_WRITE_VERBS = False

WRITE_VERBS = ("commit", "amend", "push", "checkout", "restore")


def validate_repo_paths(raw: object, *, required: bool) -> list[str]:
    if raw is None and not required:
        return []
    if not isinstance(raw, list) or (required and not raw):
        raise ValueError("files must be a non-empty list of repo-relative paths" if required else "files must be a list of repo-relative paths")
    paths: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item:
            raise ValueError("files entries must be non-empty strings")
        candidate = (runner_core.REPO_ROOT / item).resolve()
        if not candidate.is_relative_to(runner_core.REPO_ROOT):
            raise ValueError(f"path must stay inside the repo: {item}")
        paths.append(item)
    return paths


def validate_git_token(raw: object, *, field: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{field} must be a non-empty string")
    if raw.startswith("-") or any(ch.isspace() for ch in raw) or ".." in raw:
        raise ValueError(f"{field} must not start with '-', contain whitespace, or contain '..'")
    return raw


def build_git_status(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    return [
        ([GIT, "status", "--porcelain", "--branch"], 60),
        ([GIT, "log", "--oneline", "-5"], 60),
    ]


def build_git_diff(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    files = validate_repo_paths(args.get("files"), required=False)
    scope = ["--", *files] if files else []
    return [
        ([GIT, "diff", "HEAD", "--stat", *scope], 120),
        ([GIT, "diff", "HEAD", *scope], 120),
    ]


def build_git_diff_staged(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    files = validate_repo_paths(args.get("files"), required=False)
    scope = ["--", *files] if files else []
    return [
        ([GIT, "diff", "--cached", "--stat", *scope], 120),
        ([GIT, "diff", "--cached", *scope], 120),
    ]


def build_git_log(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    count = args.get("count", 10)
    if not isinstance(count, int) or isinstance(count, bool) or count < 1 or count > 50:
        raise ValueError("git-log needs args.count as an integer from 1 to 50")
    return [([GIT, "log", "--oneline", f"-{count}"], 60)]


def build_git_branch(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    return [([GIT, "branch", "-vv"], 60)]


def build_git_show(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    ref = validate_git_token(args.get("ref"), field="ref")
    return [
        ([GIT, "show", "--stat", ref], 120),
        ([GIT, "show", ref], 120),
    ]


def build_git_remote(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    return [([GIT, "remote", "-v"], 60)]


def build_git_stash_list(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    return [([GIT, "stash", "list"], 60)]


def build_git_fetch(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    remote = args.get("remote")
    if remote is None:
        fetch = [GIT, "fetch"]
    else:
        fetch = [GIT, "fetch", validate_git_token(remote, field="remote")]
    return [
        (fetch, 300),
        ([GIT, "status", "--porcelain", "--branch"], 60),
    ]


def build_commit(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    files = validate_repo_paths(args.get("files"), required=True)
    subject = args.get("subject")
    if not isinstance(subject, str) or not subject.strip():
        raise ValueError("commit needs args.subject as a non-empty string")
    commit_argv = [GIT, "commit", "-m", subject]
    for field in ("body", "trailer"):
        value = args.get(field)
        if value is not None:
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"commit args.{field} must be a non-empty string when present")
            commit_argv += ["-m", value]
    return [
        ([GIT, "add", "--", *files], 120),
        ([GIT, "diff", "--cached", "--stat"], 60),
        (commit_argv, 600),
        ([GIT, "log", "-1", "--format=%H%n%s"], 60),
        ([GIT, "status", "--porcelain"], 60),
    ]


def build_amend(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    files = validate_repo_paths(args.get("files"), required=False)
    subject = args.get("subject")
    if not isinstance(subject, str) or not subject.strip():
        raise ValueError("amend needs args.subject as a non-empty string")
    amend_argv = [GIT, "commit", "--amend", "-m", subject]
    for field in ("body", "trailer"):
        value = args.get(field)
        if value is not None:
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"amend args.{field} must be a non-empty string when present")
            amend_argv += ["-m", value]
    steps: list[tuple[list[str], int]] = []
    if files:
        steps.append(([GIT, "add", "--", *files], 120))
        steps.append(([GIT, "diff", "--cached", "--stat"], 60))
    steps += [
        (amend_argv, 600),
        ([GIT, "log", "-1", "--format=%H%n%s"], 60),
        ([GIT, "status", "--porcelain"], 60),
    ]
    return steps


def build_push(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    branch = validate_git_token(args.get("branch"), field="branch")
    remote = args.get("remote", "origin")
    remote = validate_git_token(remote, field="remote")
    return [
        ([GIT, "push", remote, branch], 300),
        ([GIT, "status", "--porcelain", "--branch"], 60),
    ]


def build_checkout(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    branch = validate_git_token(args.get("branch"), field="branch")
    return [
        ([GIT, "checkout", branch], 120),
        ([GIT, "status", "--porcelain", "--branch"], 60),
    ]


def build_restore(args: dict) -> list[tuple[list[str], int]]:
    if not GIT:
        raise ValueError("git not found on PATH")
    files = validate_repo_paths(args.get("files"), required=True)
    staged = args.get("staged", False)
    if not isinstance(staged, bool):
        raise ValueError("restore args.staged must be a boolean when present")
    if staged:
        restore = [GIT, "restore", "--staged", "--", *files]
    else:
        restore = [GIT, "restore", "--", *files]
    return [
        (restore, 120),
        ([GIT, "status", "--porcelain"], 60),
    ]


def _write_handler(verb, builder):
    """Gate a write verb behind the opt-in flag and the confirm."""
    def handler(args: dict) -> list[tuple[list[str], int]]:
        if not ENABLE_WRITE_VERBS:
            raise ValueError(
                f"{verb} is a write verb and write verbs are "
                f"disabled; the owner enables them by setting "
                f"ENABLE_WRITE_VERBS = True in git-runner.py")
        if args.get("confirm") != verb:
            raise ValueError(
                f"{verb} needs args.confirm == {verb!r}")
        return builder(args)
    return handler


HANDLERS = {
    "git-status": build_git_status,
    "git-diff": build_git_diff,
    "git-diff-staged": build_git_diff_staged,
    "git-log": build_git_log,
    "git-branch": build_git_branch,
    "git-show": build_git_show,
    "git-remote": build_git_remote,
    "git-stash-list": build_git_stash_list,
    "git-fetch": build_git_fetch,
    "commit": _write_handler("commit", build_commit),
    "amend": _write_handler("amend", build_amend),
    "push": _write_handler("push", build_push),
    "checkout": _write_handler("checkout", build_checkout),
    "restore": _write_handler("restore", build_restore),
}

ARG_KEYS = {
    "git-status": set(),
    "git-diff": {"files"},
    "git-diff-staged": {"files"},
    "git-log": {"count"},
    "git-branch": set(),
    "git-show": {"ref"},
    "git-remote": set(),
    "git-stash-list": set(),
    "git-fetch": {"remote"},
    "commit": {"files", "subject", "body", "trailer", "confirm"},
    "amend": {"files", "subject", "body", "trailer", "confirm"},
    "push": {"branch", "remote", "confirm"},
    "checkout": {"branch", "confirm"},
    "restore": {"files", "staged", "confirm"},
}

if __name__ == "__main__":
    sys.exit(runner_core.main(
        label="git-runner",
        mailbox_name="git",
        handlers=HANDLERS,
        required_tools=["git"],
        arg_keys=ARG_KEYS,
    ))
