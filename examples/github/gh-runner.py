#!/usr/bin/env python3
"""GitHub runner: Actions inspection plus gated repo write verbs.

Read verbs inspect GitHub Actions and repo existence. Write verbs are gated:
owner pinned, confirm-matched, refusing on any mismatch. No
rerun, no delete, no settings verbs. A failed command is information: its
result is written and the loop continues.

Usage: python3 scripts/gh-runner.py
Mailbox: dev/agent-runner/gh/
Started and monitored by the conductor, or by hand for a first proof.
Set GH_RUNNER_OWNER to the GitHub owner every verb is pinned to.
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
OWNER = os.environ.get("GH_RUNNER_OWNER") or "your-github-owner"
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


def _pinned_repo(args, verb, extra_keys):
    """Shared validation for repo-status and repo-refresh-history."""
    name = valid_name(args)
    if set(args) - extra_keys:
        raise ValueError("unknown args")
    if args.get("branch", "main") != "main":
        raise ValueError("branch must be main")
    expected_remote = f"https://github.com/{OWNER}/{name}.git"
    if args.get("remote_url") != expected_remote:
        raise ValueError(f"remote_url must equal {expected_remote}")
    local = Path(args.get("local_path") or "")
    if local.resolve() != (REPOS_ROOT / name).resolve():
        raise ValueError(f"local_path must be {REPOS_ROOT / name}")
    return name, local, expected_remote


def _safe_rel_list(value, field):
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field} must be a non-empty list")
    if len(set(value)) != len(value):
        raise ValueError(f"{field} contains duplicates")
    for rel in value:
        if (not isinstance(rel, str) or rel.startswith("/")
                or ".." in Path(rel).parts or rel.startswith(".git/")):
            raise ValueError(f"refused file path: {rel!r}")
    return value


def _repo_state(local):
    """Read-only state lines plus parsed facts. No mutation."""
    facts = {}
    lines = []
    def q(label, argv):
        code, out = _run(argv, local)
        lines.append(f"{label} exit={code}\n{out}".rstrip())
        return code, out.strip()
    code, branch = q("branch", [GIT, "symbolic-ref", "--short", "-q", "HEAD"])
    facts["branch"] = branch if code == 0 else None
    code, head = q("head", [GIT, "rev-parse", "HEAD"])
    facts["head"] = head if code == 0 else None
    code, remote = q("remote", [GIT, "config", "--get", "remote.origin.url"])
    facts["remote"] = remote if code == 0 else None
    code, status = q("status", [GIT, "status", "--porcelain=v1", "-uall"])
    facts["status"] = status
    code, staged = q("staged", [GIT, "diff", "--cached", "--name-only"])
    facts["staged"] = staged.splitlines() if code == 0 and staged else []
    code, log = q("log", [GIT, "log", "--oneline", "-5"])
    facts["log"] = log
    code, tracked = q("ls-files", [GIT, "ls-files"])
    facts["tracked"] = set(tracked.splitlines()) if code == 0 else set()
    gitdir = local / ".git"
    facts["in_progress"] = [n for n in ("MERGE_HEAD", "REBASE_HEAD",
        "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")
        if (gitdir / n).exists()]
    return facts, lines


def repo_status(args):
    """Read-only: branch, head, remote, status, log, tracked check."""
    try:
        name, local, expected_remote = _pinned_repo(
            args, "repo-status",
            {"name", "local_path", "branch", "remote_url", "check_files"})
        check = args.get("check_files")
        if check is not None:
            check = _safe_rel_list(check, "check_files")
    except ValueError as exc:
        return False, 2, f"repo-status refused: {exc}"
    if not (local / ".git").exists():
        return False, 3, f"repo-status refused: {local} is not a git repo"
    facts, lines = _repo_state(local)
    head_lines = [f"repo-status {OWNER}/{name} at {local}",
                  f"branch={facts['branch']} head={facts['head']}",
                  f"remote={facts['remote']} pinned={expected_remote}",
                  f"staged={facts['staged']}",
                  f"in_progress={facts['in_progress']}",
                  f"tracked_count={len(facts['tracked'])}"]
    if check:
        for rel in check:
            head_lines.append(
                f"check {rel}: tracked={rel in facts['tracked']} "
                f"on_disk={(local / rel).exists()}")
    return True, 0, "\n".join(head_lines + lines)


def repo_refresh_history(args):
    """Gated history refresh: one clean root commit, force-with-lease.

    Removes exactly remove_files, preserves the full current working
    tree otherwise, rewrites main to a single root commit with the
    approved subject/body/trailer, and force-pushes with lease
    pinned to the remote head seen at fetch. Refuses detached HEAD,
    non-main branch, merge/rebase in progress, pre-staged index,
    non-pinned remote, local head differing from origin/main,
    secret-shaped files, and any remove file surviving into the
    new tree. The human approves the exact removal, message, and
    force push in chat before this job is written.
    """
    try:
        name, local, expected_remote = _pinned_repo(
            args, "repo-refresh-history",
            {"name", "local_path", "branch", "remote_url",
             "remove_files", "subject", "body", "trailer", "confirm"})
        if args.get("confirm") != f"repo-refresh-history {name}":
            raise ValueError(
                f"confirm must equal 'repo-refresh-history {name}'")
        remove_files = _safe_rel_list(args.get("remove_files"),
                                      "remove_files")
        subject = args.get("subject")
        if not isinstance(subject, str) or not subject.strip() or "\n" in subject:
            raise ValueError("subject must be one non-empty line")
        for field in ("body", "trailer"):
            value = args.get(field)
            if value is not None and (not isinstance(value, str)
                                      or not value.strip()):
                raise ValueError(f"{field} must be a non-empty string")
    except ValueError as exc:
        return False, 2, f"repo-refresh-history refused: {exc}"

    full = f"{OWNER}/{name}"
    code, out = _gh([GH, "repo", "view", full, "--json",
                     "nameWithOwner,url,visibility"])
    if code != 0:
        return False, code, f"repo-refresh-history refused: {full} not verified\n{out}"
    if not (local / ".git").exists():
        return False, 3, f"repo-refresh-history refused: {local} is not a git repo"

    log = [f"refresh-history {full} from {local} remove={remove_files}"]
    def step(label, argv):
        code, out = _run(argv, local)
        log.append(f"{label} exit={code}\n{out}".rstrip())
        return code

    facts, lines = _repo_state(local)
    log.extend(lines)
    if facts["branch"] != "main":
        return False, 3, ("repo-refresh-history refused: branch is "
                          f"{facts['branch']!r}, need main (detached or "
                          "other branch)\n" + "\n".join(log))
    if facts["in_progress"]:
        return False, 3, ("repo-refresh-history refused: in progress "
                          f"{facts['in_progress']}\n" + "\n".join(log))
    if facts["staged"]:
        return False, 3, ("repo-refresh-history refused: pre-staged "
                          f"index {facts['staged']}\n" + "\n".join(log))
    if facts["remote"] != expected_remote:
        return False, 3, ("repo-refresh-history refused: origin is "
                          f"{facts['remote']!r}\n" + "\n".join(log))
    missing = [rel for rel in remove_files
               if rel not in facts["tracked"] and not (local / rel).exists()]
    if missing:
        return False, 3, ("repo-refresh-history refused: remove files "
                          f"neither tracked nor on disk {missing}\n"
                          + "\n".join(log))
    if step("fetch", [GIT, "fetch", "origin", "main"]):
        return False, 4, "\n".join(log)
    code, remote_head = _run([GIT, "rev-parse", "origin/main"], local)
    remote_head = remote_head.strip()
    log.append(f"origin/main {remote_head}")
    if code != 0 or not remote_head:
        return False, 4, "\n".join(log)
    if facts["head"] != remote_head:
        return False, 3, ("repo-refresh-history refused: local head "
                          f"{facts['head']} != origin/main {remote_head}; "
                          "unpushed or diverged history would be lost\n"
                          + "\n".join(log))
    code, listed = _run([GIT, "ls-files", "-co", "--exclude-standard"], local)
    candidates = [ln for ln in listed.splitlines()
                  if ln not in remove_files]
    secrets = [rel for rel in candidates if SECRET_RE.search(rel)]
    if code != 0 or secrets:
        return False, 3, ("repo-refresh-history refused: secret-shaped "
                          f"{secrets}\n" + "\n".join(log))

    tmp_branch = "refresh-history-tmp"
    code, existing = _run([GIT, "branch", "--list", tmp_branch], local)
    if existing.strip():
        return False, 3, (f"repo-refresh-history refused: {tmp_branch} "
                          "already exists\n" + "\n".join(log))
    if step("orphan", [GIT, "checkout", "--orphan", tmp_branch]):
        return False, 4, "\n".join(log)
    if step("clear-index", [GIT, "read-tree", "--empty"]):
        return False, 4, "on orphan branch, index clear failed\n" + "\n".join(log)
    for rel in remove_files:
        target = local / rel
        if target.exists():
            target.unlink()
            log.append(f"removed {rel}")
    if step("add", [GIT, "add", "-A"]):
        return False, 4, "on orphan branch, add failed\n" + "\n".join(log)
    code, staged = _run([GIT, "diff", "--cached", "--name-only"], local)
    staged_set = set(staged.splitlines())
    survivors = [rel for rel in remove_files if rel in staged_set]
    if code != 0 or not staged_set or survivors:
        return False, 4, ("repo-refresh-history failed: staged tree "
                          f"survivors={survivors} count={len(staged_set)}\n"
                          + "\n".join(log))
    log.append(f"staged {len(staged_set)} files, remove files absent")
    commit_argv = [GIT, "commit", "-m", subject.strip()]
    for field in ("body", "trailer"):
        if args.get(field):
            commit_argv += ["-m", args[field].strip()]
    if step("commit", commit_argv):
        return False, 4, "on orphan branch, commit failed\n" + "\n".join(log)
    code, new_head = _run([GIT, "rev-parse", "HEAD"], local)
    new_head = new_head.strip()
    log.append(f"new root head {new_head}")
    if step("branch-main", [GIT, "branch", "-f", "main", new_head]):
        return False, 4, "\n".join(log)
    if step("checkout-main", [GIT, "checkout", "main"]):
        return False, 4, "\n".join(log)
    if step("delete-tmp", [GIT, "branch", "-D", tmp_branch]):
        return False, 4, "\n".join(log)
    if step("push", [GIT, "push",
                     f"--force-with-lease=main:{remote_head}",
                     "origin", "main"]):
        return False, 4, ("local history refreshed, force push failed; "
                          "remote unchanged\n" + "\n".join(log))
    code, ls_remote = _run([GIT, "ls-remote", "origin", "main"], local)
    remote_after = ls_remote.split()[0] if ls_remote.split() else ""
    code2, tree = _run([GIT, "ls-tree", "-r", "--name-only", "HEAD"], local)
    tree_set = set(tree.splitlines())
    code3, log_out = _run([GIT, "log", "--oneline"], local)
    code4, status = _run([GIT, "status", "--porcelain"], local)
    vcode, vout = _gh([GH, "repo", "view", full, "--json",
                       "nameWithOwner,url,visibility"])
    log.append(f"remote_after {remote_after} tree_count={len(tree_set)} "
               f"readme={'README.md' in tree_set} "
               f"remove_absent={not any(r in tree_set for r in remove_files)}")
    log.append(f"log:\n{log_out}")
    log.append(f"status_clean={not status.strip()} verify exit={vcode}\n{vout}")
    ok = (remote_after == new_head and "README.md" in tree_set
          and not any(r in tree_set for r in remove_files)
          and len(log_out.strip().splitlines()) == 1
          and not status.strip() and vcode == 0)
    return ok, 0 if ok else 4, "\n".join(log)

def _run_bytes(argv, local, inp=None, env_extra=None):
    env = {**os.environ, "NO_COLOR": "1", "FORCE_COLOR": "0"}
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(argv, cwd=local, shell=False, input=inp,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300, env=env)
    return proc.returncode, proc.stdout, proc.stderr


def _scan_token(local, token, ref="main"):
    """Commits reachable from ref whose message or tree contains token."""
    code, out, _ = _run_bytes([GIT, "rev-list", ref], local)
    if code != 0:
        return None, []
    commits = out.decode().split()
    blob_cache = {}
    hits = []
    for commit in commits:
        code, raw, _ = _run_bytes([GIT, "cat-file", "commit", commit], local)
        if code != 0:
            return None, []
        if token in raw:
            hits.append(commit)
            continue
        code, listing, _ = _run_bytes(
            [GIT, "ls-tree", "-r", "-z", commit], local)
        if code != 0:
            return None, []
        found = False
        for entry in listing.split(b"\0"):
            if not entry:
                continue
            meta = entry.split(b"\t", 1)[0].split()
            if len(meta) != 3 or meta[1] != b"blob":
                continue
            blob = meta[2].decode()
            if blob not in blob_cache:
                c, content, _ = _run_bytes(
                    [GIT, "cat-file", "blob", blob], local)
                blob_cache[blob] = content if c == 0 else b""
            if token in blob_cache[blob]:
                found = True
                break
        if found:
            hits.append(commit)
    return commits, hits


def repo_scrub_history(args):
    """Gated scrub of a credential-shaped code from the head commit only.

    The code is extracted from HEAD:<file> inside the runner and
    never logged. The working-tree <file> is the cleaned
    replacement and must be the only change. Refuses when the code
    appears in any commit other than HEAD, so earlier history and
    every commit message stay untouched. Rewrites HEAD preserving
    parent, author, committer, and message; force-pushes with
    lease pinned to the fetched remote head; verifies the code is
    absent from every reachable commit and tree after the push.
    """
    try:
        name, local, expected_remote = _pinned_repo(
            args, "repo-scrub-history",
            {"name", "local_path", "branch", "remote_url", "file",
             "expected_head", "confirm"})
        if args.get("confirm") != f"repo-scrub-history {name}":
            raise ValueError(
                f"confirm must equal 'repo-scrub-history {name}'")
        rel = _safe_rel_list([args.get("file")], "file")[0]
        if SECRET_RE.search(rel):
            raise ValueError("refused secret-shaped file")
        expected_head = args.get("expected_head")
        if not isinstance(expected_head, str) or not re.fullmatch(
                r"[0-9a-f]{40}", expected_head):
            raise ValueError("expected_head must be a full commit hash")
    except ValueError as exc:
        return False, 2, f"repo-scrub-history refused: {exc}"

    full = f"{OWNER}/{name}"
    code, out = _gh([GH, "repo", "view", full, "--json",
                     "nameWithOwner,url,visibility"])
    if code != 0:
        return False, code, f"repo-scrub-history refused: {full} not verified\n{out}"
    if not (local / ".git").exists():
        return False, 3, f"repo-scrub-history refused: {local} is not a git repo"

    log = [f"scrub-history {full} file={rel} expected_head={expected_head}"]
    facts, lines = _repo_state(local)
    log.extend(lines)
    if facts["branch"] != "main":
        return False, 3, ("repo-scrub-history refused: branch is "
                          f"{facts['branch']!r}, need main\n" + "\n".join(log))
    if facts["in_progress"]:
        return False, 3, ("repo-scrub-history refused: in progress "
                          f"{facts['in_progress']}\n" + "\n".join(log))
    if facts["staged"]:
        return False, 3, ("repo-scrub-history refused: pre-staged "
                          f"index {facts['staged']}\n" + "\n".join(log))
    if facts["remote"] != expected_remote:
        return False, 3, ("repo-scrub-history refused: origin is "
                          f"{facts['remote']!r}\n" + "\n".join(log))
    if facts["head"] != expected_head:
        return False, 3, ("repo-scrub-history refused: head "
                          f"{facts['head']} != expected {expected_head}\n"
                          + "\n".join(log))
    changed = []
    for line in facts["status"].splitlines():
        rest = line[3:] if len(line) > 2 and line[2] == " " else line[2:]
        changed.append(rest.split(" -> ")[-1].strip().strip('"'))
    if changed != [rel]:
        return False, 3, ("repo-scrub-history refused: changed files "
                          f"{changed} != [{rel}]\n" + "\n".join(log))

    def step(label, argv, inp=None, env_extra=None):
        c, o, e = _run_bytes(argv, local, inp=inp, env_extra=env_extra)
        log.append(f"{label} exit={c}")
        return c, o, e

    if step("fetch", [GIT, "fetch", "origin", "main"])[0]:
        return False, 4, "\n".join(log)
    c, remote_head_b, _ = step("origin-main", [GIT, "rev-parse", "origin/main"])
    remote_head = remote_head_b.decode().strip()
    if c != 0 or remote_head != expected_head:
        return False, 3, ("repo-scrub-history refused: origin/main "
                          f"{remote_head} != expected {expected_head}\n"
                          + "\n".join(log))
    c, refs_b, _ = step("ls-remote", [GIT, "ls-remote", "origin"])
    refs = [ln.split()[1] for ln in refs_b.decode().splitlines() if ln.split()]
    extra_refs = [r for r in refs if r not in ("HEAD", "refs/heads/main")]
    if c != 0 or extra_refs:
        return False, 3, ("repo-scrub-history refused: extra remote refs "
                          f"{extra_refs}\n" + "\n".join(log))
    log.append(f"remote_refs={refs}")

    c, head_file, _ = step("head-file", [GIT, "show", f"HEAD:{rel}"])
    if c != 0:
        return False, 4, "\n".join(log)
    match = re.search(rb"(?:credential|access|invite|secret) code `([A-Za-z0-9]{4,32})`", head_file)
    if not match:
        return False, 3, ("repo-scrub-history refused: no credential-shaped code "
                          "found in head file\n" + "\n".join(log))
    token = match.group(1)
    replacement = (local / rel).read_bytes()
    if token in replacement:
        return False, 3, ("repo-scrub-history refused: replacement still "
                          "contains the code\n" + "\n".join(log))
    if replacement == head_file:
        return False, 3, ("repo-scrub-history refused: replacement "
                          "identical to head file\n" + "\n".join(log))

    commits, hits = _scan_token(local, token)
    if commits is None:
        return False, 4, "scan failed\n" + "\n".join(log)
    log.append(f"commits_scanned={len(commits)} code_commits={len(hits)}")
    if hits != [expected_head]:
        return False, 3, ("repo-scrub-history refused: code commits are "
                          f"not head-only ({len(hits)} hits)\n"
                          + "\n".join(log))

    c, raw_commit, _ = step("cat-head", [GIT, "cat-file", "commit", "HEAD"])
    if c != 0:
        return False, 4, "\n".join(log)
    headers, _, message = raw_commit.partition(b"\n\n")
    ident = {}
    parents = []
    for line in headers.decode().splitlines():
        if line.startswith("parent "):
            parents.append(line[7:])
        elif line.startswith("author ") or line.startswith("committer "):
            role, rest = line.split(" ", 1)
            m = re.match(r"^(.*) <(.*)> (\d+ [+-]\d{4})$", rest)
            if not m:
                return False, 4, "identity parse failed\n" + "\n".join(log)
            ident[role] = m.groups()
    if len(parents) > 1 or "author" not in ident or "committer" not in ident:
        return False, 3, ("repo-scrub-history refused: head shape "
                          f"parents={len(parents)}\n" + "\n".join(log))
    log.append(f"parents={len(parents)} message_bytes={len(message)}")

    index_file = str(local / ".git" / "scrub-index.tmp")
    env = {"GIT_INDEX_FILE": index_file}
    try:
        if step("read-tree", [GIT, "read-tree", "HEAD"], env_extra=env)[0]:
            return False, 4, "\n".join(log)
        c, blob_b, _ = step("hash-replacement",
                            [GIT, "hash-object", "-w", "--stdin"],
                            inp=replacement)
        if c != 0:
            return False, 4, "\n".join(log)
        blob = blob_b.decode().strip()
        c, mode_b, _ = step("file-mode",
                            [GIT, "ls-tree", "HEAD", "--", rel])
        mode = mode_b.decode().split()[0] if mode_b.decode().split() else "100644"
        if step("update-index",
                [GIT, "update-index", "--cacheinfo", f"{mode},{blob},{rel}"],
                env_extra=env)[0]:
            return False, 4, "\n".join(log)
        c, tree_b, _ = step("write-tree", [GIT, "write-tree"], env_extra=env)
        if c != 0:
            return False, 4, "\n".join(log)
        tree = tree_b.decode().strip()
    finally:
        Path(index_file).unlink(missing_ok=True)

    commit_env = {
        "GIT_AUTHOR_NAME": ident["author"][0],
        "GIT_AUTHOR_EMAIL": ident["author"][1],
        "GIT_AUTHOR_DATE": ident["author"][2],
        "GIT_COMMITTER_NAME": ident["committer"][0],
        "GIT_COMMITTER_EMAIL": ident["committer"][1],
        "GIT_COMMITTER_DATE": ident["committer"][2],
    }
    argv = [GIT, "commit-tree", tree]
    for parent in parents:
        argv += ["-p", parent]
    c, new_b, _ = step("commit-tree", argv, inp=message, env_extra=commit_env)
    if c != 0:
        return False, 4, "\n".join(log)
    new_head = new_b.decode().strip()
    log.append(f"new_head {new_head}")

    commits2, hits2 = _scan_token(local, token, ref=new_head)
    log.append(f"new_commits_scanned={len(commits2 or [])} "
               f"new_code_commits={len(hits2)}")
    if commits2 is None or hits2 or len(commits2) != len(commits):
        return False, 4, ("repo-scrub-history failed: new history scan "
                          "not clean; main untouched\n" + "\n".join(log))
    c, subjects_b, _ = step("new-log", [GIT, "log", "--format=%s", new_head])
    log.append("subjects:\n" + subjects_b.decode().rstrip())

    if step("update-ref",
            [GIT, "update-ref", "refs/heads/main", new_head,
             expected_head])[0]:
        return False, 4, "\n".join(log)
    if step("reset-index", [GIT, "reset", "-q", "--mixed", new_head])[0]:
        return False, 4, "main moved, index reset failed\n" + "\n".join(log)
    if step("push", [GIT, "push",
                     f"--force-with-lease=main:{remote_head}",
                     "origin", "main"])[0]:
        return False, 4, ("local history scrubbed, force push failed; "
                          "remote unchanged\n" + "\n".join(log))
    c, ls_b, _ = step("ls-remote-after", [GIT, "ls-remote", "origin", "main"])
    remote_after = ls_b.decode().split()[0] if ls_b.decode().split() else ""
    c2, status_b, _ = step("status-after", [GIT, "status", "--porcelain"])
    c3, tree_b2, _ = step("tree-after",
                          [GIT, "ls-tree", "-r", "--name-only", "HEAD"])
    tree_count = len(tree_b2.decode().splitlines())
    vcode, vout = _gh([GH, "repo", "view", full, "--json",
                       "nameWithOwner,url,visibility"])
    commits3, hits3 = _scan_token(local, token)
    log.append(f"remote_after {remote_after} tree_count={tree_count} "
               f"status_clean={not status_b.decode().strip()} "
               f"final_code_commits={len(hits3)} verify exit={vcode}\n{vout}")
    ok = (remote_after == new_head and not status_b.decode().strip()
          and not hits3 and vcode == 0 and c == 0 and c2 == 0 and c3 == 0)
    return ok, 0 if ok else 4, "\n".join(log)


def repo_commit(args):
    """Gated commit+push of exact files in an established pinned repo.

    One approval covers exact files, subject/body/trailer, and plain
    push. Refuses non-main, in-progress operations, pre-staged index,
    non-pinned remote, local head differing from origin/main, secret
    names, missing files, and any working-tree change beyond the
    approved files. No force, ever.
    """
    try:
        name, local, expected_remote = _pinned_repo(
            args, "repo-commit",
            {"name", "local_path", "branch", "remote_url",
             "files", "subject", "body", "trailer", "confirm"})
        if args.get("confirm") != f"repo-commit {name}":
            raise ValueError(f"confirm must equal 'repo-commit {name}'")
        files = _safe_rel_list(args.get("files"), "files")
        for rel in files:
            if SECRET_RE.search(rel):
                raise ValueError(f"refused secret-shaped file: {rel!r}")
        subject = args.get("subject")
        if not isinstance(subject, str) or not subject.strip() or "\n" in subject:
            raise ValueError("subject must be one non-empty line")
        for field in ("body", "trailer"):
            value = args.get(field)
            if value is not None and (not isinstance(value, str)
                                      or not value.strip()):
                raise ValueError(f"{field} must be a non-empty string")
    except ValueError as exc:
        return False, 2, f"repo-commit refused: {exc}"

    full = f"{OWNER}/{name}"
    code, out = _gh([GH, "repo", "view", full, "--json",
                     "nameWithOwner,url,visibility"])
    if code != 0:
        return False, code, f"repo-commit refused: {full} not verified\n{out}"
    if not (local / ".git").exists():
        return False, 3, f"repo-commit refused: {local} is not a git repo"
    missing = [rel for rel in files if not (local / rel).is_file()]
    if missing:
        return False, 3, f"repo-commit refused: missing files {missing}"

    log = [f"commit {full} from {local} files={files}"]
    def step(label, argv):
        code, out = _run(argv, local)
        log.append(f"{label} exit={code}\n{out}".rstrip())
        return code

    facts, lines = _repo_state(local)
    log.extend(lines)
    if facts["branch"] != "main":
        return False, 3, (f"repo-commit refused: branch is "
                          f"{facts['branch']!r}, need main\n" + "\n".join(log))
    if facts["in_progress"]:
        return False, 3, (f"repo-commit refused: in progress "
                          f"{facts['in_progress']}\n" + "\n".join(log))
    if facts["staged"]:
        return False, 3, (f"repo-commit refused: pre-staged index "
                          f"{facts['staged']}\n" + "\n".join(log))
    if facts["remote"] != expected_remote:
        return False, 3, (f"repo-commit refused: origin is "
                          f"{facts['remote']!r}\n" + "\n".join(log))
    changed = set()
    for line in facts["status"].splitlines():
        # Porcelain v1 is XY + space + path, but the status text was
        # stripped, so a leading-space X column (" M file") arrives
        # as "M file". Accept both shapes.
        rest = line[3:] if len(line) > 2 and line[2] == " " else line[2:]
        path = rest.split(" -> ")[-1].strip().strip('"')
        changed.add(path)
    extra = sorted(changed - set(files))
    if extra:
        return False, 3, (f"repo-commit refused: changes beyond approved "
                          f"files {extra}\n" + "\n".join(log))
    if not changed:
        return False, 3, ("repo-commit refused: approved files unchanged\n"
                          + "\n".join(log))
    if step("fetch", [GIT, "fetch", "origin", "main"]):
        return False, 4, "\n".join(log)
    code, remote_head = _run([GIT, "rev-parse", "origin/main"], local)
    remote_head = remote_head.strip()
    if code != 0 or facts["head"] != remote_head:
        return False, 3, (f"repo-commit refused: local head {facts['head']} "
                          f"!= origin/main {remote_head}\n" + "\n".join(log))
    if step("add", [GIT, "add", "--", *files]):
        return False, 4, "\n".join(log)
    code, staged = _run([GIT, "diff", "--cached", "--name-only"], local)
    staged_set = set(staged.splitlines())
    if code != 0 or staged_set != set(files):
        return False, 4, (f"repo-commit failed: staged {sorted(staged_set)} "
                          f"!= approved {sorted(files)}\n" + "\n".join(log))
    commit_argv = [GIT, "commit", "-m", subject.strip()]
    for field in ("body", "trailer"):
        if args.get(field):
            commit_argv += ["-m", args[field].strip()]
    if step("commit", commit_argv):
        return False, 4, "\n".join(log)
    if step("push", [GIT, "push", "origin", "main"]):
        return False, 4, "committed locally, push failed\n" + "\n".join(log)
    code, head = _run([GIT, "rev-parse", "HEAD"], local)
    head = head.strip()
    code2, ls_remote = _run([GIT, "ls-remote", "origin", "main"], local)
    remote_after = ls_remote.split()[0] if ls_remote.split() else ""
    code3, status = _run([GIT, "status", "--porcelain"], local)
    code4, tree = _run([GIT, "ls-tree", "-r", "--name-only", "HEAD"], local)
    tree_set = set(tree.splitlines())
    vcode, vout = _gh([GH, "repo", "view", full, "--json",
                       "nameWithOwner,url,visibility"])
    log.append(f"head {head} remote_after {remote_after} "
               f"tree_count={len(tree_set)} status_clean={not status.strip()} "
               f"verify exit={vcode}\n{vout}")
    ok = (head == remote_after and not status.strip() and vcode == 0
          and set(files) <= tree_set)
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
    "repo-status": repo_status,
    "repo-refresh-history": repo_refresh_history,
    "repo-commit": repo_commit,
    "repo-scrub-history": repo_scrub_history,
}

if __name__ == "__main__":
    sys.exit(runner_core.main(
        label="gh-runner",
        mailbox_name="gh",
        verbs=VERBS,
        functions=FUNCTIONS,
        required_tools=["gh"],
    ))
