#!/usr/bin/env python3
"""Minimal conductor stub for watchdog proof tests only.

The stub is not the real conductor. The stub honors the conductor
contract the watchdog defines: accept --heartbeat, rewrite the
heartbeat file on a cadence, exit cleanly on SIGTERM. Flags:
--crash exits at once, --freeze writes one heartbeat then stops
writing while staying alive, so tests can prove stale detection.

"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--heartbeat", required=True)
    parser.add_argument("--crash", action="store_true")
    parser.add_argument("--freeze", action="store_true")
    args = parser.parse_args()
    if args.crash:
        return 3
    heartbeat = Path(args.heartbeat)
    heartbeat.parent.mkdir(parents=True, exist_ok=True)
    stopping = False

    def on_term(signum, frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, on_term)
    while not stopping:
        heartbeat.write_text(
            json.dumps({"pid": os.getpid(), "time": time.time()}) + "\n",
            encoding="utf-8",
        )
        if args.freeze:
            while not stopping:
                time.sleep(0.05)
            break
        time.sleep(0.1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
