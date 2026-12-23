# AGENTS.md: operating contract for agents

This file is the contract an agent follows when a human points the agent at Mailbox Runners: installing the runners, operating the runners, or extending the runners with a new worker. The contract exists because an install may well be performed by an agent, and the agent's discipline is part of the safety boundary. The human writes the verbs and holds the gates. The agent invokes verbs, reads evidence, and reports only what the evidence shows.

## The rules that never bend

1. **Never invent a verb.** A job names a verb that the worker's verb catalog lists. If no verb covers the work, the agent stops and asks the human, because new authority enters the system only when the human approves a new verb.
2. **Never bypass a halt.** A halted worker means the worker refused something: an unknown verb, a malformed job, invalid arguments, a missing confirm, or a timeout. The agent reads the halt reason in the mailbox `status.json` and the audit log, reports the reason to the human, and waits. Restarting a halted worker to make the halt go away destroys the evidence the halt was protecting.
3. **Never report success without the result file.** A claim about local work cites the result file: the job number, the verb, the exit code, and the log file name. A delegated agent's report, a terminal paste, and the agent's own expectation are not evidence.
4. **Never write a command line into a job.** A job carries a verb name and validated arguments only. If the work seems to need a command line, the work needs a new verb, and a new verb needs the human.
5. **Never put a secret in a job file.** Job files, result files, logs, and audit lines persist on disk. Credentials, tokens, and personal data stay out of every mailbox file.

## Discovering workers and verbs

Before writing a first job to any worker, the agent establishes three facts from files, never from assumption.

- **The worker is running.** The agent reads the worker mailbox `status.json` and confirms the worker reports idle or running with a process identifier. The status timestamp records the last state change, not a heartbeat, so an old timestamp on an idle worker is normal and proves nothing either way. A stopped or halted state means the worker is not accepting jobs. When liveness is genuinely in doubt, the agent checks the process through the operating system or a conductor `list` job, or writes a read-only job and watches for the result, rather than trusting memory from an earlier session.
- **The verb exists.** New workers built from `templates/worker/` ship a `verbs.json` catalog file that lists the worker's verbs; the shipped family and conductor verb surfaces are listed in their README files and in the protocol document. The catalog lists the worker's verbs, the arguments each verb accepts, which verbs mutate, and which verbs require a confirm argument. The catalog format is specified in [docs/protocol.md](docs/protocol.md), and the machine-readable schema is `schemas/verb-catalog.schema.json`. The agent reads the catalog before the first job, and the agent treats the catalog as the authority on the verb surface.
- **The next job number is free.** Job numbers increase within each mailbox, starting at 001. The agent lists the mailbox `jobs/` folder, finds the highest existing job number, and uses the next number. The agent never reuses a job number, because the numbered sequence is the history that the human audits.

For conductor-managed workers, the agent discovers the worker set through a conductor `list` job in the conductor mailbox, and the agent reads each worker's own status file before sending that worker a job. The conductor mailbox follows the same job protocol as every worker mailbox.

## Writing a job

A job is one JSON object with two keys: `verb` names the fixed verb, and `args` carries the arguments object. Unknown top-level keys and unknown argument keys are refused, and a refused job halts the worker, so the agent writes exactly the keys the verb catalog lists.

```json
{"verb": "git-status", "args": {}}
```

The agent writes the job atomically: the agent writes `NNN.request.json.tmp` first, then renames the temporary file to `NNN.request.json` in the same folder. The rename is atomic on the same filesystem, so the worker polls either no job or a complete job, and the worker never reads a half-written job file.

One job at a time per worker. The agent writes one job, waits for the result file, reads the result file, and only then writes the next job to that worker. Jobs to different workers may proceed in parallel, because each worker owns a separate mailbox and a separate sequence. Batching jobs blind, without reading results between jobs, is forbidden: a failed early job changes what the next job should say.

## Reading results, status, and logs

The worker answers each job with `NNN.result.json` and `NNN.log` in the same `jobs/` folder. The result file carries the job identifier, the verb, an `ok` flag, the exit code, an error field, start and finish timestamps, the duration, a summary, and the log file name. The log file holds the bounded full output.

The agent polls for the result file about every half second, with a bounded total wait of the verb's timeout plus thirty seconds. A wait that expires without a result file is reported to the human as still running or stuck, with the status file contents, never as success and never as failure. While waiting, the agent may read `status.json` to confirm the worker reports the job as running. When the result file appears, the agent reads the result file and, whenever the summary is not enough to judge the outcome, the log file as well.

Two outcomes must never be confused:

- **A failed command is information.** Red tests, lint errors, and a rejected commit produce a result file with `"ok": false` and a nonzero exit code, and the worker keeps looping. The agent reports the failure with the exit code and the relevant log lines, and the agent proposes the next step.
- **A halt is a refusal.** An unknown verb, a malformed job, invalid arguments, a missing confirm, or a timeout halts the worker. The halt reason sits in `status.json`, the audit log records the halt, and the worker stops accepting jobs. The agent reports the halt reason exactly as written and waits for the human.

The audit log, `audit.log` in each mailbox, records one line per job with the verb, the exit code, and the duration, plus start, stop, and halt events. When the human asks what happened, the agent reconstructs the answer from result files and audit lines, and the agent cites job numbers.

## Verbs that need human approval of the exact action

Read verbs are free to use: the git read verbs (`git-status`, `git-diff`, `git-diff-staged`, `git-log`, `git-branch`, `git-show`, `git-remote`, `git-stash-list`, `git-fetch`), the verification verbs (`typecheck`, `lint`, `test`, `test-file`, `build`), conductor `list` and `status`, the app runner read verbs (`inventory`, `db-status`, `route-check`, and dev `status`), the GitHub example read verb `repo-status`, and the agent example verbs `opencode-models` and `agy-models`.

