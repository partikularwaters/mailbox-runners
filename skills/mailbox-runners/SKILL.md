---
name: mailbox-runners
description: Operate Mailbox Runners fixed-verb mailbox workers: discover workers and verb catalogs, write numbered jobs atomically, read result evidence, respect human gates on mutating verbs, handle halts without bypassing them, install the runner family, and create new workers from the template. Use when a human asks to run tests, git checks, or bounded local work through mailbox runners, or to install or extend the runners.
---

# Mailbox Runners

Mailbox Runners lets an agent with file access run bounded local work through fixed verbs. The human writes the verbs and holds the gates. The agent invokes verbs, reads evidence, and reports only what the evidence shows. The full operating contract is `AGENTS.md` in the Mailbox Runners repository, the principles are the Verb Contract in `docs/principles.md`, and the file formats are specified in `docs/protocol.md`.

## Rules that never bend

1. Never invent a verb. A job names a verb from the worker's verb catalog. Work with no covering verb needs a new verb, and a new verb needs the human.
2. Never bypass a halt. A halted worker refused something. Read the halt reason in the mailbox `status.json` and `audit.log`, report the reason exactly, and wait for the human.
3. Never report success without the result file. Cite the worker, the job number, the verb, the exit code, and the log file name.
4. Never write a command line into a job. A job carries a verb name and validated arguments only.
5. Never put a secret in a job file. Mailbox files persist on disk.

## Discover before the first job

- Read the worker mailbox `status.json` and confirm the worker reports `idle` or `running` with a process identifier. The status timestamp records the last state change and is not a heartbeat, so an old timestamp on an idle worker proves nothing about liveness. A halted or stopped status means the worker is not accepting jobs. When liveness is in doubt, check the process through the operating system or a conductor `list` job, or write a read-only job and watch for the result.
- Read the worker `verbs.json` catalog file, where the worker ships one, or the worker README verb list, for the verb surface: names, arguments, mutating flags, and confirm requirements.
- List the mailbox `jobs/` folder and take the next job number after the highest existing number. Job numbers start at 001 per mailbox and are never reused.
- For conductor-managed workers, run a conductor `list` job first, then read each worker's own status file. Conductor verbs: `list`, `status`, `activate`, `stop`, `restart`, `register`, `deregister`. Mutating conductor verbs require `args.confirm` equal to the verb name.

## Write, wait, read

Write the job as one JSON object, `{"verb": "...", "args": {...}}`, with exactly the keys the catalog lists. Unknown keys halt the worker. Publish atomically: write `NNN.request.json.tmp`, then rename to `NNN.request.json` in the same `jobs/` folder.

One job at a time per worker. Poll for `NNN.result.json` about every half second, with a bounded total wait of the verb timeout plus thirty seconds. A wait that expires without a result file is reported as still running or stuck, with the status file contents. Read the result file, and read `NNN.log` whenever the summary cannot settle the outcome. Only then write the next job to that worker. Jobs to different workers may proceed in parallel.

A failed command is information: `"ok": false`, a nonzero exit code, output in the log, and the worker keeps looping. A halt is a refusal: unknown verb, malformed job, invalid arguments, missing confirm, fence violation, or timeout stops the worker with the reason in `status.json`. Report failures and halts differently, because the responses differ.

## Gates

Read verbs are free: git read verbs (`git-status`, `git-diff`, `git-diff-staged`, `git-log`, `git-branch`, `git-show`, `git-remote`, `git-stash-list`, `git-fetch`), verification verbs (`typecheck`, `lint`, `test`, `test-file`, `build`), conductor `list` and `status`, app runner read verbs (`inventory`, `db-status`, `route-check`, dev `status`), `repo-status` in the GitHub example, and `opencode-models` and `agy-models` in the agent example.

Mutating verbs need the human's approval of the exact action before the job is written: git write verbs (`commit`, `amend`, `push`, `checkout`, `restore`), act `activate`, conductor `activate`, `stop`, `restart`, `register`, and `deregister`, app runner mutating verbs (`dev` start and stop, `db-start`, `clicks`, `screenshot`, `battery`, each confirm-matched; a `clicks` job names flow ids only, never a selector, URL, or step), the GitHub example write verbs (`repo-create`, `repo-establish`, `repo-commit`, `repo-refresh-history`, `repo-scrub-history`, each confirm-matched with the repo name; the history verbs rewrite published history and force-push with lease only on approval of the exact removal, message, rewrite, and force push), and `opencode-run` and `agy-run` in the agent example. Exact approval names the specific files, message, branch, worker, prompt file, workdir, and model as the verb requires. Each mutating job carries `args.confirm` equal to the verb name. The confirm argument proves intent, not approval, and the confirm argument is not authentication.

Git specifics: the git runner is read-only by default, and write verbs require the owner to set `ENABLE_WRITE_VERBS = True` in the installed `git-runner.py`. Draft a commit from the actual `git-diff` output, show the human the exact file list and message, write the job only after approval as written, then read back the hash and the remaining `git-status`. Push is a separate verb and a separate approval, plain push only, never force. No merge, rebase, stash, tag, or branch creation verb exists.

Delegation specifics: `opencode-run` and `agy-run` take a prompt file under an allowlisted root, a workdir inside the allowlist, a model pattern, and a timeout; `agy-run` adds an effort level and runs plan mode only. The delegated agent's report is never evidence. Verify delegated work through repository runners and file reads.

## Install

Run `scripts/install-family.py` against the target repository. The installer refuses to overwrite existing runner files, and a refusal means stop and report. Adapt the verification CONFIG block to the repository stack from the repository's own command surface, using `examples/ver-configs/` where a table fits, and never invent a command the repository does not have. The owner starts `scripts/act-runner.py` by hand in a first install. Smoke-test in order: one `git-status` job, one verification verb, then reliance. A commit job is never a smoke test. Leave git write verbs disabled until the owner decides otherwise. For a repository with a user interface, the app runner is generated by the survey process in `docs/app-runner.md`: survey read-only, inventory the click surface, major flows only at install, ask the human before installing Playwright, CONFIG only, fixture proof before clicks.

## Restart after edits

Editing a child runner script takes effect through an act `activate` job for the target (`git`, `ver`, or `all`, with confirm), and the act runner compile-checks before replacing a healthy instance. Editing `act-runner.py` or `runner_core.py` needs the owner to restart the act runner by hand. State which case applies before asking the human to restart anything.

## Create a worker

Start from the design worksheet in `docs/creating-a-worker.md`: repeating work, verb list, absent verbs, mutating verbs with exact approvals, path fences, evidence, halt versus failure outcomes, and recovery behavior. Build from `templates/worker/`, write refusal tests (unknown verb, malformed job, unknown keys, path traversal, missing confirm, timeout, missing tool), prove the worker by hand with a read-only smoke job first, and register with the conductor only after the human approves the verb list.

## Report

Every report carries the evidence chain: worker, job number, verb, exit code, log file name. Quote halt reasons from `status.json`. When a fact cannot be established from result files, status files, or audit lines, say the fact is unestablished. Evidence over self-report applies to the agent first.
