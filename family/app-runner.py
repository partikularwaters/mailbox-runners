#!/usr/bin/env python3
"""App runner: pinned dev lifecycle, route check, clicks, battery.

Generated per repo by the survey process in docs/app-runner.md
of the mailbox-runners repository.
The CONFIG block below is the only adapted part: dev command, port,
environment, route allowlist, and battery gates are pinned from the
survey. A job names verbs and flow ids only; it can never carry a
command, a URL, a selector, or a step.

Verbs:
  dev          action start|stop|status; start/stop confirm-matched
  db-status    local database health preflight (read-only)
  db-start     confirm "db-start"; pinned local stack start only
  route-check  GET every allowlisted route; statuses and log errors
  inventory    validated click inventory summary (read-only)
  clicks       flows: [ids]; confirm "clicks"; deterministic steps
  screenshot   route: allowlisted path; confirm "screenshot"
  battery      confirm "battery"; gates, dev, routes, major flows,
               screenshots, one record. Done means green battery.

Refusals (dev not up, port occupied, red gate, failed flow) are
normal results. Invalid arguments, unknown flow ids, and a broken
inventory halt the runner, fail closed.

Usage: python3 scripts/app-runner.py
Mailbox: dev/agent-runner/app/
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner_core

# CONFIG (adapt per repo from the survey; nothing else changes).
DEV_ARGV: list[str] = []            # e.g. ["npm", "run", "dev", "--", "--port", "3101"]
DEV_PORT: int = 0                   # pinned port, localhost only
DEV_ENV: dict[str, str] = {}        # pinned environment, e.g. sample mode
DEV_READY_PATH: str = "/"
DEV_READY_TIMEOUT: int = 90
ROUTES: list[str] = []              # allowlist, paths only, each starts with /
INVENTORY_PATH: str = "scripts/click-inventory.json"
CLICK_SCRIPT: str = "scripts/click-battery.mjs"
# Playwright module specifier or absolute path. Per-repo install:
# "playwright". Unified install: absolute path to its entry module.
PLAYWRIGHT_MODULE: str = "playwright"
# Static gates for the battery verb, pinned from the same survey as
# ver-runner's table: [name, argv, timeout_seconds].
BATTERY_GATES: list = []
CLICKS_TIMEOUT: int = 600
# Git-ignored KEY=value file inside the repo (e.g. under dev/) whose
# values reach the click script environment only, for fill steps
# naming value_env. Empty: no credentials. Never logged.
CREDENTIALS_FILE: str = ""
# Local database health endpoint, localhost only. Empty: no db verbs.
DB_HEALTH_URL: str = ""
DB_START_ARGV: list[str] = []       # e.g. ["npm", "run", "db:start"]
DB_START_TIMEOUT: int = 300
# When set, dev start refuses unless this env file's URL variable
# points at localhost. Values are read by the runner only, never
# logged; the refusal names the host class, not the value.
ENV_LOCAL_CHECK_FILE: str = ""      # e.g. ".env.local"
ENV_LOCAL_URL_VAR: str = ""         # e.g. "DATABASE_URL"

STEP_KINDS = {"goto", "click", "fill", "expect-text", "expect-url", "screenshot"}


def reports_dir() -> Path:
    path = runner_core.MAILBOX_PARENT / "app" / "reports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def pid_file() -> Path:
    return reports_dir() / "dev.pid"


def log_file() -> Path:
    return reports_dir() / "dev.log"


def require_confirm(args: dict, expected: str) -> None:
    if args.get("confirm") != expected:
        raise ValueError(f"args.confirm must be {expected!r}")


def reject_unknown(args: dict, allowed: set[str]) -> None:
    unknown = set(args) - allowed
    if unknown:
        raise ValueError(f"unknown args: {sorted(unknown)}")


def check_config() -> None:
    if not DEV_ARGV or not DEV_PORT:
        raise ValueError("app-runner CONFIG not adapted: DEV_ARGV and DEV_PORT are unset")
    for route in ROUTES:
        if not route.startswith("/") or "://" in route:
            raise ValueError(f"route allowlist entry is not a path: {route!r}")
    if DB_HEALTH_URL:
        host = urllib.parse.urlparse(DB_HEALTH_URL).hostname
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError("DB_HEALTH_URL must be localhost; remote databases are out of reach")


def dev_pid() -> int | None:
    try:
        value = int(pid_file().read_text(encoding="utf-8").strip())
        os.kill(value, 0)
        return value
    except (OSError, ValueError):
        return None


def http_status(path: str, timeout: int = 10) -> int | None:
    try:
        with urllib.request.urlopen(
            f"http://localhost:{DEV_PORT}{path}", timeout=timeout
        ) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code
    except Exception:
        return None


def port_occupied() -> bool:
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", DEV_PORT)) == 0


def check_env_local() -> str | None:
    """None when the pinned env URL is local or unchecked; else a
    refusal message. Never returns the value itself."""
    if not ENV_LOCAL_CHECK_FILE or not ENV_LOCAL_URL_VAR:
        return None
    path = (runner_core.REPO_ROOT / ENV_LOCAL_CHECK_FILE).resolve()
    if not path.is_relative_to(runner_core.REPO_ROOT.resolve()) or not path.is_file():
        return f"env file {ENV_LOCAL_CHECK_FILE} missing inside repo; refusing dev start"
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line.startswith(ENV_LOCAL_URL_VAR + "="):
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
            host = urllib.parse.urlparse(value).hostname
            if host in ("127.0.0.1", "localhost"):
                return None
            return f"{ENV_LOCAL_URL_VAR} does not point at localhost; refusing dev start against a remote database"
    return f"{ENV_LOCAL_URL_VAR} not found in {ENV_LOCAL_CHECK_FILE}; refusing dev start"


def dev_start() -> tuple[bool, str]:
    """Start the pinned dev server. Returns (ok, message)."""
    refusal = check_env_local()
    if refusal:
        return False, refusal
    if dev_pid() is not None:
        return True, f"dev server already running pid {dev_pid()} port {DEV_PORT}"
    if port_occupied():
        return False, f"port {DEV_PORT} is occupied by a process this runner did not start; refusing"
    log = log_file().open("ab")
    env = {**os.environ, **DEV_ENV, "NO_COLOR": "1", "FORCE_COLOR": "0"}
    process = subprocess.Popen(
        DEV_ARGV, cwd=runner_core.REPO_ROOT, stdout=log,
        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        start_new_session=True, env=env, shell=False,
    )
    log.close()
    pid_file().write_text(str(process.pid), encoding="utf-8")
    deadline = time.monotonic() + DEV_READY_TIMEOUT
    while time.monotonic() < deadline:
        if http_status(DEV_READY_PATH, timeout=5) == 200:
            return True, f"dev server started pid {process.pid} http://127.0.0.1:{DEV_PORT}/"
        if process.poll() is not None:
            tail = log_file().read_text(encoding="utf-8", errors="replace")[-2000:]
            pid_file().unlink(missing_ok=True)
            return False, f"dev server exited {process.returncode}\n{tail}"
        time.sleep(1)
    return False, f"dev server did not answer {DEV_READY_PATH} within {DEV_READY_TIMEOUT}s"


def dev_stop() -> tuple[bool, str]:
    value = dev_pid()
    if value is None:
        pid_file().unlink(missing_ok=True)
        return True, "dev server is not running"
    try:
        os.killpg(value, signal.SIGTERM)
    except OSError:
        pass
    pid_file().unlink(missing_ok=True)
    return True, f"dev server stopped pid {value}"


def verb_dev(args: dict) -> tuple[bool, int, str]:
    reject_unknown(args, {"action", "confirm"})
    check_config()
    action = args.get("action")
    if action not in ("start", "stop", "status"):
        raise ValueError("args.action must be start, stop, or status")
    if action == "status":
        return True, 0, (
            f"pid: {dev_pid()}\nport: {DEV_PORT}\n"
            f"ready path {DEV_READY_PATH}: {http_status(DEV_READY_PATH, timeout=5)}"
        )
    require_confirm(args, f"dev-{action}")
    ok, message = dev_start() if action == "start" else dev_stop()
    return ok, 0 if ok else 1, message


def route_check() -> tuple[bool, dict]:
    results = {}
    for route in ROUTES:
        try:
            with urllib.request.urlopen(
                f"http://localhost:{DEV_PORT}{route}", timeout=20
            ) as response:
                final = urllib.parse.urlparse(response.geturl()).path
                results[route] = {"status": response.status, "final": final}
        except urllib.error.HTTPError as error:
            results[route] = {"status": error.code, "final": route}
        except Exception:
            results[route] = {"status": None, "final": route}
    log = log_file().read_text(encoding="utf-8", errors="replace") if log_file().exists() else ""
    errors = [ln for ln in log.splitlines() if ln.startswith("⨯")][-10:]
    ok = all(entry["status"] == 200 for entry in results.values())
    return ok, {"routes": results, "server_errors": errors}


def verb_route_check(args: dict) -> tuple[bool, int, str]:
    reject_unknown(args, set())
    check_config()
    if dev_pid() is None and not port_occupied():
        return False, 1, "dev server is not running; start it with the dev verb first"
    ok, record = route_check()
    return ok, 0 if ok else 1, json.dumps(record, indent=2)


def load_inventory() -> dict:
    """Read and validate the click inventory. Raises ValueError on any
    schema break: a broken inventory halts, fail closed."""
    path = (runner_core.REPO_ROOT / INVENTORY_PATH).resolve()
    if not path.is_relative_to(runner_core.REPO_ROOT.resolve()):
        raise ValueError("inventory path must stay inside the repo")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"inventory unreadable: {exc}")
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("inventory must be an object with version 1")
    routes, elements, flows = data.get("routes"), data.get("elements"), data.get("flows")
    if not all(isinstance(x, list) for x in (routes, elements, flows)):
        raise ValueError("inventory needs routes, elements, and flows lists")
    ids: set[str] = set()
    for group, entries in (("route", routes), ("element", elements), ("flow", flows)):
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                raise ValueError(f"inventory {group} entry without a string id")
            if entry["id"] in ids:
                raise ValueError(f"duplicate inventory id: {entry['id']}")
            ids.add(entry["id"])
    route_ids = {r["id"] for r in routes}
    for route in routes:
        path_value = route.get("path")
        if not isinstance(path_value, str) or not path_value.startswith("/") or "://" in path_value:
            raise ValueError(f"route {route['id']} path is not a local path")
        if path_value not in ROUTES:
            raise ValueError(f"route {route['id']} path {path_value} is outside the pinned allowlist")
    element_ids = {e["id"] for e in elements}
    for element in elements:
        if element.get("route") not in route_ids:
            raise ValueError(f"element {element['id']} names an unknown route")
    for flow in flows:
        steps = flow.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ValueError(f"flow {flow['id']} has no steps")
        for step in steps:
            if not isinstance(step, dict) or step.get("do") not in STEP_KINDS:
                raise ValueError(f"flow {flow['id']} has an unknown step: {step!r}")
            if step["do"] == "goto" and step.get("route") not in route_ids:
                raise ValueError(f"flow {flow['id']} goto names an unknown route")
            if step["do"] in ("click", "fill"):
                if "element" in step and step["element"] not in element_ids:
                    raise ValueError(f"flow {flow['id']} names an unknown element")
                if "element" not in step and not (step.get("role") and step.get("name")):
                    raise ValueError(f"flow {flow['id']} {step['do']} needs element or role and name")
            if step["do"] == "fill":
                has_value = isinstance(step.get("value"), str)
                has_env = isinstance(step.get("value_env"), str)
                if has_value == has_env:
                    raise ValueError(f"flow {flow['id']} fill needs exactly one of value or value_env")
                if has_env and not re.fullmatch(r"[A-Z][A-Z0-9_]*", step["value_env"]):
                    raise ValueError(f"flow {flow['id']} value_env is not an environment name")
            if step["do"] in ("expect-text", "expect-url") and not (
                step.get("text") or step.get("contains")
            ):
                raise ValueError(f"flow {flow['id']} {step['do']} needs text or contains")
    return data


def verb_inventory(args: dict) -> tuple[bool, int, str]:
    reject_unknown(args, set())
    check_config()
    data = load_inventory()
    summary = {
        "routes": [r["id"] for r in data["routes"]],
        "elements": len(data["elements"]),
        "flows": [
            {"id": f["id"], "major": bool(f.get("major")), "steps": len(f["steps"])}
            for f in data["flows"]
        ],
    }
    return True, 0, json.dumps(summary, indent=2)


def load_credentials() -> dict[str, str]:
    """Load the pinned credentials file into a dict for the click
    script environment. Refuses (halt) when the file is outside the
    repo, tracked by git, or not git-ignored. Values are never logged."""
    if not CREDENTIALS_FILE:
        return {}
    path = (runner_core.REPO_ROOT / CREDENTIALS_FILE).resolve()
    if not path.is_relative_to(runner_core.REPO_ROOT.resolve()):
        raise ValueError("credentials file must stay inside the repo")
    rel = str(path.relative_to(runner_core.REPO_ROOT.resolve()))
    tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "--", rel],
        cwd=runner_core.REPO_ROOT, capture_output=True, text=True, shell=False,
    )
    if tracked.returncode == 0:
        raise ValueError(f"credentials file is tracked by git: {rel}; refusing")
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "--", rel],
        cwd=runner_core.REPO_ROOT, capture_output=True, text=True, shell=False,
    )
    if ignored.returncode != 0:
        raise ValueError(f"credentials file is not git-ignored: {rel}; refusing")
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def db_health() -> tuple[bool, str]:
    if not DB_HEALTH_URL:
        return False, "no local database configured (DB_HEALTH_URL unset)"
    try:
        with urllib.request.urlopen(DB_HEALTH_URL, timeout=5) as response:
            return response.status == 200, f"{DB_HEALTH_URL} answered {response.status}"
    except urllib.error.HTTPError as error:
        return False, f"{DB_HEALTH_URL} answered {error.code}"
    except Exception as error:
        return False, f"local database not answering at {DB_HEALTH_URL}: {error}"


def verb_db_status(args: dict) -> tuple[bool, int, str]:
    reject_unknown(args, set())
    check_config()
    ok, message = db_health()
    return ok, 0 if ok else 1, message


def verb_db_start(args: dict) -> tuple[bool, int, str]:
    reject_unknown(args, {"confirm"})
    check_config()
    require_confirm(args, "db-start")
    if not DB_START_ARGV:
        raise ValueError("DB_START_ARGV not configured")
    ok, message = db_health()
    if ok:
        return True, 0, f"local database already up: {message}"
    try:
        proc = subprocess.run(
            DB_START_ARGV, cwd=runner_core.REPO_ROOT, shell=False,
            capture_output=True, text=True, timeout=DB_START_TIMEOUT,
            env={**os.environ, "NO_COLOR": "1", "FORCE_COLOR": "0"},
        )
    except subprocess.TimeoutExpired:
        return False, 1, f"db start timed out after {DB_START_TIMEOUT}s"
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        ok, message = db_health()
        if ok:
            return True, 0, f"local database started: {message}"
        time.sleep(2)
    tail = (proc.stdout + proc.stderr)[-1500:]
    return False, 1, f"local database still down after start (exit {proc.returncode})\n{tail}"


def run_click_script(extra_argv: list[str]) -> tuple[bool, dict, str]:
    node = shutil.which("node")
    if not node:
        return False, {}, "node not found on PATH"
    script = (runner_core.REPO_ROOT / CLICK_SCRIPT).resolve()
    if not script.is_relative_to(runner_core.REPO_ROOT.resolve()) or not script.is_file():
        raise ValueError(f"click script missing inside repo: {CLICK_SCRIPT}")
    argv = [
        node, str(script),
        "--inventory", str((runner_core.REPO_ROOT / INVENTORY_PATH).resolve()),
        # localhost, not 127.0.0.1: Next blocks dev chunks cross-origin
        "--base", f"http://localhost:{DEV_PORT}",
        "--out", str(reports_dir()),
        "--playwright", PLAYWRIGHT_MODULE,
        *extra_argv,
    ]
    try:
        proc = subprocess.run(
            argv, cwd=runner_core.REPO_ROOT, shell=False,
            capture_output=True, text=True, timeout=CLICKS_TIMEOUT,
            env={**os.environ, **load_credentials(), "NO_COLOR": "1", "FORCE_COLOR": "0"},
        )
    except subprocess.TimeoutExpired:
        return False, {}, f"click script timed out after {CLICKS_TIMEOUT}s"
    record: dict = {}
    for line in reversed(proc.stdout.splitlines()):
        try:
            record = json.loads(line)
            break
        except json.JSONDecodeError:
            continue
    return proc.returncode == 0 and bool(record.get("ok")), record, proc.stdout + proc.stderr


def verb_clicks(args: dict) -> tuple[bool, int, str]:
    reject_unknown(args, {"flows", "confirm"})
    check_config()
    require_confirm(args, "clicks")
    flows = args.get("flows")
    if not isinstance(flows, list) or not flows or not all(isinstance(f, str) for f in flows):
        raise ValueError("args.flows must be a non-empty list of flow ids")
    data = load_inventory()
    known = {f["id"] for f in data["flows"]}
    unknown = [f for f in flows if f not in known]
    if unknown:
        raise ValueError(f"unknown flow ids: {unknown}")
    if dev_pid() is None and not port_occupied():
        return False, 1, "dev server is not running; start it with the dev verb first"
    ok, record, output = run_click_script(["--flows", ",".join(flows)])
    return ok, 0 if ok else 1, json.dumps(record, indent=2) + "\n" + output[-2000:]


def verb_screenshot(args: dict) -> tuple[bool, int, str]:
    reject_unknown(args, {"route", "confirm"})
    check_config()
    require_confirm(args, "screenshot")
    route = args.get("route")
    if route not in ROUTES:
        raise ValueError(f"args.route must be in the pinned allowlist: {ROUTES}")
    if dev_pid() is None and not port_occupied():
        return False, 1, "dev server is not running; start it with the dev verb first"
    ok, record, output = run_click_script(["--screenshot", route])
    return ok, 0 if ok else 1, json.dumps(record, indent=2) + "\n" + output[-2000:]


def verb_battery(args: dict) -> tuple[bool, int, str]:
    reject_unknown(args, {"confirm"})
    check_config()
    require_confirm(args, "battery")
    data = load_inventory()
    record: dict = {"db": None, "gates": {}, "dev": None, "routes": None, "clicks": None, "ok": False}
    started_here = False
    try:
        if DB_HEALTH_URL:
            ok, message = db_health()
            record["db"] = message
            if not ok:
                return finish_battery(record, "local database preflight failed; start it with db-start")
        for name, argv, timeout in BATTERY_GATES:
            proc = subprocess.run(
                argv, cwd=runner_core.REPO_ROOT, shell=False,
                capture_output=True, text=True, timeout=timeout,
                env={**os.environ, "NO_COLOR": "1", "FORCE_COLOR": "0"},
            )
            record["gates"][name] = {
                "exit": proc.returncode,
                "tail": (proc.stdout + proc.stderr)[-1500:],
            }
            if proc.returncode != 0:
                return finish_battery(record, f"gate failed: {name}")
        if dev_pid() is None:
            ok, message = dev_start()
            record["dev"] = message
            started_here = ok
            if not ok:
                return finish_battery(record, "dev server failed to start")
        else:
            record["dev"] = f"already running pid {dev_pid()}"
        ok, routes = route_check()
        record["routes"] = routes
        if not ok:
            return finish_battery(record, "route check failed")
        majors = [f["id"] for f in data["flows"] if f.get("major")]
        if majors:
            ok, clicks, _ = run_click_script(["--flows", ",".join(majors)])
            record["clicks"] = clicks
            if not ok:
                return finish_battery(record, "click flows failed")
        record["ok"] = True
        return finish_battery(record, "battery green")
    finally:
        if started_here:
            dev_stop()


def finish_battery(record: dict, headline: str) -> tuple[bool, int, str]:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = reports_dir() / f"battery-{stamp}.json"
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    ok = bool(record["ok"])
    return ok, 0 if ok else 1, f"{headline}\nrecord: {path}\n" + json.dumps(
        {k: v for k, v in record.items() if k != "gates"}, indent=2
    )


ARG_KEYS = {
    "dev": {"action", "confirm"},
    "db-status": set(),
    "db-start": {"confirm"},
    "route-check": set(),
    "inventory": set(),
    "clicks": {"flows", "confirm"},
    "screenshot": {"route", "confirm"},
    "battery": {"confirm"},
}

FUNCTIONS = {
    "dev": verb_dev,
    "db-status": verb_db_status,
    "db-start": verb_db_start,
    "route-check": verb_route_check,
    "inventory": verb_inventory,
    "clicks": verb_clicks,
    "screenshot": verb_screenshot,
    "battery": verb_battery,
}

if __name__ == "__main__":
    sys.exit(runner_core.main(
        label="app-runner",
        mailbox_name="app",
        functions=FUNCTIONS,
        arg_keys=ARG_KEYS,
        required_tools=["node"],
    ))
