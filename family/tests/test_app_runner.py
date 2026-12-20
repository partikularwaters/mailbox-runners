#!/usr/bin/env python3
"""Fixture proof for family/app-runner.py.

Builds a throwaway repo with a tiny site, pins the CONFIG to it, and
exercises every verb plus the refusals: missing confirm, unknown
flow id, inventory outside the allowlist, port occupied, dev not
up, red gate, console-error flow. Click tests need a Playwright
module: set PLAYWRIGHT_MODULE to its entry file, or install it at
/tmp/app-runner-fixture/node_modules/playwright. Without one, click
tests skip and the rest still prove.

Run: python3 family/tests/test_app_runner.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import socket
import sys
import tempfile
import unittest
from pathlib import Path

FAMILY = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(FAMILY))

import runner_core  # noqa: E402

spec = importlib.util.spec_from_file_location("app_runner", FAMILY / "app-runner.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

PLAYWRIGHT = os.environ.get(
    "PLAYWRIGHT_MODULE",
    "/tmp/app-runner-fixture/node_modules/playwright/index.mjs",
)
HAVE_PLAYWRIGHT = Path(PLAYWRIGHT).exists() and shutil.which("node")

SERVER = '''
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

PAGES = {
    "/": """<html><body><a href="/library">Library</a>
      <button onclick="document.body.insertAdjacentHTML('beforeend','<p>Compose</p>')">Create</button>
      </body></html>""",
    "/library": "<html><body><h1>Library</h1></body></html>",
    "/broken": """<html><body><script>console.error('boom')</script>Broken</body></html>""",
    "/health": "<html><body>ok</body></html>",
    "/login": """<html><body><label>Email <input type="email"></label>
      <label>Password <input type="password"></label>
      <button onclick="document.cookie='session=1; path=/';location.href='/account'">Sign in</button>
      </body></html>""",
}

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/account":
            signed = "session=1" in (self.headers.get("Cookie") or "")
            body = "<html><body>Signed in</body></html>" if signed else "<html><body>Sign in</body></html>"
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
            self.wfile.write(body.encode()); return
        body = PAGES.get(self.path)
        if body is None:
            self.send_response(404); self.end_headers(); return
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body.encode())
    def log_message(self, *args):
        pass

HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
'''

INVENTORY = {
    "version": 1,
    "routes": [
        {"id": "home", "path": "/", "major": True},
        {"id": "library", "path": "/library", "major": True},
        {"id": "broken", "path": "/broken", "major": False},
        {"id": "login", "path": "/login", "major": False},
        {"id": "account", "path": "/account", "major": False},
    ],
    "elements": [
        {"id": "nav-library", "route": "home", "role": "link", "name": "Library", "kind": "nav", "major": True},
        {"id": "create", "route": "home", "role": "button", "name": "Create", "kind": "cta", "major": True},
        {"id": "email", "route": "login", "role": "textbox", "name": "Email", "kind": "auth", "major": True},
        {"id": "password", "route": "login", "role": "textbox", "name": "Password", "kind": "auth", "major": True},
        {"id": "el-sign-in", "route": "login", "role": "button", "name": "Sign in", "kind": "auth", "major": True},
    ],
    "flows": [
        {"id": "nav-to-library", "major": True, "steps": [
            {"do": "goto", "route": "home"},
            {"do": "click", "element": "nav-library"},
            {"do": "expect-url", "contains": "/library"},
        ]},
        {"id": "create-opens-compose", "major": True, "steps": [
            {"do": "goto", "route": "home"},
            {"do": "click", "element": "create"},
            {"do": "expect-text", "text": "Compose"},
            {"do": "screenshot", "name": "compose"},
        ]},
        {"id": "sign-in", "major": False, "steps": [
            {"do": "goto", "route": "login"},
            {"do": "fill", "element": "email", "value_env": "FIXTURE_EMAIL"},
            {"do": "fill", "element": "password", "value_env": "FIXTURE_PASSWORD"},
            {"do": "click", "element": "el-sign-in"},
            {"do": "expect-text", "text": "Signed in"},
        ]},
        {"id": "account-after-sign-in", "major": False, "steps": [
            {"do": "goto", "route": "account"},
            {"do": "expect-text", "text": "Signed in"},
        ]},
        {"id": "broken-page", "major": False, "steps": [
            {"do": "goto", "route": "broken"},
            {"do": "expect-text", "text": "Broken"},
        ]},
    ],
}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class AppRunnerFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="app-runner-fixture-"))
        (self.tmp / "scripts").mkdir()
        (self.tmp / "fixture_server.py").write_text(SERVER, encoding="utf-8")
        shutil.copy(FAMILY / "click-battery.mjs", self.tmp / "scripts" / "click-battery.mjs")
        (self.tmp / "scripts" / "click-inventory.json").write_text(
            json.dumps(INVENTORY), encoding="utf-8"
        )
        self.port = free_port()
        runner_core.REPO_ROOT = self.tmp
        runner_core.MAILBOX_PARENT = self.tmp / "dev" / "agent-runner"
        app.DEV_ARGV = [sys.executable, "fixture_server.py", str(self.port)]
        app.DEV_PORT = self.port
        app.DEV_ENV = {}
        app.ROUTES = ["/", "/library", "/broken", "/login", "/account"]
        app.CREDENTIALS_FILE = ""
        app.DB_HEALTH_URL = ""
        app.DB_START_ARGV = []
        app.ENV_LOCAL_CHECK_FILE = ""
        app.ENV_LOCAL_URL_VAR = ""
        app.PLAYWRIGHT_MODULE = PLAYWRIGHT
        app.BATTERY_GATES = [["fixture-gate", [sys.executable, "-c", "pass"], 30]]

    def tearDown(self):
        app.dev_stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start_dev(self):
        ok, _, message = app.verb_dev({"action": "start", "confirm": "dev-start"})
        self.assertTrue(ok, message)

    def test_missing_confirm_halts(self):
        with self.assertRaises(ValueError):
            app.verb_dev({"action": "start"})
        with self.assertRaises(ValueError):
            app.verb_clicks({"flows": ["nav-to-library"]})
        with self.assertRaises(ValueError):
            app.verb_battery({})

    def test_unknown_args_halt(self):
        with self.assertRaises(ValueError):
            app.verb_route_check({"url": "http://example.com"})

    def test_unknown_flow_id_halts(self):
        with self.assertRaises(ValueError):
            app.verb_clicks({"flows": ["nope"], "confirm": "clicks"})

    def test_inventory_outside_allowlist_halts(self):
        data = json.loads(json.dumps(INVENTORY))
        data["routes"].append({"id": "admin", "path": "/admin", "major": False})
        (self.tmp / "scripts" / "click-inventory.json").write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            app.verb_inventory({})

    def test_dev_not_up_is_refusal_not_halt(self):
        ok, code, _ = app.verb_route_check({})
        self.assertFalse(ok)
        self.assertEqual(code, 1)
        ok, code, _ = app.verb_clicks({"flows": ["nav-to-library"], "confirm": "clicks"})
        self.assertFalse(ok)

    def test_port_occupied_refuses(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", self.port))
            sock.listen(1)
            ok, _, message = app.verb_dev({"action": "start", "confirm": "dev-start"})
            self.assertFalse(ok)
            self.assertIn("occupied", message)

    def test_dev_lifecycle_and_route_check(self):
        self.start_dev()
        ok, _, message = app.verb_dev({"action": "status"})
        self.assertTrue(ok)
        self.assertIn("200", message)
        ok, _, message = app.verb_route_check({})
        self.assertTrue(ok, message)
        ok, _, _ = app.verb_dev({"action": "stop", "confirm": "dev-stop"})
        self.assertTrue(ok)
        self.assertIsNone(app.dev_pid())

    def test_inventory_summary(self):
        ok, _, message = app.verb_inventory({})
        self.assertTrue(ok)
        summary = json.loads(message)
        self.assertEqual(len(summary["flows"]), 5)

    @unittest.skipUnless(HAVE_PLAYWRIGHT, "no Playwright module for click proof")
    def test_clicks_pass_and_console_error_fails_by_name(self):
        self.start_dev()
        ok, _, message = app.verb_clicks(
            {"flows": ["nav-to-library", "create-opens-compose"], "confirm": "clicks"}
        )
        self.assertTrue(ok, message)
        ok, _, message = app.verb_clicks({"flows": ["broken-page"], "confirm": "clicks"})
        self.assertFalse(ok)
        self.assertIn("boom", message)
        self.assertIn("broken-page", message)

    @unittest.skipUnless(HAVE_PLAYWRIGHT, "no Playwright module for click proof")
    def test_screenshot_allowlist(self):
        self.start_dev()
        ok, _, message = app.verb_screenshot({"route": "/library", "confirm": "screenshot"})
        self.assertTrue(ok, message)
        with self.assertRaises(ValueError):
            app.verb_screenshot({"route": "/admin", "confirm": "screenshot"})

    @unittest.skipUnless(HAVE_PLAYWRIGHT, "no Playwright module for battery proof")
    def test_battery_green_and_stops_what_it_started(self):
        ok, _, message = app.verb_battery({"confirm": "battery"})
        self.assertTrue(ok, message)
        self.assertIn("battery green", message)
        self.assertIsNone(app.dev_pid())
        records = list((self.tmp / "dev/agent-runner/app/reports").glob("battery-*.json"))
        self.assertEqual(len(records), 1)
        self.assertTrue(json.loads(records[0].read_text())["ok"])

    def git_init_with_credentials(self, tracked=False):
        import subprocess as sp
        sp.run(["git", "init", "-q"], cwd=self.tmp, check=True)
        (self.tmp / "dev").mkdir(exist_ok=True)
        cred = self.tmp / "dev" / "credentials.env"
        cred.write_text("FIXTURE_EMAIL=user@example.test\nFIXTURE_PASSWORD=fixture-secret\n")
        if tracked:
            sp.run(["git", "add", "-f", "dev/credentials.env"], cwd=self.tmp, check=True)
        else:
            (self.tmp / ".gitignore").write_text("dev/\n")
        app.CREDENTIALS_FILE = "dev/credentials.env"

    def test_fill_value_and_value_env_both_halts(self):
        data = json.loads(json.dumps(INVENTORY))
        data["flows"][0]["steps"].append(
            {"do": "fill", "element": "email", "value": "x", "value_env": "FIXTURE_EMAIL"})
        (self.tmp / "scripts" / "click-inventory.json").write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            app.verb_inventory({})

    def test_credentials_tracked_refuses(self):
        self.git_init_with_credentials(tracked=True)
        with self.assertRaises(ValueError):
            app.load_credentials()

    def test_credentials_not_ignored_refuses(self):
        import subprocess as sp
        sp.run(["git", "init", "-q"], cwd=self.tmp, check=True)
        (self.tmp / "dev").mkdir(exist_ok=True)
        (self.tmp / "dev" / "credentials.env").write_text("FIXTURE_EMAIL=a@b.c\n")
        app.CREDENTIALS_FILE = "dev/credentials.env"
        with self.assertRaises(ValueError):
            app.load_credentials()

    @unittest.skipUnless(HAVE_PLAYWRIGHT, "no Playwright module for click proof")
    def test_value_env_sign_in_and_shared_session(self):
        self.git_init_with_credentials()
        self.start_dev()
        ok, _, message = app.verb_clicks(
            {"flows": ["sign-in", "account-after-sign-in"], "confirm": "clicks"})
        self.assertTrue(ok, message)
        self.assertNotIn("fixture-secret", message)

    def test_db_preflight_refusal_and_status(self):
        app.DB_HEALTH_URL = f"http://127.0.0.1:{free_port()}/health"
        ok, _, message = app.verb_db_status({})
        self.assertFalse(ok)
        ok, _, message = app.verb_battery({"confirm": "battery"})
        self.assertFalse(ok)
        self.assertIn("preflight", message)
        self.start_dev()
        app.DB_HEALTH_URL = f"http://127.0.0.1:{self.port}/health"
        ok, _, message = app.verb_db_status({})
        self.assertTrue(ok, message)

    def test_db_health_remote_refuses(self):
        app.DB_HEALTH_URL = "https://db.example.com/auth/v1/health"
        with self.assertRaises(ValueError):
            app.verb_db_status({})

    def test_env_local_check_refuses_remote(self):
        (self.tmp / ".env.local").write_text(
            "DATABASE_URL=https://db.example.com\n")
        app.ENV_LOCAL_CHECK_FILE = ".env.local"
        app.ENV_LOCAL_URL_VAR = "DATABASE_URL"
        ok, _, message = app.verb_dev({"action": "start", "confirm": "dev-start"})
        self.assertFalse(ok)
        self.assertIn("localhost", message)
        self.assertNotIn("db.example.com", message)
        (self.tmp / ".env.local").write_text(
            "DATABASE_URL=http://127.0.0.1:55421\n")
        self.assertIsNone(app.check_env_local())

    def test_battery_red_gate_fails_before_dev(self):
        app.BATTERY_GATES = [["red", [sys.executable, "-c", "raise SystemExit(3)"], 30]]
        ok, _, message = app.verb_battery({"confirm": "battery"})
        self.assertFalse(ok)
        self.assertIn("gate failed: red", message)
        self.assertIsNone(app.dev_pid())


if __name__ == "__main__":
    unittest.main(verbosity=2)
