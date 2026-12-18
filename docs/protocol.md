# Mailbox protocol specification

The mailbox protocol is the file format contract between a job writer (a human or an agent) and a worker process. The protocol is identical for every worker, for the conductor mailbox, and on every platform. This document specifies the protocol precisely enough to implement a job-writing client or a worker in another language. Machine-readable JSON Schemas for each format live in the `schemas/` folder: `schemas/job.schema.json`, `schemas/result.schema.json`, `schemas/status.schema.json`, `schemas/registry.schema.json`, and `schemas/verb-catalog.schema.json`. When this document and a schema disagree, the disagreement is a bug, and an issue reporting the disagreement is welcome.

## Mailbox layout

Each worker owns one mailbox folder. The runner family places mailboxes under `dev/agent-runner/` inside the repository, one mailbox per runner: `act/`, `git/`, and `ver/`. A single worker places the mailbox where the worker documentation states, commonly beside the worker script or under `dev/agent-runner/`. The conductor mailbox sits beside the conductor script.

```text
<mailbox>/
  jobs/
    001.request.json     job request, written by the job writer
    001.result.json      job result, written by the worker
    001.log              bounded job output, written by the worker
    002.request.json
    002.result.json
    002.log
  status.json            worker state, rewritten by the worker
  audit.log              append-only event lines
  STOP                   stop request file, created by owner or conductor
```

Mailbox folders are runtime state and belong in `.gitignore`. Job files, result files, logs, status files, and audit logs never enter version control, because mailbox files record one machine's work history and may quote local paths and command output.

## Job requests

A job request is a file named `NNN.request.json` in the `jobs/` folder. The number `NNN` is a zero-padded sequence number of at least three digits, starting at 001 in each mailbox and increasing by one per job. Job numbers are never reused within a mailbox, because the numbered sequence is the audit history. A job writer discovers the next number by listing the `jobs/` folder and taking one more than the highest existing number.

The request file contains one JSON object. The object carries a `verb` key, and the object carries an `args` key whenever the verb takes arguments:

```json
{"verb": "git-status", "args": {}}
```

- `verb` is a string naming one fixed verb from the worker's verb catalog.
- `args` is an object carrying the verb's arguments. The `args` key may be omitted only when the verb takes no arguments, and writers should include `"args": {}` for uniformity.

Unknown top-level keys halt the worker. Unknown argument keys halt the worker. A job never carries a command line, an environment, a working directory override, or a timeout override unless the verb catalog lists that argument explicitly. Secrets never belong in job files, because job files persist on disk.

### Atomic publication

The job writer publishes a job atomically: the writer writes `NNN.request.json.tmp` in the `jobs/` folder, flushes and closes the temporary file, then renames the temporary file to `NNN.request.json` in the same folder. Rename within one folder is atomic on supported platforms, so the worker observes either no job or a complete job. Writing directly to `NNN.request.json` is a protocol violation, because the worker could poll mid-write and halt on a truncated job file.

### One job at a time

The worker executes one job at a time, in number order, and skips numbers that already have a result file. The job writer writes one job, waits for the result file, reads the result file, and only then writes the next job to that worker. Jobs to different workers may proceed in parallel, because each worker owns a separate mailbox and a separate sequence.

## Job results

The worker answers each executed job with `NNN.result.json` and `NNN.log` in the `jobs/` folder.

```json
{
  "id": "001",
  "verb": "git-status",
  "ok": true,
  "exit_code": 0,
  "error": null,
  "started_at": "2026-12-18T09:00:00+00:00",
  "finished_at": "2026-12-18T09:00:01+00:00",
  "duration_s": 0.4,
  "summary": "On branch main, working tree clean",
  "log": "001.log"
}
```

- `id` is the job number as a string, matching the file name.
- `verb` echoes the requested verb.
- `ok` is true exactly when the verb completed with exit code 0.
- `exit_code` is the command exit code, or null when no exit code exists, such as after a timeout.
- `error` is null on success, or a short error string on failure.
- `started_at` and `finished_at` are ISO 8601 timestamps with timezone.
- `duration_s` is the elapsed seconds, rounded to one decimal place.
- `summary` is a short human-readable digest of the output.
- `log` names the log file holding the bounded full output.

The log file `NNN.log` holds the verb output as plain text, bounded to a documented maximum size, with color codes disabled at the source. Multi-step verbs, such as `commit`, record each step in the log in execution order and stop at the first failing step, so a commit whose staging step fails never reaches the commit step.

### Failed command versus halt

A failed command is a normal result. Red tests, lint errors, and a rejected commit produce a result file with `"ok": false`, a nonzero exit code, and the output in the log file, and the worker continues to the next job.

A halt is a refusal, and a halt stops the worker. The worker halts on an unknown verb, a malformed request file, a request that is not a JSON object, arguments that are not an object, unknown keys, invalid argument values, a missing or wrong confirm argument, a path that resolves outside the fence, and a verb timeout. On halt, the worker writes the halt reason into `status.json`, appends the halt to `audit.log`, and exits. A timeout also writes a result file recording the timeout before the halt, so the job writer waiting on the result file is never left waiting forever. Restarting a halted worker is a human decision made after reading the halt reason.

