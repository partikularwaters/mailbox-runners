# Many repositories under one conductor

**Label: proven** in the author's daily setup.

## The problem

One repository with a runner family is easy to start by hand. Ten repositories, each with a family or a single worker, turn hand-starting into a ritual: which workers are running, which workers should be running, which worker died during the night, and what comes back after a machine restart. The human needs one registry, one desired state per worker, and one place to ask for status.

## The actors

- The **human** approves registrations and reads conductor status.
- The **agent** writes conductor jobs and worker jobs, and reports from result files.
- The **conductor** owns the registry, activates and stops workers, monitors desired-running workers, and restores the desired set after restarts.
- The **watchdog** checks the conductor heartbeat and restarts the conductor when the conductor dies or stops heartbeating.

## The worker and its verbs

The conductor verbs are `list`, `status`, `activate`, `stop`, `restart`, `register`, and `deregister`, written as jobs in the conductor mailbox under the same protocol as worker mailboxes. Mutating conductor verbs require a confirm argument equal to the verb name. Each registry entry names the worker, the kind (family or single), the root folder, the script path, the mailbox paths, the desired state, and restart history. Desired state starts stopped at registration, and nothing activates until an activate job says so.

## Where the human gate sits

The gate sits at registration and at desired-state changes. Registering a worker adds authority to the system, so the human approves the worker name, the root, the script, and the verb list before the register job is written. Activation and stopping are routine operations inside the approved set, and deregistration refuses unless the worker is desired stopped and the worker process is dead, so removal never orphans a running process.

## Example job and result

The agent asks for the whole picture with one read job:

```json
{"verb": "list", "args": {}}
```

The conductor result log lists every registered worker with desired state, process identifier, and live status:

```text
example-app        family  desired=running  pid=41203  idle
docs-site          family  desired=running  pid=41240  idle
notes-archive      single  desired=stopped  pid=null   stopped
```

Activating one worker is one gated job:

```json
{"verb": "activate", "args": {"worker": "notes-archive", "confirm": "activate"}}
```

The conductor compile-checks the worker script, starts the worker detached with an explicit PATH, and confirms the worker status file reports idle with the new process identifier before answering the job.

## The evidence the human checks

The human checks the conductor `list` result against the registry, the conductor log for monitor actions and restart reasons, and each worker's status file and audit log for domain-level history. After a machine restart, the human checks one `list` result: desired-running workers alive, desired-stopped workers down, and any capped worker named with the cap reason in the conductor log.

## Limits

The conductor manages lifecycle and never writes worker code, so a new worker still starts from the template and the design worksheet. The registry is one file on one machine, and multi-machine supervision is outside the design. A worker whose required tool is missing from the configured PATH crashes, backs off, reaches the cap, and waits, and the waiting is deliberate: the cap converts a configuration error into a visible stopped worker instead of a restart storm.
