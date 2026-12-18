# Security: the threat model in plain words

Mailbox Runners reduces the authority an agent holds over a local machine by replacing a general shell with a reviewed verb list. The reduction has stated limits: verbs run with the full permissions of the user account that started the worker, job writers are not authenticated, and mailbox access stays local to the machine. This document states what the runners protect, what the runners do not protect, and where the human's care remains the security boundary. Read this document before enabling any mutating verb.

## The core fact: mailbox write access is authority

Any person or program that can write into a mailbox folder can invoke every verb that the worker exposes. The mailbox folder is therefore a capability, in the same way a shell prompt is a capability, only narrower. Protect mailbox folders with the same care as the work the verbs perform: keep mailbox folders inside the repository or worker folder they serve, keep mailbox folders out of shared or synced locations unless every writer to the shared location is trusted with the verb list, and review the verb list whenever a new writer gains mailbox access.

The practical consequence deserves emphasis. Granting an agent file access to a repository that contains runner mailboxes grants the agent the verb list. That grant is the intended use, and the grant is safe exactly to the extent that the verb list is safe. A read-only verb list makes the grant read-only in effect. A verb list with commit and push verbs makes the grant a history-writing grant, gated by approval discipline and by the confirm argument, and by nothing else.

## The confirm argument is an intent gate, not authentication

Mutating verbs require a confirm argument equal to the verb name. The confirm argument proves the job writer intended the action and considered the gate. The confirm argument does not identify the job writer, does not prove a human approved the action, and does not stop a malicious or confused job writer who can write the confirm argument as easily as any other argument. Human approval of the exact action, given in conversation before the job is written, is the real gate. The confirm argument is the receipt that the gate was considered, and tooling that treats the confirm argument as authentication misunderstands the design.

## What the runners enforce

- **Fixed verbs only.** A job names a verb from the worker's catalog and validated arguments. A job never carries a command line, and commands run as argument lists with no shell, so argument values cannot inject shell syntax.
- **Strict validation, fail closed.** Unknown verbs, malformed jobs, unknown keys, invalid argument values, and missing confirms halt the worker with a logged reason. The worker never guesses intent.
- **Path fences.** Path arguments resolve inside an allowlisted root after full path resolution, so traversal segments and symbolic links cannot talk a verb out of the fence. The verification `test-file` verb, the git file list verbs, and the agent example workdir allowlist all enforce fences.
- **Git write opt-in.** The git runner is read-only by default. Write verbs require an owner-enabled flag in the runner plus a confirm argument plus human approval of the exact action. Push is plain push only, never force, and there is no merge, rebase, stash, tag, or branch creation verb at all.
- **Pid-reuse guard.** Before any kill signal, the watchdog and the conductor verify the live process command line names the expected script. A stranger process holding a recycled process identifier is never signalled.
- **Timeouts and bounded logs.** Every verb runs with a timeout, a timeout halts the worker after recording the timeout result, and job logs are size-bounded so a noisy command cannot fill the disk through the mailbox.
- **Crash caps.** Worker and conductor restarts back off and cap, so a broken worker waits for the human instead of crash-looping against the machine.
- **Evidence files.** Numbered requests, results with exit codes, logs, status files, and audit lines make every invocation inspectable after the fact. Detection is part of the security boundary, because misuse through the mailbox leaves a numbered record.

## What the runners do not protect against

- **A malicious or compromised job writer with mailbox access.** The writer can invoke the whole verb list, including mutating verbs with correct confirm arguments. The defense is a small verb list, read-only defaults, mailbox folder hygiene, and human approval discipline for exact actions.
- **A verb that is itself dangerous.** A verb runs with the full permissions of the user account that started the worker. A verb that deletes files, deploys code, or calls a production API carries that power into every job. Verb design is security design: prefer read verbs, fence paths tightly, require confirm arguments for mutation, and leave destructive operations without verbs entirely.
- **Secrets in mailbox files.** Job files, result files, logs, and audit lines persist on disk and quote command output. A secret placed in a job argument, or printed by a verb into a log, sits in the mailbox until a human cleans the mailbox. Secrets never belong in job files, and verbs should avoid printing credentials.
- **The delegated agent in the agent example.** The `opencode-run` verb runs a local command-line agent inside an allowlisted folder, and the delegated agent holds whatever authority the delegated agent's own configuration grants inside that folder. The allowlist fences the workdir and the prompt file, and the fence does not sandbox the delegated agent. Verify delegated work through repository runners, and treat the delegated agent's report as a claim.
- **Other local processes and other user accounts.** Mailbox Runners assumes the user account is trusted. A process running as the same user can write mailboxes, edit runner scripts, and read result files, and no mailbox design changes that fact.
- **Supply chain risk in verb commands.** A verification verb runs the repository's own test and build commands, and those commands run repository code, including dependency install scripts and test fixtures. Running the verification battery on an untrusted repository is running untrusted code, with or without Mailbox Runners.

## Configuration as a security surface

Runner configuration decides authority, so configuration deserves review like code. The git runner `ENABLE_WRITE_VERBS` flag, the verification CONFIG block, the agent example `agent.json` allowlist configuration, the conductor registry, and the watchdog configuration each define part of the boundary. Live configuration contains real local paths and stays out of version control. Example configuration ships with placeholder paths. A change to live configuration that widens a fence or enables a write verb is a security decision, and the change should be made by the owner, deliberately, with the verb list re-read afterward.

The agent example worker refuses to start without an allowlist configuration file. Fail closed applies to configuration too: a worker that cannot establish the fence does not run unfenced.

## Platform notes

Mailbox Runners is proven on macOS. Linux is expected to work and is unproven. Native Windows support is contributor-led through the [Windows adapter guide](contributing-windows.md), and the platform layer fails closed on Windows until an adapter lands, rather than signalling processes with POSIX assumptions. The Windows guide treats process identity as the safety-critical slice, because the never-signal-a-stranger rule must hold on Windows exactly as the rule holds on macOS.

## Reporting security issues

Report a suspected vulnerability through the route in [SECURITY.md](../SECURITY.md). A report that includes a job file, a result file, and the verb catalog entry involved gives the maintainer everything needed to reproduce the issue.