## Status file

The worker rewrites `status.json` in the mailbox root on every state change:

```json
{
  "runner": "git-runner",
  "state": "idle",
  "current_job": null,
  "updated_at": "2026-12-18T09:00:01+00:00",
  "pid": 12345,
  "detail": ""
}
```

- `runner` names the worker that owns the mailbox.
- `state` is one of `idle`, `running`, `halted`, or `stopped`.
- `current_job` names the running job number while the state is `running`, and the `current_job` field is null otherwise.
- `pid` is the worker process identifier.
- `detail` carries the running verb, the halt reason, or the stop reason, as the state requires, and the `detail` field is an empty string when no detail applies.
- `updated_at` is an ISO 8601 timestamp with timezone.

A job writer reads `status.json` before the first job of a session. The `updated_at` timestamp records the last state change, and the timestamp is not a heartbeat, so an old timestamp on an `idle` worker is normal and proves nothing about liveness either way. A `halted` state or a `stopped` state means the worker is not accepting jobs, and the job writer reports the state instead of writing a job into a dead mailbox. When liveness is genuinely in doubt, the job writer checks the process identifier through the operating system or through a conductor `list` job, or writes a read-only job and watches for the result file. The status file also serves as the single-instance guard: a starting worker refuses to start when the status file shows a running worker with a live process identifier.

## Audit log

The worker appends one line per event to `audit.log` in the mailbox root. Job lines record the job number, the verb, the exit code, and the duration. Lifecycle lines record start, stop, and halt events with reasons. The audit log is append-only from the worker's side, and the audit log plus the numbered job files reconstruct the mailbox history for a human reviewer.

## STOP file

Creating a file named `STOP` in the mailbox root asks the worker to stop. The worker checks for the STOP file between jobs, finishes no new job after seeing the STOP file, writes a `stopped` status, and exits. The STOP file is the graceful stop path on every platform, and the conductor and the owner both use the STOP file before any signal escalation. Removing the STOP file is part of restarting the worker, and activation tooling handles the removal.

## Verb catalog format

Workers built from the template ship a `verbs.json` catalog file so that a job writer can discover the verb surface from a machine-readable file instead of reading worker code. The catalog lists the worker name and one entry per verb:

```json
{
  "worker": "git-runner",
  "verbs": [
    {
      "name": "git-status",
      "mutating": false,
      "confirm": false,
      "args": {},
      "description": "Porcelain status with branch, plus the last five commits."
    },
    {
      "name": "commit",
      "mutating": true,
      "confirm": true,
      "args": {
        "files": {"type": "array", "items": {"type": "string"}, "required": true},
        "subject": {"type": "string", "required": true},
        "body": {"type": "string", "required": false},
        "trailer": {"type": "string", "required": false},
        "confirm": {"type": "string", "required": true}
      },
      "description": "Stage exactly the listed files and commit with exactly the listed message. Requires the write opt-in flag."
    }
  ]
}
```

The catalog is descriptive, and the worker remains the enforcement point: a catalog that promises a verb the worker refuses is a bug in the catalog, and a worker that accepts a verb the catalog omits is a bug in the worker. The schema for the catalog format is `schemas/verb-catalog.schema.json`.

## Conductor registry format

The conductor registry, `registry.json` beside the conductor script, records every worker and each worker's desired state:

```json
{
  "workers": [
    {
      "name": "example-app",
      "kind": "family",
      "root": "/path/to/example-app",
      "script": "/path/to/example-app/scripts/act-runner.py",
      "mailboxes": {
        "act": "/path/to/example-app/dev/agent-runner/act",
        "git": "/path/to/example-app/dev/agent-runner/git",
        "ver": "/path/to/example-app/dev/agent-runner/ver"
      },
      "desired": "stopped",
      "pid": null,
      "restart_times": []
    }
  ]
}
```

A family worker lists `act`, `git`, and `ver` mailboxes. A single worker lists one `main` mailbox. Desired state starts as `stopped` at registration, and nothing activates until an `activate` job says so. The live registry contains real local paths and never enters version control; repositories ship an example registry with placeholder paths. The schema is `schemas/registry.schema.json`.

## Implementing a client or a worker

A client implementation needs five behaviors: discover the next job number, publish the job atomically, poll for the result file with a bounded wait, read the result and log files, and surface halts from the status file. A worker implementation needs the mirror behaviors: poll the jobs folder, validate strictly and halt on refusal cases, run verbs as argument lists with no shell and with timeouts, write bounded logs and result files, maintain the status file, and append audit lines. The schemas in `schemas/` pin the file formats for both directions, and the refusal cases in this document pin the halt behavior. A conforming implementation in any language interoperates with the shipped workers through the mailbox alone.
