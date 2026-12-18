# Creating a worker: from repeated work to a tested verb list

A new use case for Mailbox Runners means a new worker, or new verbs on an existing worker. This guide walks from the design worksheet to a tested, registered worker. The guide serves humans and agents equally: an agent building a worker for a human follows the same worksheet, the same template, and the same refusal tests, with the human approving the verb list before registration.

## Step 0: decide whether a worker is the right shape

A worker fits work that repeats, work that an agent needs to trigger or verify locally, and work whose authority can be stated as a short verb list. A worker does not fit one-off commands, interactive sessions, long-running servers, or work whose authority cannot be bounded in advance. Migrations, development servers, and destructive operations usually stay in the owner's hands without verbs, and the absence of a verb is a valid design outcome.

Prefer extending an existing worker when the new verbs belong to the existing worker's domain. Prefer a new worker when the domain, the risk level, or the mailbox audience differs. One worker, one domain, one mailbox: the split keeps each verb list reviewable and each halt contained.

## Step 1: answer the design worksheet

Answer every question in writing before writing code. The worksheet answers become the worker README and the pull request description when the worker is contributed.

1. **What work repeats?** Name the recurring task in one sentence, with the trigger: who asks, how often, and what the asker does with the answer.
2. **Which verbs cover the work?** List each verb with a name in the established style: lowercase, hyphenated, verb-first where the domain allows, such as `git-status` or `test-file`. Keep the list short enough to review in one sitting.
3. **Which verbs are deliberately absent?** Name the operations the worker will never expose, and state why. The absent list is a security decision, and the absent list belongs in the worker README.
4. **Which verbs mutate, and what exact approval does each mutation need?** For each mutating verb, state the confirm requirement and the exact approval the human gives: exact files, exact message, exact branch, exact target. A mutating verb without a statable exact approval is not ready to exist.
5. **Which roots fence the paths?** Name the allowlisted roots every path argument must resolve inside. Prefer one root. Justify every additional root.
6. **What evidence proves the work happened?** Name the result fields, log lines, or follow-up read verbs that let the human verify the outcome without trusting a report. A mutating verb should have a read verb beside the mutating verb for read-back verification, the way `commit` sits beside `git-status` and `git-diff`.
7. **What halts the worker, and what merely fails?** Refusals halt: unknown verbs, malformed jobs, invalid arguments, missing confirms, fence violations, timeouts. Command failures are results: the command ran, the exit code says the command failed, and the loop continues. State which of the new worker's outcomes fall on each side.
8. **How does the worker recover after a restart?** State the desired state under the conductor, the behavior when a required tool is missing from the PATH, and the crash behavior the conductor cap should produce.

## Step 2: start from the template

Copy `templates/worker/` to the worker's home. The template carries the mailbox loop, the halt rules, the status and audit behavior, a `verbs.json` catalog file, and tests. Keep the mailbox protocol, the halt rules, and the audit behavior identical to the template, because protocol drift between workers breaks every client that speaks the protocol. Adapt the verb table, the fences, and the configuration, and adapt nothing else without a protocol discussion in an issue.

Configuration follows the fail-closed rule: a worker that needs an allowlist, a root path, or an opt-in flag reads the value from a configuration file copied from a shipped example, and the worker refuses to start when the configuration file is missing. Live configuration with real paths stays out of version control.

## Step 3: design each verb

For each verb, write the catalog entry first: the name, the arguments with types and required flags, the mutating flag, the confirm requirement, and a one-sentence description. The catalog entry is the contract the job writer reads, and writing the catalog first forces argument design before implementation habits form.

Argument rules that hold for every verb:

- Arguments are typed and validated before anything runs. Unknown argument keys halt the worker.
- Path arguments resolve inside the fence after full path resolution, and fence violations halt the worker.
- String arguments that reach a command line are validated against a pattern appropriate to the value, such as a branch name that cannot start with a dash, contain whitespace, or contain a range operator.
- Commands run as argument lists with no shell. A verb never accepts a command string, a shell fragment, or an environment override from the job.
- Every verb carries a timeout. A timeout records a timeout result and halts the worker.
- Output is bounded in the log file, and color codes are disabled at the source so logs stay plain text.

Mutating verbs carry two extra rules. The job must include a confirm argument equal to the verb name, and the verb must be safe to refuse: validation of every argument completes before the first mutation, and multi-step mutations stop at the first failing step so a failed early step never reaches a later step. Where the domain allows, mutating verbs state exactly what will change, the way the commit verb stages exactly the listed files, so human approval of the argument list is approval of the whole effect.

## Step 4: write the refusal tests

Tests prove the refusals as well as the successes, because the refusals are the security boundary. The minimum refusal suite for a new worker:

- An unknown verb halts the worker and logs the reason.
- A malformed job file halts the worker.
- An unknown top-level key and an unknown argument key halt the worker.
- A path argument that traverses outside the fence is refused before anything runs.
- A mutating verb without a confirm argument, and with a wrong confirm argument, is refused.
- A mutating verb with the opt-in flag disabled is refused, where the worker has an opt-in flag.
- A verb that exceeds the timeout records a timeout result, halts the worker, and leaves no orphan processes.
- A missing required tool on the PATH makes the worker refuse to start, with a clear message.
- A failed command produces a failure result and the worker keeps looping.

Success tests cover each verb once with realistic arguments, plus the read-back verification for each mutating verb. The template tests show the shape; extend the template tests rather than replacing the template tests.

## Step 5: prove the worker by hand

Perpetual running is earned by proof, and the proof order is fixed:

1. Start the worker by hand in a terminal, where startup messages and refusals are visible.
2. Run one read-only smoke job and read the result file and the log file.
3. Run one representative verb from the main domain and read the evidence.
4. For mutating verbs, run one approved mutation in a disposable location, then run the read-back verb and confirm the evidence matches the approval.
5. Stop the worker through the STOP file and confirm the status file reports stopped.

A mutating verb is never the smoke test. The smoke test must be safe to run while everything else is still unproven.

## Step 6: register with the conductor

Registration adds authority to the system, so the human approves the worker name, the root path, the script path, and the verb list before the register job is written. The register job carries a confirm argument, the conductor validates the paths, and the entry lands with desired state stopped. Activation is a separate job with a separate confirm, after the hand proof. The conductor then monitors the worker, restarts the worker with backoff after crashes, and caps repeated crashes so a broken worker waits for the human.

Login-time startup under the watchdog is the last step, after the conductor has managed the worker through at least one restart cycle. Each layer of supervision is added only after the layer below is proven.

## Step 7: document and contribute

The worker README carries the worksheet answers: the repeating work, the verb list, the absent verbs, the gates, the fences, the evidence, and the recovery behavior. A worker recipe contribution follows [CONTRIBUTING.md](../CONTRIBUTING.md): the recipe, the tests, the smoke proof, and the known limits, with no personal paths, names, or secrets anywhere in the contribution. A use case page in `docs/use-cases/` shows the worker serving a real setup, labelled proven or illustrative with the label earned by the evidence.
