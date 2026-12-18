# Architecture: watchdog, conductor, workers

Mailbox Runners has three layers. Workers perform bounded local work through fixed verbs. The conductor owns the registry of workers and the lifecycle of every worker. The watchdog checks one conductor and restarts the conductor when the conductor dies or stops heartbeating. This document explains each layer, the contracts between layers, and the recovery behavior that the layering produces.

```text
  Login startup (LaunchAgent on macOS)
        |
        v
  +-----------+   heartbeat file    +-------------+   registry.json
  | Watchdog  | <------------------ |  Conductor  | <--------------+
  | checks one|   restart, backoff, | owns worker |                |
  | conductor |   crash cap         | lifecycle   |   desired state|
  +-----------+                     +------+------+                |
                                           | activate, stop,       |
                                           | restart, monitor      |
                          +----------------+----------------+      |
                          v                v                v      |
                     +---------+      +---------+      +---------+ |
                     | Worker  |      | Worker  |      | Worker  | |
                     | family  |      | single  |      | agent   | |
                     | act/git/|      | check   |      | example | |
                     | ver     |      | runner  |      |         | |
                     +----+----+      +----+----+      +----+----+ |
                          |                |                |      |
                     mailboxes: numbered jobs, results, status, audit
```

## Workers: where the work happens

A worker is a small Python process that polls one mailbox folder, reads numbered job files, runs the fixed verb each job names, and writes result files. Workers use only the Python standard library. A worker knows one domain, and the worker's verb list is the complete statement of the worker's authority.

The runner family is the standard worker shape for a repository. The family installs into the repository's `scripts/` folder and creates mailboxes under `dev/agent-runner/`:

- The **act runner** starts and restarts the other family runners. The act runner has one verb, `activate`, with a target of `git`, `ver`, or `all` and a confirm argument. The act runner compile-checks a child script before replacing a healthy instance, and the act runner refuses activation when the child script does not parse. The act runner is the one family member the owner starts by hand, and the act runner activates the git runner and the verification runner on boot.
- The **git runner** answers git questions through read verbs (`git-status`, `git-diff`, `git-diff-staged`, `git-log`, `git-branch`, `git-show`, `git-remote`, `git-stash-list`, `git-fetch`) and performs gated write verbs (`commit`, `amend`, `push`, `checkout`, `restore`) only when the owner has enabled the write opt-in flag and the job carries a confirm argument. The git runner has no merge, rebase, stash, tag, or branch creation verb, by design.
- The **verification runner** runs the repository's check battery: `typecheck`, `lint`, `test`, `test-file`, and `build`. The verb table lives in one marked CONFIG block pinned to the repository stack. Build sits in the verification runner as the last check, and build is a check, never a delivery step.

Single workers serve domains that do not fit the family shape. The optional OpenCode agent worker in `examples/agent-opencode/` is a single worker with `opencode-models` and `opencode-run` verbs. A new domain starts from `templates/worker/` and follows [creating-a-worker.md](creating-a-worker.md).

Execution stays where the commands run. Each repository carries a copy of the family pinned to that repository's stack, and no central engine runs repository commands from elsewhere. A fix to the shared mailbox core reaches a repository when the repository's family copy is refreshed and the act runner restarts the children.

## The conductor: registry and lifecycle

The conductor is one Python process, standard library only, and the conductor owns the registry of all workers as data in `registry.json` beside the conductor script. Each registry entry names the worker, the worker kind (family or single), the worker root folder, the worker script, the worker mailbox paths, the desired state (running or stopped), the current process identifier, and recent restart times.

The conductor accepts fixed-verb jobs in the conductor mailbox, under the same protocol as worker mailboxes:

- `list`: every registered worker with desired state, process identifier, and status.
- `status`: one named worker in detail.
- `activate`: compile-check the worker script, start the worker detached, and confirm the worker status file reports idle or running with the new process identifier. Mutating, confirm required.
- `stop`: write STOP files first, wait the grace period, then escalate to signals only after the pid-reuse guard verifies the live command line names the worker script. Mutating, confirm required.
- `restart`: stop, then activate. Mutating, confirm required.
- `register`: add one registry entry after validating the root and script paths. Mutating, confirm required.
- `deregister`: remove one registry entry, stale entries only. The conductor refuses deregistration unless the worker is desired stopped and the worker process is dead, so removal never orphans a running process. Mutating, confirm required.

An unknown verb, a malformed job, a missing confirm, or invalid arguments halt the conductor and log the reason. The watchdog restarts a halted conductor, and the halt reason remains in the conductor mailbox status file and the conductor log for the human to read.

The conductor monitor loop checks desired-running workers on a cadence. A dead worker restarts with backoff, restarts inside a window are capped, and a capped worker waits for the human instead of crash-looping. Every monitor action lands in the conductor log. Desired state persists in the registry, so recovery after a conductor restart needs no watchdog knowledge and no human decision.

