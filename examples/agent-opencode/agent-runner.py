#!/usr/bin/env python3
"""Agent worker example: fixed-verb CLI agent runs (OpenCode and agy).

This is an optional example worker, not part of the core. One
worker delegates work to a local command-line agent through fixed
verbs: opencode-models and agy-models list models, opencode-run
and agy-run run one prompt file. The agy run is plan mode only. A job names a prompt file under an allowlisted root, a
workdir from the allowlist, a model matching the validated
pattern, and a timeout under the cap. The job never carries a
command line or inline prompt text. Commands run as argv lists
with shell=False. Unknown verb, unknown job keys, unknown
argument keys, malformed job, or invalid arguments halt the
worker (fail closed). A failed agent run is information: result
written, loop continues. A timeout halts, matching the family
runner contract, and stops the whole process group.

Allowlists come from a configuration file, never from code. Copy
agent.example.json to agent.json beside this script and edit the
paths. With no configuration file the worker refuses to start.

Mailbox: mailbox/ beside this script (jobs/, status.json,
audit.log, STOP). Started and monitored by the conductor, or by
hand for a first proof.

The delegated agent's self-report is never evidence. Verify its
work through repo runners and file reads.

Platform differences live in platform_adapter.py beside this
script. Native Windows support does not exist yet; the worker
refuses to start on Windows. See docs/contributing-windows.md in
the mailbox-runners repository.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import platform_adapter

SCRIPT_DIR = Path(__file__).resolve().parent
MAILBOX = SCRIPT_DIR / "mailbox"
JOBS_DIR = MAILBOX / "jobs"
STATUS_FILE = MAILBOX / "status.json"
STOP_FILE = MAILBOX / "STOP"
AUDIT_FILE = MAILBOX / "audit.log"
LABEL = "agent-runner"
POLL_SECONDS = 0.5
REQUEST_RE = re.compile(r"^(\d{3,})\.request\.json$")
MODEL_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._:-]+$")
AGY_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._()/-]{0,80}$")
AGY_EFFORTS = {"low", "medium", "high", "xhigh"}
# Set by configure() from the owner's configuration file. Empty
# until configured, and validation refuses every job while empty:
# an unconfigured worker grants no authority at all.
WORKDIR_ALLOWLIST: list[Path] = []
PROMPT_ROOTS: list[Path] = []
CONFIG_KEYS = {"workdir_allowlist", "prompt_roots"}
TIMEOUT_DEFAULT = 600
TIMEOUT_CAP = 1800
PROMPT_MAX_BYTES = 200_000
OUTPUT_MAX_CHARS = 200_000


def load_config(path: Path) -> dict:
    """Read and validate the owner configuration file."""
    if not path.is_file():
        raise ValueError(
            f"configuration file missing: {path}. Copy "
            f"agent.example.json to agent.json beside this script "
            f"and edit the allowlisted paths.")
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"configuration malformed JSON: {exc}")
    if not isinstance(config, dict):
        raise ValueError("configuration must be a JSON object")
    unknown = set(config) - CONFIG_KEYS
    if unknown:
        raise ValueError(f"unknown configuration keys: {sorted(unknown)}")
    return config


def _path_list(config: dict, key: str, *, required: bool) -> list[Path]:
    raw = config.get(key)
    if raw is None:
        if required:
            raise ValueError(f"configuration needs {key}")
        return []
    if (not isinstance(raw, list) or not raw
            or not all(isinstance(item, str) and item for item in raw)):
        raise ValueError(
            f"configuration {key} must be a non-empty list of paths")
    return [Path(item).expanduser().resolve() for item in raw]


def configure(config: dict) -> None:
    """Install allowlists from a validated configuration dict."""
    global WORKDIR_ALLOWLIST, PROMPT_ROOTS
    unknown = set(config) - CONFIG_KEYS
    if unknown:
        raise ValueError(f"unknown configuration keys: {sorted(unknown)}")
    WORKDIR_ALLOWLIST = _path_list(config, "workdir_allowlist",
                                   required=True)
    prompt_roots = _path_list(config, "prompt_roots", required=False)
    PROMPT_ROOTS = prompt_roots or (WORKDIR_ALLOWLIST
                                    + [SCRIPT_DIR / "prompts"])


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def write_status(state, current_job, detail=""):
    payload = {"runner": LABEL, "state": state,
               "current_job": current_job, "updated_at": now_iso(),
               "pid": os.getpid(), "detail": detail}
    tmp = STATUS_FILE.with_name(STATUS_FILE.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, STATUS_FILE)


def audit(line):
    with AUDIT_FILE.open("a", encoding="utf-8") as handle:
        handle.write(f"{now_iso()} {line}\n")


def write_result(job_id, payload):
    target = JOBS_DIR / f"{job_id}.result.json"
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)


def summarize(output, lines=12):
    tail = [ln.rstrip() for ln in output.splitlines() if ln.strip()]
    return "\n".join(ln[:200] for ln in tail[-lines:])


def halt(job_id, verb, reason):
    print(f"{LABEL}: HALT: {reason}", flush=True)
    audit(f"HALT job={job_id or '-'} verb={verb or '-'} reason={reason}")
    if job_id is not None:
        write_result(job_id, {
            "id": job_id, "verb": verb, "ok": False, "exit_code": None,
            "error": f"runner halted: {reason}", "started_at": now_iso(),
            "finished_at": now_iso(), "duration_s": 0, "summary": "",
            "log": None})
    write_status("halted", None, reason)
    return 2


def under(path: Path, roots) -> bool:
    return any(path == root or root in path.parents for root in roots)


def validate_opencode_run(args: dict):
    if not WORKDIR_ALLOWLIST:
        raise ValueError(
            "worker not configured: no workdir allowlist. Copy "
            "agent.example.json to agent.json and edit the paths.")
    unknown = set(args) - {"prompt_path", "workdir", "model", "timeout"}
    if unknown:
        raise ValueError(f"unknown args: {sorted(unknown)}")
    prompt_raw = args.get("prompt_path")
    if not isinstance(prompt_raw, str) or not prompt_raw:
        raise ValueError("needs args.prompt_path")
    prompt_path = Path(prompt_raw).expanduser().resolve()
    if not under(prompt_path, [r.resolve() for r in PROMPT_ROOTS]):
        raise ValueError("prompt_path outside allowlisted roots")
    if not prompt_path.is_file():
        raise ValueError("prompt_path is not a file")
    if prompt_path.stat().st_size > PROMPT_MAX_BYTES:
        raise ValueError("prompt file too large")
    workdir_raw = args.get("workdir")
    if not isinstance(workdir_raw, str) or not workdir_raw:
        raise ValueError("needs args.workdir")
    workdir = Path(workdir_raw).expanduser().resolve()
    if not under(workdir, [r.resolve() for r in WORKDIR_ALLOWLIST]):
        raise ValueError("workdir outside allowlist")
    if not workdir.is_dir():
        raise ValueError("workdir is not a directory")
    model = args.get("model")
    if not isinstance(model, str) or not MODEL_RE.match(model):
        raise ValueError("model must match provider/model pattern")
    timeout = args.get("timeout", TIMEOUT_DEFAULT)
    if not isinstance(timeout, int) or isinstance(timeout, bool):
        raise ValueError("timeout must be an integer")
    if timeout < 10 or timeout > TIMEOUT_CAP:
        raise ValueError(f"timeout must be 10..{TIMEOUT_CAP}")
    return prompt_path, workdir, model, timeout


def opencode_argv(opencode, model, workdir, prompt):
    # --dir is explicit: opencode resolves its project directory
    # from the flag, not reliably from the process cwd alone.
    # Without the flag, relative reads can resolve under whatever
    # directory the supervisor chain was launched from.
    return [opencode, "run", "--dir", str(workdir), "-m", model, prompt]


def opencode_env(workdir):
    # PWD must match cwd: an inherited stale PWD (the directory
    # the supervisor chain was launched from) outranks getcwd in
    # some runtimes and sends relative paths to the wrong folder.
    return {**os.environ, "NO_COLOR": "1", "FORCE_COLOR": "0",
            "PWD": str(workdir)}


def run_opencode(args: dict):
    prompt_path, workdir, model, timeout = validate_opencode_run(args)
    prompt = prompt_path.read_text(encoding="utf-8")
    opencode = shutil.which("opencode")
    if not opencode:
        return False, 127, "opencode not found on PATH"
    argv = opencode_argv(opencode, model, workdir, prompt)
    code, output, timed_out = platform_adapter.run_command(
        argv, cwd=workdir, timeout=timeout, env=opencode_env(workdir))
    if timed_out:
        header = (f"opencode-run model={model} workdir={workdir} "
                  f"prompt={prompt_path} TIMEOUT after {timeout}s\n")
        return False, None, header + output[-OUTPUT_MAX_CHARS:]
    header = (f"opencode-run model={model} workdir={workdir} "
              f"prompt={prompt_path} exit={code}\n")
    return code == 0, code, header + output[-OUTPUT_MAX_CHARS:]


def run_models(args: dict):
    if args:
        raise ValueError("opencode-models takes no args")
    opencode = shutil.which("opencode")
    if not opencode:
        return False, 127, "opencode not found on PATH"
    code, output, timed_out = platform_adapter.run_command(
        [opencode, "models"], timeout=120,
        env={**os.environ, "NO_COLOR": "1", "FORCE_COLOR": "0"})
    if timed_out:
        return False, None, output[-OUTPUT_MAX_CHARS:]
    return code == 0, code, output[-OUTPUT_MAX_CHARS:]



def validate_agy_run(args: dict):
    if not WORKDIR_ALLOWLIST:
        raise ValueError(
            "worker not configured: no workdir allowlist. Copy "
            "agent.example.json to agent.json and edit the paths.")
    unknown = set(args) - {"prompt_path", "workdir", "model",
                           "effort", "timeout"}
    if unknown:
        raise ValueError(f"unknown args: {sorted(unknown)}")
    prompt_raw = args.get("prompt_path")
    if not isinstance(prompt_raw, str) or not prompt_raw:
        raise ValueError("needs args.prompt_path")
    prompt_path = Path(prompt_raw).expanduser().resolve()
    if not under(prompt_path, [r.resolve() for r in PROMPT_ROOTS]):
        raise ValueError("prompt_path outside allowlisted roots")
    if not prompt_path.is_file():
        raise ValueError("prompt_path is not a file")
    if prompt_path.stat().st_size > PROMPT_MAX_BYTES:
        raise ValueError("prompt file too large")
    workdir_raw = args.get("workdir")
    if not isinstance(workdir_raw, str) or not workdir_raw:
        raise ValueError("needs args.workdir")
    workdir = Path(workdir_raw).expanduser().resolve()
    if not under(workdir, [r.resolve() for r in WORKDIR_ALLOWLIST]):
        raise ValueError("workdir outside allowlist")
    if not workdir.is_dir():
        raise ValueError("workdir is not a directory")
    model = args.get("model")
    if not isinstance(model, str) or not AGY_MODEL_RE.match(model):
        raise ValueError("model must match agy model pattern")
    effort = args.get("effort", "medium")
    if effort not in AGY_EFFORTS:
        raise ValueError("effort must be low, medium, high, or xhigh")
    timeout = args.get("timeout", TIMEOUT_DEFAULT)
    if not isinstance(timeout, int) or isinstance(timeout, bool):
        raise ValueError("timeout must be an integer")
    if timeout < 10 or timeout > TIMEOUT_CAP:
        raise ValueError(f"timeout must be 10..{TIMEOUT_CAP}")
    return prompt_path, workdir, model, effort, timeout


def agy_argv(agy, model, effort, workdir, timeout, prompt):
    # Plan mode only: the delegated agent reads and proposes, and
    # the workdir is added explicitly, never inherited.
    return [agy, "--model", model, "--effort", effort,
            "--mode", "plan", "--add-dir", str(workdir),
            "--print-timeout", f"{timeout}s", "-p", prompt]


def find_agy():
    return shutil.which("agy") or (
        str(Path.home() / ".local/bin/agy")
        if (Path.home() / ".local/bin/agy").is_file() else None)


def run_agy(args: dict):
    prompt_path, workdir, model, effort, timeout = \
        validate_agy_run(args)
    prompt = prompt_path.read_text(encoding="utf-8")
    agy = find_agy()
    if not agy:
        return False, 127, "agy not found on PATH"
    argv = agy_argv(agy, model, effort, workdir, timeout, prompt)
    code, output, timed_out = platform_adapter.run_command(
        argv, cwd=workdir, timeout=timeout + 60,
        env=opencode_env(workdir))
    if timed_out:
        header = (f"agy-run model={model} effort={effort} "
                  f"workdir={workdir} prompt={prompt_path} "
                  f"TIMEOUT after {timeout}s\n")
        return False, None, header + output[-OUTPUT_MAX_CHARS:]
    header = (f"agy-run model={model} effort={effort} "
              f"workdir={workdir} prompt={prompt_path} "
              f"exit={code}\n")
    return code == 0, code, header + output[-OUTPUT_MAX_CHARS:]


def run_agy_models(args: dict):
    if args:
        raise ValueError("agy-models takes no args")
    agy = find_agy()
    if not agy:
        return False, 127, "agy not found on PATH"
    code, output, timed_out = platform_adapter.run_command(
        [agy, "models"], timeout=120,
        env={**os.environ, "NO_COLOR": "1", "FORCE_COLOR": "0"})
    if timed_out:
        return False, None, output[-OUTPUT_MAX_CHARS:]
    return code == 0, code, output[-OUTPUT_MAX_CHARS:]


FUNCTIONS = {"opencode-run": run_opencode,
             "opencode-models": run_models,
             "agy-run": run_agy, "agy-models": run_agy_models}


def run_job(job_id, request_path):
    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return halt(job_id, None, f"malformed request JSON: {exc}")
    if not isinstance(request, dict):
        return halt(job_id, None, "request is not a JSON object")
    unknown = set(request) - {"verb", "args"}
    if unknown:
        return halt(job_id, None,
                    f"unknown job keys: {sorted(unknown)}")
    verb = request.get("verb")
    args = request.get("args", {})
    if verb not in FUNCTIONS:
        return halt(job_id, verb if isinstance(verb, str) else None,
                    f"unknown verb: {verb!r}")
    if not isinstance(args, dict):
        return halt(job_id, verb, "args must be an object")
    # Validate before running so invalid args halt, per contract.
    try:
        if verb == "opencode-run":
            validate_opencode_run(args)
        elif verb == "agy-run":
            validate_agy_run(args)
        elif args:
            raise ValueError(f"{verb} takes no args")
    except ValueError as exc:
        return halt(job_id, verb, f"invalid arguments: {exc}")
    print(f"{LABEL}: job {job_id} {verb} started", flush=True)
    write_status("running", job_id, verb)
    started_at = now_iso()
    started = time.monotonic()
    ok, exit_code, output = FUNCTIONS[verb](args)
    duration = round(time.monotonic() - started, 1)
    output = output[-OUTPUT_MAX_CHARS:]
    log_name = f"{job_id}.log"
    (JOBS_DIR / log_name).write_text(output, encoding="utf-8")
    timed_out = exit_code is None
    write_result(job_id, {
        "id": job_id, "verb": verb, "ok": bool(ok),
        "exit_code": exit_code,
        "error": "timed out" if timed_out else (
            None if ok else (output.splitlines()[0][:200]
                             if output.strip() else f"{verb} refused")),
        "started_at": started_at, "finished_at": now_iso(),
        "duration_s": duration, "summary": summarize(output),
        "log": log_name})
    audit(f"job={job_id} verb={verb} exit={exit_code} duration={duration}s")
    print(f"{LABEL}: job {job_id} {verb} exit {exit_code} ({duration}s)",
          flush=True)
    if timed_out:
        return halt(job_id, verb, "timeout")
    write_status("idle", None)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="OpenCode agent worker example")
    parser.add_argument(
        "--config", default=str(SCRIPT_DIR / "agent.json"),
        help="configuration path, default agent.json beside "
             "this script")
    args = parser.parse_args()
    try:
        platform_adapter.ensure_supported("agent-runner")
        configure(load_config(Path(args.config).expanduser()))
    except (NotImplementedError, ValueError) as exc:
        print(f"{LABEL}: refusing to start: {exc}", flush=True)
        return 2
    if not shutil.which("opencode") and not find_agy():
        print(f"{LABEL}: neither opencode nor agy found on PATH; refusing to start",
              flush=True)
        return 1
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        prior = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        prior = None
    if isinstance(prior, dict) and prior.get("state") == "running":
        pid = prior.get("pid")
        if isinstance(pid, int) and platform_adapter.pid_alive(pid):
            print(f"{LABEL}: another instance running (pid {pid})",
                  flush=True)
            return 1
    print(f"{LABEL}: mailbox {MAILBOX}", flush=True)
    print(f"{LABEL}: verbs {', '.join(sorted(FUNCTIONS))}", flush=True)
    audit("START")
    write_status("idle", None)
    try:
        while True:
            if STOP_FILE.exists():
                audit("STOP file")
                write_status("stopped", None, "STOP file")
                return 0
            pending = []
            for entry in JOBS_DIR.iterdir():
                match = REQUEST_RE.match(entry.name)
                if match and not (JOBS_DIR / f"{match.group(1)}.result.json").exists():
                    pending.append((int(match.group(1)), match.group(1), entry))
            if not pending:
                time.sleep(POLL_SECONDS)
                continue
            pending.sort()
            outcome = run_job(pending[0][1], pending[0][2])
            if outcome is not None:
                return outcome
    except KeyboardInterrupt:
        write_status("stopped", None, "keyboard interrupt")
        return 0


if __name__ == "__main__":
    sys.exit(main())
