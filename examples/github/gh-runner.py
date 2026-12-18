#!/usr/bin/env python3
"""GitHub runner: Actions inspection plus gated repo-create and repo-establish.

Read verbs inspect GitHub Actions and repo existence. The only
write verb is repo-create: owner pinned, confirm-matched, empty
repo only, refuses when the repo already exists. No rerun, no
delete, no settings verbs. A failed command is information: its
result is written and the loop continues.

Usage: python3 scripts/gh-runner.py
Mailbox: dev/agent-runner/gh/
Started and monitored by the conductor as worker galleon-gh.
Recorded by Muse (Muse Spark 1.3), 2026-12-16.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner_core

GH = os.environ.get("GH_RUNNER_GH") or shutil.which("gh")
GIT = os.environ.get("GH_RUNNER_GIT") or shutil.which("git") or "git"
REPOS_ROOT = Path(os.environ.get("GH_RUNNER_REPOS_ROOT") or (Path.home() / "repos"))
SECRET_RE = re.compile(r"(^|/)(\.env($|\.)|credentials|.*secret.*|id_rsa.*|.*\.(pem|key)$)", re.I)
OWNER = os.environ.get("GH_RUNNER_OWNER") or "partikularwaters"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")

RUN_FIELDS = (
    "databaseId,status,conclusion,workflowName,headBranch,event,"
    "displayTitle,createdAt"
)
LOG_TAIL_LINES = 300
LOG_MAX_CHARS = 60000


def valid_run_id(args: dict) -> str:
    raw = args.get("run_id")
    if not isinstance(raw, str) or not raw.isdigit():
        raise ValueError("needs args.run_id as a numeric string")
    return raw


def build_runs(args: dict) -> tuple[list[str], int]:
    limit = args.get("limit", 5)
    if not isinstance(limit, int) or isinstance(limit, bool):
        raise ValueError("runs limit must be an integer 1..20")
    if limit < 1 or limit > 20:
        raise ValueError("runs limit must be an integer 1..20")
    return [GH, "run", "list", "--limit", str(limit),
            "--json", RUN_FIELDS], 120


def build_view(args: dict) -> tuple[list[str], int]:
    run_id = valid_run_id(args)
    return [GH, "run", "view", run_id,
            "--json", "status,conclusion,jobs"], 120


def log_failed(args: dict) -> tuple[bool, int, str]:
    try:
        run_id = valid_run_id(args)
    except ValueError as exc:
        return False, 2, f"log-failed refused: {exc}"
    proc = subprocess.run(
        [GH, "run", "view", run_id, "--log-failed"],
        cwd=runner_core.REPO_ROOT,
        shell=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=300,
        env={**os.environ, "NO_COLOR": "1", "FORCE_COLOR": "0"},
    )
    lines = (proc.stdout or "").splitlines()
    tail = "\n".join(lines[-LOG_TAIL_LINES:])
    if len(tail) > LOG_MAX_CHARS:
        tail = tail[-LOG_MAX_CHARS:]
    header = (
        f"gh run view {run_id} --log-failed exit={proc.returncode} "
        f"lines={len(lines)} shown_tail={min(len(lines), LOG_TAIL_LINES)}"
    )
    return proc.returncode == 0, proc.returncode, header + "\n" + tail


def _gh(argv, timeout=120):
    proc = subprocess.run(argv, cwd=runner_core.REPO_ROOT, shell=False,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        timeout=timeout, env={**os.environ, "NO_COLOR": "1", "FORCE_COLOR": "0"})
    out = (proc.stdout or "")[-LOG_MAX_CHARS:]
    return proc.returncode, out


def valid_name(args):
    name = args.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name) or ".." in name or name.endswith(".git"):
        raise ValueError("needs args.name as a repo slug")
    return name


def repo_view(args):
    try:
        name = valid_name(args)
        if set(args) - {"name"}:
            raise ValueError("unknown args")
    except ValueError as exc:
        return False, 2, f"repo-view refused: {exc}"
    code, out = _gh([GH, "repo", "view", f"{OWNER}/{name}", "--json", "nameWithOwner,url,visibility"])
    return code == 0, code, f"gh repo view {OWNER}/{name} exit={code}\n{out}"


def repo_create(args):
    try:
        name = valid_name(args)
        if set(args) - {"name", "visibility", "description", "confirm"}:
            raise ValueError("unknown args")
        visibility = args.get("visibility")
        if visibility not in ("public", "private"):
            raise ValueError("visibility must be public or private")
        if args.get("confirm") != f"repo-create {name}":
            raise ValueError(f"confirm must equal 'repo-create {name}'")
        description = args.get("description")
        if description is not None and (not isinstance(description, str) or not description.strip() or len(description) > 350 or "\n" in description):
            raise ValueError("description must be one line, 1..350 chars")
    except ValueError as exc:
        return False, 2, f"repo-create refused: {exc}"
    full = f"{OWNER}/{name}"
    code, out = _gh([GH, "repo", "view", full, "--json", "nameWithOwner,url,visibility"])
    if code == 0:
        return False, 3, f"repo-create refused: {full} already exists\n{out}"
    if "not found" not in out.lower() and "could not resolve" not in out.lower():
        return False, code, f"repo-create refused: existence check inconclusive exit={code}\n{out}"
    argv = [GH, "repo", "create", full, f"--{visibility}"]
    if description:
        argv += ["--description", description.strip()]
    code, out = _gh(argv)
    if code != 0:
        return False, code, f"gh repo create {full} exit={code}\n{out}"
    vcode, vout = _gh([GH, "repo", "view", full, "--json", "nameWithOwner,url,visibility"])
    return vcode == 0, vcode, f"created {full} visibility={visibility}\n{out}\nverify exit={vcode}\n{vout}"



def _run(argv, cwd, timeout=300):
    proc = subprocess.run(argv, cwd=cwd, shell=False,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        timeout=timeout, env={**os.environ, "NO_COLOR": "1", "FORCE_COLOR": "0"})
    return proc.returncode, (proc.stdout or "")[-LOG_MAX_CHARS:]


def repo_establish(args):
    """Gated initial publish: init, remote, add, commit, push, verify.

    One approval covers the exact name, file list (or add_all),
    subject/body/trailer, and plain push. Refuses existing history,
    a pre-staged index, secret-shaped names, and any remote other
    than the pinned owner URL. No force, ever.
    """
    try:
        name = valid_name(args)
        if set(args) - {"name", "local_path", "branch", "remote_url",
                        "files", "add_all", "subject", "body",
                        "trailer", "confirm"}:
            raise ValueError("unknown args")
        if args.get("confirm") != f"repo-establish {name}":
            raise ValueError(f"confirm must equal 'repo-establish {name}'")
        if args.get("branch", "main") != "main":
            raise ValueError("branch must be main")
        expected_remote = f"https://github.com/{OWNER}/{name}.git"
        if args.get("remote_url") != expected_remote:
            raise ValueError(f"remote_url must equal {expected_remote}")
        local = Path(args.get("local_path") or "")
        if local.resolve() != (REPOS_ROOT / name).resolve():
            raise ValueError(f"local_path must be {REPOS_ROOT / name}")
        subject = args.get("subject")
        if not isinstance(subject, str) or not subject.strip() or "\n" in subject:
            raise ValueError("subject must be one non-empty line")
        for field in ("body", "trailer"):
            value = args.get(field)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{field} must be a non-empty string")
        files = args.get("files")
        add_all = args.get("add_all", False)
        if bool(files) == bool(add_all):
            raise ValueError("give exactly one of files or add_all")
        if files is not None:
            if not isinstance(files, list) or not files:
                raise ValueError("files must be a non-empty list")
            if len(set(files)) != len(files):
                raise ValueError("files contains duplicates")
            for rel in files:
                if (not isinstance(rel, str) or rel.startswith("/")
                        or ".." in Path(rel).parts or rel.startswith(".git/")
                        or SECRET_RE.search(rel)):
                    raise ValueError(f"refused file path: {rel!r}")
    except ValueError as exc:
        return False, 2, f"repo-establish refused: {exc}"

    full = f"{OWNER}/{name}"
    code, out = _gh([GH, "repo", "view", full, "--json",
                     "nameWithOwner,url,visibility"])
    if code != 0:
        return False, code, f"repo-establish refused: {full} not verified\n{out}"
    if not local.is_dir():
        return False, 3, f"repo-establish refused: {local} missing"
    if files:
        missing = [rel for rel in files if not (local / rel).is_file()]
        if missing:
            return False, 3, f"repo-establish refused: missing files {missing}"
    else:
        secrets = [str(p.relative_to(local)) for p in local.rglob("*")
                   if p.is_file() and ".git" not in p.parts
                   and SECRET_RE.search(str(p.relative_to(local)))]
        if secrets:
            return False, 3, f"repo-establish refused: secret-shaped {secrets}"

    log = [f"establish {full} from {local}"]
    def step(label, argv):
        code, out = _run(argv, local)
        log.append(f"{label} exit={code}\n{out}".rstrip())
        return code

    if (local / ".git").exists():
        code, out = _run([GIT, "rev-parse", "--verify", "HEAD"], local)
        if code == 0:
            return False, 3, ("repo-establish refused: existing commits; "
                              "establish is initial publish only\n" + "\n".join(log))
        code, staged = _run([GIT, "diff", "--cached", "--name-only"], local)
        if code != 0 or staged.strip():
            return False, 3, ("repo-establish refused: pre-staged index\n"
                              + staged + "\n".join(log))
        code, remote = _run([GIT, "remote", "get-url", "origin"], local)
        if code == 0 and remote.strip() != expected_remote:
            return False, 3, f"repo-establish refused: origin is {remote.strip()}"
        if code != 0:
            if step("remote add", [GIT, "remote", "add", "origin", expected_remote]):
                return False, 4, "\n".join(log)
        elif step("remote set-url", [GIT, "remote", "set-url", "origin", expected_remote]):
            return False, 4, "\n".join(log)
    else:
        if step("init", [GIT, "init", "-b", "main"]):
            return False, 4, "\n".join(log)
        if step("remote add", [GIT, "remote", "add", "origin", expected_remote]):
            return False, 4, "\n".join(log)

    add_argv = [GIT, "add", "-A"] if add_all else [GIT, "add", "--", *files]
    if step("add", add_argv):
        return False, 4, "\n".join(log)
    code, staged = _run([GIT, "diff", "--cached", "--name-only"], local)
    staged_set = set(staged.split())
    if code != 0 or not staged_set:
        return False, 4, "repo-establish failed: nothing staged\n" + "\n".join(log)
    if files and staged_set != set(files):
        return False, 4, (f"repo-establish failed: staged {sorted(staged_set)} "
                          f"!= approved {sorted(files)}\n" + "\n".join(log))
    log.append(f"staged {len(staged_set)} files")
    commit_argv = [GIT, "commit", "-m", subject.strip()]
    for field in ("body", "trailer"):
        if args.get(field):
            commit_argv += ["-m", args[field].strip()]
    if step("commit", commit_argv):
        return False, 4, "\n".join(log)
    if step("push", [GIT, "push", "-u", "origin", "main"]):
        return False, 4, "committed locally, push failed\n" + "\n".join(log)
    code, head = _run([GIT, "rev-parse", "HEAD"], local)
    code2, status = _run([GIT, "status", "--porcelain"], local)
    vcode, vout = _gh([GH, "repo", "view", full, "--json",
                       "nameWithOwner,url,visibility"])
    log.append(f"head {head.strip()} status_clean={not status.strip()} "
               f"verify exit={vcode}\n{vout}")
    ok = code == 0 and code2 == 0 and not status.strip() and vcode == 0
    return ok, 0 if ok else 4, "\n".join(log)


VERBS = {
    "runs": build_runs,
    "view": build_view,
}

FUNCTIONS = {
    "log-failed": log_failed,
    "repo-view": repo_view,
    "repo-create": repo_create,
    "repo-establish": repo_establish,
}

if __name__ == "__main__":
    sys.exit(runner_core.main(
        label="gh-runner",
        mailbox_name="gh",
        verbs=VERBS,
        functions=FUNCTIONS,
        required_tools=["gh"],
    ))
