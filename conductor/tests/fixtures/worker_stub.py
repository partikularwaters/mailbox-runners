#!/usr/bin/env python3
"""Stub worker for conductor proof tests only.

Honors the worker shape the conductor expects: mailbox named by
CONDUCTOR_WORKER_MAILBOX, status.json rewritten with state idle
and own pid, STOP file ends the loop with state stopped.
--crash exits at once. --ignore-stop ignores the STOP file, so
tests can prove SIGTERM escalation.

"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def write_status(mailbox: Path, state: str) -> None:
    mailbox.mkdir(parents=True, exist_ok=True)
    (mailbox / "status.json").write_text(json.dumps({
        "runner": "stub-worker", "state": state, "current_job": None,
        "updated_at": datetime.now(timezone.utc).astimezone().isoformat(
            timespec="seconds"),
        "pid": os.getpid(), "detail": "",
    }, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--crash", action="store_true")
    parser.add_argument("--ignore-stop", action="store_true")
    args = parser.parse_args()
    if args.crash:
        return 3
    mailbox = Path(os.environ["CONDUCTOR_WORKER_MAILBOX"])
    while True:
        if (mailbox / "STOP").exists() and not args.ignore_stop:
            write_status(mailbox, "stopped")
            return 0
        write_status(mailbox, "idle")
        time.sleep(0.05)


if __name__ == "__main__":
    sys.exit(main())
