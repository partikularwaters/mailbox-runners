# Watchdog

Mailbox Runners has three layers: watchdog, conductor, workers.

- **Watchdog** runs perpetually with the machine, checks exactly
  one conductor (heartbeat, activate, kill, restart), holds no
  registry, and knows no workers.
- **Conductor** registers, activates, stops, restarts, and
  monitors workers. The registry of all workers is conductor-owned
  data.
- **Workers** are the fixed-verb mailbox runners.

The watchdog never changes once running, except in extreme
circumstances by the owner's hand. Changing watchdog code means
the owner stops the watchdog, replaces the file, and starts the
watchdog again by hand. The root of trust changes only when the
owner says so.

## Files

- `watchdog.py`: the watchdog. Standard library only.
- `platform_adapter.py`: the platform layer, duplicated
  byte-identical into each component. See the file header.
- `watchdog.example.json`: config template. Copy to
  `watchdog.json` and edit by hand before first start.
- `dev.mailboxrunners.watchdog.plist`: LaunchAgent template for
  perpetual running at login on macOS. Install by hand after
  proof.
- `tests/`: proof tests with a minimal conductor stub. The stub
  is a fixture, not the real conductor.

## Config

The watchdog knows exactly one conductor, from `watchdog.json`
beside the script: conductor script path, heartbeat file, pid
file, and log file, plus cadence, stale threshold, restart
backoff, and crash-loop cap. Unknown config fields are refused.
There is no registry field, because the registry belongs to the
conductor.

Conductor contract: the watchdog starts the conductor as
`python conductor.py --heartbeat <heartbeat_file>`. The conductor
rewrites the heartbeat file well inside the stale threshold and
exits cleanly on SIGTERM when the conductor can.

## Control

The owner runs the control commands. Control commands write one
request file; the watchdog loop consumes the request file.

```sh
python3 watchdog.py run                # perpetual loop
python3 watchdog.py status             # conductor state as JSON
python3 watchdog.py start-conductor    # start the conductor
python3 watchdog.py stop-conductor     # stop, and stay stopped
python3 watchdog.py restart-conductor  # restart the conductor
```

Stop is persistent: after stop-conductor, the watchdog leaves the
conductor down across watchdog restarts, until start-conductor or
restart-conductor. Stopping the watchdog itself leaves the
conductor running; the next watchdog re-adopts the conductor from
the pid file after verifying the process.

Safety rules inside the loop:

- Pid-reuse guard: before any kill signal, the watchdog verifies
  the live process command line names the conductor script. A
  reused pid belonging to a stranger is never signalled, and
  identity is re-verified before the force kill.
- Crash-loop cap: restarts inside the window are capped, with
  backoff between restarts. When the cap engages, the watchdog
  logs the cap and waits for the owner.
- Stale heartbeat: a conductor that stays alive but stops
  heartbeating is restarted, because alive is not the same as
  healthy.

## First proof, by hand

1. Copy `watchdog.example.json` to `watchdog.json` in this folder
   and edit every path to a real path. For a first proof without
   the conductor, point `conductor_script` at the test stub,
   `tests/fixtures/conductor_stub.py`.
2. Run the proof tests:
   `python3 -m unittest discover -s tests -v`
3. First start by hand: `python3 watchdog.py run`. Watch the log
   file. Confirm the conductor starts, the heartbeat stays fresh,
   and `python3 watchdog.py status` reports the conductor pid.
4. Prove stop and start by hand:
   `python3 watchdog.py stop-conductor`, confirm the conductor
   stays down, then `python3 watchdog.py start-conductor`.
5. Only after the hand proof, install the LaunchAgent for
   perpetual running at login on macOS. Replace the placeholder
   paths inside `dev.mailboxrunners.watchdog.plist` first, then:

```sh
cp dev.mailboxrunners.watchdog.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.mailboxrunners.watchdog.plist
launchctl print gui/$(id -u)/dev.mailboxrunners.watchdog
```

To remove the LaunchAgent:

```sh
launchctl bootout gui/$(id -u)/dev.mailboxrunners.watchdog
rm ~/Library/LaunchAgents/dev.mailboxrunners.watchdog.plist
```

Perpetual running is earned by proof, not granted at birth.

Native Windows support does not exist yet. The watchdog refuses
to start on Windows. See `docs/contributing-windows.md`.
