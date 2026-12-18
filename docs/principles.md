# The Verb Contract: principles of Mailbox Runners

The Verb Contract is the set of twelve principles that govern Mailbox Runners. The contract exists so that a human or an agent designing a new use case can reason from shared rules instead of taste, and so that a reviewer can check a contribution against named principles instead of negotiating each decision from scratch. Each principle below states the rule, the reasoning behind the rule, and one concrete example from the shipped workers.

## 1. Authority is a verb list, not a shell

A job names one fixed verb and validated arguments, and a job never carries a command line. Commands run as argument lists with no shell, so argument values cannot smuggle shell syntax into execution. The reasoning is about the size of the authority being granted: a shell grants every command the user account can run, while a verb list grants exactly the operations the human reviewed in advance. A reviewer can read a verb list whole at one sitting, because the verb list is short and each verb names one operation. A shell has no equivalent list to review, because a shell accepts commands the reviewer has never seen.

Example: the verification runner exposes `typecheck`, `lint`, `test`, `test-file`, and `build`. An agent that wants the test suite run writes `{"verb": "test", "args": {}}`, and the verification runner runs the test command that the repository pinned in the verification CONFIG block. The agent cannot turn the `test` verb into an arbitrary command, because the job format has no field that carries a command.

## 2. The human writes the verbs; the agent invokes the verbs

New authority enters the system when the human approves a new verb, and new authority never enters the system when an agent composes a new command. The reasoning is about where judgment sits: designing a verb requires deciding what the verb may touch, what the verb must refuse, and what evidence the verb leaves, and those decisions belong to the human who owns the machine and the consequences. The agent's skill is exercised in choosing among approved verbs and in drafting exact actions for approval, not in expanding the verb surface.

Example: merge, rebase, and branch creation have no verbs in the git runner. The absence is deliberate, because merges and branch surgery are judgment-heavy operations that the owner performs directly. An agent that needs a merge asks the human, and the asking is the system working as designed.

## 3. One worker, one domain, one mailbox

A worker owns one kind of work, one mailbox folder, and one job sequence. The reasoning is reviewability and blast radius: a small verb list can be reviewed completely, a single mailbox gives one ordered history for the domain, and a halt in one worker stops one domain instead of stopping every domain at once. Splitting by domain also splits by risk, so a read-only inspection worker and a commit-writing worker never share a mailbox or a verb list.

Example: the runner family splits into the act runner, the git runner, and the verification runner, each with a mailbox under `dev/agent-runner/`. A long test run in the verification mailbox does not block a `git-status` job in the git mailbox, and a halted verification runner leaves git questions answerable.

## 4. Read verbs are free; mutating verbs are gated

A read verb changes nothing and needs no approval beyond the standing decision to run the worker. A mutating verb carries a confirm argument equal to the verb name, and the human approves the exact action, with exact files and exact words, before the job is written. The reasoning is that friction should sit where consequences sit: reading status a hundred times a day should cost nothing, and changing git history should cost one explicit human decision every time. The confirm argument is the receipt that the gate was considered, and the confirm argument is not authentication.

Example: `git-status` runs freely, while `commit` requires the owner-enabled opt-in flag, a confirm argument, and the human's approval of the exact file list and commit message. The commit verb stages exactly the listed files, so approval of the file list is approval of the whole change set, with no staging surprises.

## 5. Fail closed

An unknown verb, a malformed job, invalid arguments, an unknown argument key, a missing confirm, or a timeout halts the worker and logs the reason. The worker never improvises around a halt, and the agent never restarts a halted worker to make the halt disappear. The reasoning is that a refusal is information about a broken assumption, and improvising past a refusal converts a visible broken assumption into invisible wrong work. A failed command is different from a refusal: red tests and lint errors are normal results, the result file records the failure, and the loop continues.

Example: a job naming the verb `tests` when the catalog lists `test` halts the verification runner. The halt looks strict until the alternative is considered: a worker that guesses the intended verb will eventually guess wrong on a mutating verb, and the guess will execute.

## 6. Paths stay inside the fence

Every path argument resolves inside an allowlisted root before anything runs, and a path that traverses outside the root is refused. The reasoning is that path arguments are the most common route from bounded authority to unbounded authority: a verb that accepts an arbitrary path is a verb that can read or write anywhere the user account can reach. The fence converts path arguments from a general capability into a scoped one, and the fence is checked after path resolution, so symbolic links and `..` segments cannot talk the worker out of the root.

