# Overnight work with recovery

**Label: proven in part.** The watchdog, conductor, and worker recovery behavior is proven through restart and crash handling in the author's daily setup. Long unattended overnight agent runs remain a working practice under observation.

## The problem

Useful local work runs while the human sleeps: long test batteries, delegated agent runs, and verification passes over large change sets. Unattended work fails in unattended ways: a worker crashes, a conductor dies, the machine restarts for an update, or a broken worker crash-loops until morning. The human needs recovery that restores proven state without a human, caps that convert repeated failure into a visible stopped state, and logs that reconstruct the night.

## The actors

- The **human** sets desired state before sleeping and reads the evidence in the morning.
- The **watchdog** starts at login, checks the conductor heartbeat, and restarts the conductor with backoff and a crash cap.
- The **conductor** restores desired-running workers from the registry, monitors workers, and caps worker crash loops.
- The **workers** execute jobs, write result files, and keep audit logs through the night.

## The worker and its verbs

The verbs are the ordinary verbs of each worker, plus the conductor lifecycle verbs `list`, `status`, `activate`, `stop`, and `restart`. The overnight property comes from supervision rather than from special verbs: desired state in the registry, heartbeat checking in the watchdog, backoff and caps in both supervision layers, and the pid-reuse guard before every signal.

## Where the human gate sits

The gate sits before the night and after the night. Before the night, the human approves the work plan, the verb surface, and the desired state, and mutating work queued for the night carries the same exact approvals as mutating work queued for the afternoon. During the night, caps and halts convert surprises into stopped states instead of improvisations. After the night, the human reads result files and audit logs before trusting any overnight claim.

## Example job and result

Before sleeping, the human confirms the desired set with one conductor read job:

```json
{"verb": "list", "args": {}}
```

The morning `list` result, read beside the conductor log, shows which workers recovered, which workers capped, and which workers never stopped. A worker that capped during the night appears desired-running with no live process, and the conductor log carries the crash sequence and the cap reason with timestamps.

## The evidence the human checks

The human checks the conductor log for restart and cap events, each worker audit log for the job sequence, and result files for every overnight claim. A machine restart during the night leaves a recognizable signature: watchdog start, conductor start, worker recovery, and job numbers continuing from the pre-restart sequence. Gaps in the sequence, capped workers, and halted mailboxes each name a decision the human makes in the morning.

## Limits

Recovery restores proven state and never invents new state, so work that needs fresh judgment waits for the human. A capped worker does no work until the human intervenes, by design. Power loss, disk exhaustion, and operating system updates that change login behavior sit outside the supervision layers. Overnight delegation to a local agent inherits the delegation limits in [cli-agent-delegation.md](cli-agent-delegation.md): the allowlist fences the workdir, the delegated agent is not sandboxed, and morning verification through repository runners settles what the night actually produced.