The conductor spawns workers with an explicit PATH. Login-time startup environments provide a minimal PATH that names neither Homebrew nor per-user tool folders, and workers that run tools such as `gh` or `opencode` refuse to start under a minimal PATH after a machine restart. The conductor therefore builds the worker environment from configured tool folders first, standard system folders second, and the inherited PATH last, deduplicated. The tool folder list is configuration, with common macOS locations as documented defaults.

The conductor registers existing workers and manages worker lifecycle. The conductor does not write worker code and does not modify worker verb tables. Template building of new worker scripts inside the conductor is a possible later version, and the boundary is deliberate: lifecycle authority and code-writing authority stay separate.

## The watchdog: the root of trust

The watchdog is one Python process, standard library only, running perpetually with the machine. The watchdog knows exactly one conductor, from a small hand-edited configuration file: the conductor script path, the heartbeat file, the pid file, and the log file, plus cadence, stale threshold, restart backoff, and crash-loop cap. Unknown configuration fields are refused. The watchdog configuration has no registry field, because the registry belongs to the conductor and the watchdog must never grow registry knowledge through a configuration edit.

The watchdog contract with the conductor is narrow. The watchdog starts the conductor with a heartbeat file argument. The conductor rewrites the heartbeat file every few seconds, well inside the stale threshold. The conductor exits cleanly on SIGTERM, leaving workers running, and the next conductor re-adopts desired-running workers from the registry after pid guard verification.

The watchdog loop enforces three safety rules:

- **Pid-reuse guard.** Before any kill signal, the watchdog verifies the live process command line names the conductor script. A reused process identifier belonging to a stranger process is never signalled.
- **Crash-loop cap.** Conductor restarts inside a window are capped, with backoff between restarts. When the cap engages, the watchdog logs the cap and waits for the human.
- **Stale heartbeat restart.** A conductor that stays alive but stops heartbeating is restarted, because a live process is not the same as a healthy conductor.

Control is by owner-run commands that write one request file, which the watchdog loop consumes: `run`, `status`, `start-conductor`, `stop-conductor`, and `restart-conductor`. Stop is persistent: after `stop-conductor`, the watchdog leaves the conductor down across watchdog restarts until `start-conductor` or `restart-conductor`. Stopping the watchdog itself leaves the conductor running, and the next watchdog re-adopts the conductor from the pid file after verifying the process.

The watchdog changes rarely and only by the owner's hand. Changing watchdog code means the owner stops the watchdog, replaces the file, and starts the watchdog again. Perpetual running is earned by proof: the watchdog starts by hand first, the stop and start commands are proven by hand, and only then does the owner install login-time startup, through a LaunchAgent on macOS.

## Why the watchdog knows almost nothing

The watchdog is the root of trust for the whole system, and trust concentrates where change is rarest. A watchdog that knew the registry would need registry parsing, worker knowledge, and lifecycle logic, and every one of those features would be a reason to edit the root of trust. By checking one conductor heartbeat and nothing else, the watchdog stays small enough to read completely, stable enough to leave untouched between rare and deliberate changes, and simple enough that the watchdog's own failure modes can be named in the safety rules above. Lifecycle state lives in the conductor, where change is expected and where the registry makes state inspectable.

## Recovery behavior

Recovery composes from the three layers, and each layer recovers only the layer below:

1. A worker dies. The conductor monitor notices, restarts the worker with backoff, and caps repeated crashes. The audit trail shows the restart.
2. The conductor dies or halts. The watchdog notices the missing or stale heartbeat, restarts the conductor with backoff, and caps repeated crashes. The new conductor re-adopts desired-running workers from the registry and activates desired-running workers found dead. Workers keep running through a conductor restart, because the conductor exits leaving workers running.
3. The machine restarts. Login startup starts the watchdog, the watchdog starts the conductor, and the conductor restores the desired worker set from the registry. Desired-stopped workers stay down.

A capped crash loop at any layer waits for the human, with the reason in the relevant log. Recovery restores proven state, and recovery never invents new state.

## The platform adapter seam and Windows

The mailbox protocol is identical on every platform. Only the platform layer differs: process identity and liveness checks, detached spawning, stop escalation, tool discovery on the PATH, and login-time startup. Those operations sit behind a platform adapter seam, so a Windows implementation replaces the platform layer without forking the codebase or splitting the protocol.

Mailbox Runners is proven on macOS. Linux is expected to work and is unproven. Native Windows support is contributor-led through the [Windows adapter guide](contributing-windows.md), which inventories the POSIX assumptions, defines the adapter surface, and states acceptance criteria including a stranger-process refusal test and a clean-machine smoke test. Until a Windows adapter lands, the platform layer fails closed on Windows with a clear message instead of signalling processes unsafely.