Example: the verification verb `test-file` accepts a repository-relative path, resolves the path, and refuses the job when the resolved path leaves the repository or when the file does not carry a test suffix. The agent can run one test file, and the agent cannot point the test verb at a script elsewhere on the disk.

## 7. Evidence over self-report

Every job leaves a numbered request file, a result file with an exit code, a bounded log file, a status file, and an audit line. A claim about local work cites those files. The reasoning is that agents, delegated agents, and humans all produce confident reports that occasionally diverge from reality, and the divergence is undetectable without an independent record. The mailbox sequence is that independent record: the request shows what was asked, the result shows what happened, and the audit log shows the order.

Example: when a delegated command-line agent reports that a fix is complete, the report settles nothing. The verification runner runs the test verb, the git runner shows the diff, and the two result files settle the question. The delegated agent's report is a claim awaiting evidence, exactly like any other claim in the system.

## 8. One job at a time, written atomically

Jobs are numbered, written to a temporary name, renamed into place, executed one at a time per worker, and read back before the next job is issued to that worker. The reasoning covers three failure modes at once: the atomic rename prevents the worker from reading a half-written job, the one-at-a-time rule prevents jobs from racing each other inside one domain, and the read-back rule prevents an agent from stacking new work on top of a failure the agent has not seen yet. The numbered sequence doubles as the audit history.

Example: an agent fixing failing tests writes a `test-file` job, reads the result, edits code based on the log, and writes the next `test-file` job with the next number. The sequence of job files reconstructs the whole debugging session for the human afterward.

## 9. Supervision is separate from work

The watchdog checks one conductor and knows no workers. The conductor owns the registry and the worker lifecycle. Workers know only their own domain. The reasoning is that each layer can then be reasoned about alone: the watchdog is small enough to read completely, the conductor holds all lifecycle state in one registry, and a worker bug cannot corrupt supervision because the worker has no supervision duties. Separation also limits change: worker verbs evolve often, the conductor evolves occasionally, and the watchdog evolves almost never.

Example: the watchdog configuration refuses unknown fields, and the watchdog configuration has no registry field at all, because the registry belongs to the conductor. A registry cannot creep into the watchdog through a configuration edit, because the watchdog rejects the field that would carry the registry.

## 10. Desired state survives restarts

The conductor registry records which workers should be running, and the conductor restores the desired set after a conductor restart or a machine restart. Dead workers restart with backoff, restarts inside a window are capped, and a capped worker waits for the human instead of crash-looping. The reasoning is that recovery should need no human and no guesswork at 3 a.m., while a worker that crashes repeatedly needs a human and not another restart. Desired state plus a crash cap gives both behaviors from one mechanism.

Example: after a machine restart, the watchdog starts the conductor, the conductor reads the registry, desired-running workers come back, and desired-stopped workers stay down. A worker whose tool is missing from the PATH crashes, backs off, reaches the cap, and waits, and the conductor log explains why the worker is waiting.

## 11. Never signal a stranger

Before any kill signal, the process identity is verified against the expected script, because process identifiers are reused by operating systems. A reused identifier belonging to an unrelated program is never signalled. The reasoning is that stopping the wrong process is a harm the system can inflict on work outside the system, and the harm is entirely preventable with an identity check at signal time. The check runs before every escalation step, not only before the first step, because the worker could exit and the identifier could be reused during a grace wait.

Example: the conductor stops a worker by writing STOP files first, waiting a grace period, and only then escalating to signals, with the pid-reuse guard verifying the live command line names the worker script before each signal. A stranger process holding a recycled identifier receives nothing.

## 12. Perpetual running is earned by proof

A worker starts by hand first, passes a read-only smoke job, then passes a check verb, and only then earns supervision by the conductor and login-time startup under the watchdog. The reasoning is that perpetual processes amplify whatever they contain, including misconfiguration, and a hand-started first run surfaces misconfiguration while the human is watching. Proof order is cheap insurance: the read-only job proves the mailbox, the check verb proves the verb table, and supervision then preserves a proven state instead of preserving an unproven one.

Example: a first install starts the act runner by hand, runs a `git-status` job, runs one verification verb, and only then registers the worker with the conductor. The commit verb is never a smoke test, because a smoke test must be safe to run when everything else is still unproven.

## Using the contract

When designing a use case, walk the twelve principles and name how the design satisfies each principle. When reviewing a contribution, cite the principle a change touches. When a design cannot satisfy a principle, the design discussion happens in the open, in an issue, before code is written. The [creating-a-worker guide](creating-a-worker.md) turns the contract into a worksheet and a build path.