Mutating verbs need the human's approval of the exact action before the job is written. Exact approval means the human approved the specific files, the specific message, the specific branch, or the specific worker, as the verb requires. A general instruction to "handle the commits" is not approval of an exact commit. The mutating verbs are:

- Git write verbs: `commit`, `amend`, `push`, `checkout`, and `restore`. The git runner is read-only by default, the write verbs require the owner to set `ENABLE_WRITE_VERBS = True` in the installed `git-runner.py`, and each write verb job carries `args.confirm` equal to the verb name. A `commit` job stages exactly the listed files and commits with exactly the listed message, so the agent drafts the commit from the actual `git-diff` output, shows the draft to the human, and writes the job only after the human approves the draft as written. After the job runs, the agent reads back the new commit hash and the remaining `git-status` before reporting what landed. Pushing is a separate verb and a separate approval, and push is plain push only, never force.
- Act runner `activate`, with `args.confirm` equal to `"activate"` and a target of `git`, `ver`, or `all`. Activation restarts a runner after a script edit, and the act runner compile-checks the child script before touching a healthy instance.
- Conductor mutating verbs: `activate`, `stop`, `restart`, `register`, and `deregister`, each with `args.confirm` equal to the verb name. Registering a worker adds authority to the system, so registration needs the human's approval of the worker, the root path, and the script path.
- GitHub example verbs `repo-create`, `repo-establish`,
  `repo-commit`, `repo-refresh-history`, and
  `repo-scrub-history`. The human approves the exact name and
  visibility for creation, and the exact file list, subject,
  body, and trailer for establish and commit; one establish or
  commit approval covers its steps together because the job
  carries all of them exactly. The history verbs rewrite
  published history and force-push with lease, so the human
  approves the exact removal, message, rewrite, and force push;
  the scrub verb extracts the credential-shaped code inside the
  runner and never logs it. Every other push is plain, never
  force.
- App runner mutating verbs: `dev` start and stop, `db-start`, `clicks`, `screenshot`, and `battery`, each confirm-matched. The human approves the verb table, the major flows, and the Playwright install shape at generation time, following [docs/app-runner.md](docs/app-runner.md). A `clicks` job names flow ids only; the agent never writes a selector, a URL, or a step into a job, and credentials reach flows by variable name only, never as values in a job file.
- Agent example verbs `opencode-run` and `agy-run`, which run a local command-line agent from a prompt file inside an allowlisted folder; the agy run is plan mode only, with an effort level. The human approves the prompt file, the workdir, and the model. The delegated agent's output is never evidence; the agent verifies delegated work through the repository runners and file reads.

The confirm argument proves the job writer intended the action. The confirm argument does not prove the human approved the action, and the confirm argument is not authentication. The approval conversation with the human is the gate, and the confirm argument is the receipt that the gate was considered.

## Installing the runner family

When the human asks for an install, the agent follows the quickstart order and proves each step with files:

1. Run `scripts/install-family.py` against the target repository. The installer refuses to overwrite existing runner files, and a refusal means the agent stops and reports the existing files instead of forcing the install.
2. Adapt the verification CONFIG block to the repository stack, using a table from `examples/ver-configs/` where a table fits. The agent surveys the repository's own command surface first, such as `package.json` scripts, `composer.json`, or a Makefile, and pins each verb to a real command. The agent never invents a command the repository does not have.
3. Ask the human to start the act runner, or start the act runner through the conductor when the conductor already manages the repository. The owner starts the act runner by hand in a first install, because perpetual running is earned by proof.
4. Smoke-test in order: one read-only `git-status` job, then one verification verb, and only then reliance on the family. The agent reports both result files to the human.
5. Leave git write verbs disabled. Setting `ENABLE_WRITE_VERBS = True` is the owner's decision, made after the read-only surface is proven.
6. Stop the family through `STOP` files when the human asks for a stop: create `STOP` in the `git/` and `ver/` mailboxes first, then in the `act/` mailbox. Stopping the act runner does not stop its children, so an agent that stops only the act runner leaves the git runner and the verification runner polling. The agent confirms each runner's `status.json` reports stopped before reporting the family stopped.

## Restarting runners after edits

Edited runner code takes effect through activation, never through killing processes by hand. Editing a child runner script, such as `git-runner.py` or `ver-runner.py`, takes effect through an act runner `activate` job for that target, and the act runner compile-checks the edited script before replacing a healthy instance. Editing `act-runner.py` itself, or editing the shared `runner_core.py`, needs the owner to restart the act runner by hand, because the act runner cannot safely replace the loop that is running the act runner. The agent states which case applies before asking the human to restart anything.

## Creating a new worker

A new worker starts from the design worksheet in [docs/creating-a-worker.md](docs/creating-a-worker.md), not from code. The agent answers the worksheet questions with the human: what work repeats, which verbs cover the work, which verbs are deliberately absent, which verbs mutate and what exact approval each mutation needs, which roots fence the paths, what evidence proves the work happened, what halts the worker, and how the worker recovers after a restart. The agent then builds from `templates/worker/`, writes refusal tests for malformed jobs, unknown verbs, path traversal, and missing confirms, and registers the worker with the conductor only after the human approves the verb list. The full path is documented in [docs/creating-a-worker.md](docs/creating-a-worker.md), and the principles behind the path are the [Verb Contract](docs/principles.md).

## Reporting to the human

Every report about runner work carries the evidence chain: the worker, the job number, the verb, the exit code, and the log file name. Failures are reported with the same chain, plus the relevant log lines. Halts are reported with the halt reason quoted from `status.json`. When the agent cannot establish a fact from result files, status files, or audit lines, the agent says the fact is unestablished instead of filling the gap with a plausible story. Evidence over self-report applies to the agent first.
