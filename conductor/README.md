# Conductor

Mailbox Runners has three layers: watchdog, conductor, workers.

- **Watchdog** runs perpetually with the machine, checks exactly
  one conductor, and holds no registry.
- **Conductor** registers, activates, stops, restarts, and
  monitors workers. The registry of all workers is conductor-owned
  data in `registry.json` beside the script.
- **Workers** are the fixed-verb mailbox runners: family workers
  (act, git, ver) and single workers.

The conductor registers existing workers only. Building new
worker scripts from templates is future work. The register verb
validates paths before an entry lands; the conductor never writes
worker code.

## Files

- `conductor.py`: the conductor. Standard library only.
- `platform_adapter.py`: the platform layer, duplicated
  byte-identical into each component. See the file header.
- `registry.example.json`: registry template with placeholder
  paths. Copy to `registry.json` and edit before first start.
  Desired states start stopped; nothing activates until a job
  says so.
- `tests/`: proof tests with a stub worker fixture.
- `mailbox/`: conductor job mailbox, created on first start.
  Jobs, status, audit log, and STOP live here.
- `conductor.log`: every lifecycle action, appended.
- `heartbeat.json`: rewritten on cadence for the watchdog. The
  watchdog config names the heartbeat path; the conductor
  receives the path as `--heartbeat`.

## Watchdog contract

The watchdog starts the conductor as
`python conductor.py --heartbeat <heartbeat_file>`. The conductor
rewrites the heartbeat file every 5 seconds, well inside the
30 second stale threshold, and exits cleanly on SIGTERM, leaving
workers running. The next conductor re-adopts desired-running
workers from the registry after pid guard verification, and
activates desired-running workers found dead.

## Jobs

The agent writes numbered job files into `mailbox/jobs/`:
`NNN.request.json`, written to a temporary name and renamed into
place, one job at a time, result read from `NNN.result.json`
before the next job. Fixed verbs only. A job never carries a
command line. Unknown verbs, unknown job keys, and unknown
argument keys halt the conductor.

- `list`: every registered worker with desired state, pid, and
  status. No arguments.
- `status`: one worker, `args.worker` required.
- `activate`: compile-check the script first, start detached,
  confirm `status.json` reports idle or running with the new
  pid. Mutating: `args.confirm` must equal `"activate"`.
- `stop`: write STOP files first, wait the grace period, then
  escalate only after the pid-reuse guard verifies the live
  command line names the worker script. A stranger process is
  never signalled. Confirm equals `"stop"`.
- `restart`: stop, then activate. Confirm equals `"restart"`.
- `register`: add one registry entry with validated root and
  script paths. Confirm equals `"register"`. Entry shape: name,
  kind family or single, root, script, mailboxes (act, git, ver
  for family; main for single).
- `deregister`: remove one registry entry, stale entries only.
  Refuses unless the worker is desired stopped and its pid is
  dead, so removal never orphans a process; stop first in its
  own job. Confirm equals `"deregister"`.

An unknown verb, a malformed job, a missing confirm, or invalid
arguments halt the conductor and log why. Fail closed. The
watchdog restarts a halted conductor; the halt reason sits in
`mailbox/status.json` and `conductor.log`.

## Monitoring

The monitor loop checks desired-running workers on cadence. A
dead worker restarts with backoff; restarts inside the window
are capped, and a capped worker waits for the owner instead of
crash-looping. Every monitor action lands in `conductor.log`.
Desired state persists in `registry.json`, so recovery after a
conductor restart needs no watchdog knowledge.

## Worker spawn PATH

Under a login-time supervisor such as launchd, the watchdog, and
therefore the conductor, inherits a minimal PATH naming neither
Homebrew nor per-user tool bins. Workers that run tools
then refuse to start after a restart, even though the same
workers start fine from a terminal. The conductor therefore
spawns every worker with an explicit PATH: configured tool bins
first, then the inherited PATH, deduplicated. Configure the tool
bins as `worker_path_dirs` in `registry.json`; when the list is
absent, the platform adapter defaults apply, the common macOS and
Linux locations. Other environment is preserved.

## First proof, by hand

1. Copy the registry template and edit the paths:
   `cp registry.example.json registry.json`
2. Run the proof tests:
   `python3 -m unittest discover -s tests -v`
3. Start the conductor by hand with a heartbeat path:
   `python3 conductor.py --heartbeat heartbeat.json`
4. Write job 001 into `mailbox/jobs/001.request.json`:
   `{"verb": "list", "args": {}}`
   Read `001.result.json`. Success: your workers listed, all
   desired stopped.
5. Activate one worker, job 002:
   `{"verb": "activate", "args": {"worker": "example-app", "confirm": "activate"}}`
   Read `002.result.json`. Success: alive true, pid present.
6. Stop the worker through a conductor job the same way, then
   put the watchdog in front of the conductor. Exact watchdog
   steps sit in `watchdog/README.md`.

Perpetual running is earned by proof, not granted at birth.

Native Windows support does not exist yet. The conductor refuses
to start on Windows. See `docs/contributing-windows.md`.
