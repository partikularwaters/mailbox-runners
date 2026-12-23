# Mailbox Runners

Fixed-verb mailbox runners that let a file-only AI agent run bounded local work, with a human holding every gate.

Created by John Madrid. Assisted with Muse Spark.

**Status: early release, version 0.1.0.** Mailbox Runners is proven on macOS in daily use. Linux is expected to work and is unproven. Windows support is wanted and contributor-led: the [Windows adapter guide](docs/contributing-windows.md) explains how a Windows contributor can build native Windows support through a pull request.

## The problem Mailbox Runners solves

Many useful AI agents can read and write files on a person's machine, and many of those same agents cannot run commands on that machine. The agent can edit a source file, and the agent cannot run the test suite that proves the edit. The human becomes the courier between the agent and the terminal, pasting output back and forth, and the human has no durable record of what ran.

The obvious fix, giving the agent a general shell, gives the agent far more authority than the work needs. A shell can run any command, touch any path, and leave no structured evidence behind.

Mailbox Runners takes a narrower path. The human writes a small set of fixed verbs in advance: run the tests, show the git status, show the diff. The agent asks for one verb at a time by writing a numbered job file into a mailbox folder. A local worker process reads the job file, validates the arguments, runs only the named verb, and writes a result file with an exit code and a bounded log. The claim "the tests pass" then rests on a result file that the human and the agent can both inspect, and the claim never rests on the agent's own report.

```text
  Human                Agent                  Mailbox              Worker
    |                    |                        |                    |
    |  writes verbs      |                        |                    |
    |--------------------|------------------------|------------------->|
    |                    |  001.request.json      |                    |
    |                    |  {"verb": "test"}      |                    |
    |                    |----------------------->|  poll, validate    |
    |                    |                        |------------------->|
    |                    |                        |     run verb       |
    |                    |  001.result.json       |     argv, no shell |
    |                    |  {"ok": true, ...}     |                    |
    |                    |<-----------------------|<-------------------|
    |  reads evidence    |  reads evidence        |  status, audit log |
    |<-------------------|                        |                    |
```

A job file names one verb and validated arguments. A job file never carries a command line. Commands run as argument lists with no shell, paths resolve inside an allowlisted root, and an unknown verb or a malformed job halts the worker instead of being improvised around.

## Safety summary, before anything else

Mailbox write access is authority. Any person or program that can write into a mailbox folder can invoke every verb that the worker exposes, so mailbox folders deserve the same care as the work the verbs perform. The confirm argument on a mutating verb is an intent gate that proves the job writer meant the action; the confirm argument is not authentication and does not identify the job writer. Secrets never belong in job files. Mailbox Runners reduces the authority an agent holds, and Mailbox Runners is not a sandbox: a verb runs with the full permissions of the user account that started the worker. The [security document](docs/security.md) states the full threat model in plain words.

Git write verbs deserve a special note. The git runner is read-only by default. The write verbs `commit`, `amend`, `push`, `checkout`, and `restore` stay disabled until the owner sets `ENABLE_WRITE_VERBS = True` in the installed `git-runner.py`, and each write verb also requires a confirm argument equal to the verb name. A first install cannot change git history.

## Quickstart

The quickstart installs the runner family into one repository and ends with a real result file. The runner family is three workers that live inside a repository: the act runner starts and restarts the other runners, the git runner answers git questions, and the verification runner runs the repository's typecheck, lint, test, and build verbs. A repository with a user interface can add a fourth worker, the app runner, generated from a survey of that repository: pinned dev server, route checks, deterministic click flows in a real browser, and one battery verb. See [docs/app-runner.md](docs/app-runner.md).

Requirements: Python 3.11 or later, git, and a repository to install into. The shipped verification verb table targets Node and TypeScript; [examples/ver-configs/](examples/ver-configs/) carries tables for other stacks.

1. Clone Mailbox Runners and run the installer against your repository. The installer copies the family into the repository's `scripts/` folder, refuses to overwrite existing runner files, and adds the mailbox folder to the repository's `.gitignore`.

   ```sh
   git clone https://github.com/partikularwaters/mailbox-runners.git
   cd mailbox-runners
   python3 scripts/install-family.py /path/to/your-repo
   ```

2. Adapt the CONFIG block in your repository's `scripts/ver-runner.py` to your stack, or copy a table from [examples/ver-configs/](examples/ver-configs/). A stack with no honest analogue for a verb has no such verb: a Python repository has no typecheck verb unless the repository runs a type checker.

3. Start the act runner from your repository root. The act runner activates the git runner and the verification runner on boot, and the mailboxes appear under `dev/agent-runner/` with one mailbox per runner: `act/`, `git/`, and `ver/`.

   ```sh
   cd /path/to/your-repo
   python3 scripts/act-runner.py
   ```

4. In a second terminal, write a read-only `git-status` job into the git mailbox. Jobs are written to a temporary name first and renamed into place, so the worker never reads a half-written job file.

   ```sh
   cd /path/to/your-repo/dev/agent-runner/git/jobs
   printf '%s' '{"verb": "git-status", "args": {}}' > 001.request.json.tmp
   mv 001.request.json.tmp 001.request.json
   ```

5. Read the result file. The result carries the exit code, a summary, and the name of the log file that holds the full output.

   ```sh
   cat 001.result.json
   cat 001.log
   ```

A result with `"ok": true` and exit code 0 means the git runner answered the status question, and the log file holds the status output as evidence. From here, an agent with file access to the repository can write the next job, and the human can read every result the agent reads.

6. Stop the family when the work is done. Each runner stops when a `STOP` file appears in the runner's own mailbox, so create the `STOP` file in the `git/` mailbox and the `ver/` mailbox first, then in the `act/` mailbox. Stopping the act runner alone does not stop the git runner or the verification runner, because the children keep polling their own mailboxes. Ctrl-C in the act runner terminal also stops the act runner, and the same children rule applies.

   ```sh
   cd /path/to/your-repo/dev/agent-runner
   touch git/STOP ver/STOP
   touch act/STOP
   ```

The smoke-test order matters: a read-only job first, one verification verb second, and reliance on the family only after both succeed. A commit job is never a smoke test.

## Architecture in one screen

Mailbox Runners has three layers, and each layer knows only what the layer needs.

- **Workers** are fixed-verb mailbox runners. The runner family (act, git, verification, and the app runner where a user interface exists) lives inside one repository. Single workers serve one domain each: the optional agent worker, OpenCode and agy verbs, in [examples/agent-opencode/](examples/agent-opencode/) and the GitHub worker in [examples/github/](examples/github/), with gated repo-create, repo-establish, repo-commit, and history verbs, are examples. A worker owns one domain, one mailbox, and a verb list small enough to review.
- **The conductor** owns the registry of all workers. The conductor registers, activates, stops, restarts, and monitors workers, records each worker's desired state in the registry, and restores the desired set after a restart. The conductor accepts fixed-verb jobs in its own mailbox: `list`, `status`, `activate`, `stop`, `restart`, `register`, and `deregister`.
- **The watchdog** checks exactly one conductor. The watchdog watches the conductor heartbeat, restarts a conductor that dies or stops heartbeating, caps crash loops, and holds no registry and no knowledge of workers. The watchdog is the root of trust, so the watchdog changes rarely and only by the owner's hand.

The [architecture document](docs/architecture.md) explains why the watchdog knows almost nothing, how desired state survives restarts, and where the platform adapter seam sits for Windows.

## Principles

The design rules are collected as the [Verb Contract](docs/principles.md), twelve principles that a human or an agent can cite when designing a new use case or reviewing a contribution. The short form: authority is a verb list and not a shell; the human writes the verbs and the agent invokes the verbs; read verbs are free and mutating verbs are gated; failures of commands are information and malformed jobs are halts; evidence files outrank self-reports.

## Use cases

Each use case page states the problem, the actors, the worker and its verbs, where the human gate sits, an example job and result, the evidence the human checks, and the limits. Each page carries a label: proven in the author's daily setup, or illustrative. The [use case index](docs/use-cases/README.md) lists all pages.

- [A cloud agent working in a local repository](docs/use-cases/cloud-agent-local-repo.md) (proven)
- [Human-approved commits](docs/use-cases/human-approved-commits.md) (proven)
- [Many repositories under one conductor](docs/use-cases/multi-repo-supervision.md) (proven)
- [Delegating to a local command-line agent](docs/use-cases/cli-agent-delegation.md) (proven)
- [A verification battery pinned to each stack](docs/use-cases/verification-battery.md) (proven for Node and TypeScript)
- [A click battery generated from the codebase](docs/use-cases/click-battery.md) (proven)
- [Read-only inspection workers](docs/use-cases/read-only-inspection.md) (proven as a pattern)
- [Writing repositories with exact-file commits](docs/use-cases/writing-repos.md) (proven)
- [Overnight work with recovery](docs/use-cases/overnight-recovery.md) (proven in part)
- [Illustrative use cases](docs/use-cases/illustrative.md) (illustrative: media render, home-lab backup, data pipeline, 3D-print queue)

## Documentation map

- [AGENTS.md](AGENTS.md): the operating contract for an agent installing, operating, or extending the runners.
- [docs/principles.md](docs/principles.md): the Verb Contract.
- [docs/architecture.md](docs/architecture.md): watchdog, conductor, workers, and recovery.
- [docs/protocol.md](docs/protocol.md): job, result, status, and audit formats, precise enough to implement a client or a worker in another language.
- [docs/security.md](docs/security.md): the threat model in plain words.
- [docs/creating-a-worker.md](docs/creating-a-worker.md): the design worksheet and the step-by-step path from template to tested worker.
- [docs/app-runner.md](docs/app-runner.md): survey-then-generate process for the app runner, its verbs, and the click battery.
- [docs/contributing-windows.md](docs/contributing-windows.md): the Windows adapter guide for contributors.
- [skills/mailbox-runners/SKILL.md](skills/mailbox-runners/SKILL.md): the installable agent skill form of the operating contract.

## Windows users and Windows contributors

Mailbox Runners is proven on macOS, and many people who need fixed-verb mailbox runners work on Windows. Native Windows support is the single most wanted contribution to this project. The [Windows adapter guide](docs/contributing-windows.md) inventories the POSIX assumptions in the current code, defines the platform layer a Windows adapter implements, splits the work into four claimable slices, and states the acceptance criteria in advance. A pull request is the recommended route, and a draft pull request early is welcome.

## Collaboration invitation

Contributions are invited, and the most wanted contributions are named plainly:

- **The Windows adapter**, through the guide linked above.
- **New use cases from real setups**, including setups where the Verb Contract failed, because failure reports improve the principles.
- **Worker recipes for new domains**, built from the template in [templates/worker/](templates/worker/) and proven with refusal tests.
- **Verification tables for more stacks**, beside the tables in [examples/ver-configs/](examples/ver-configs/).
- **A Linux systemd unit** and Linux proof reports, because Linux is expected to work and is unproven.
- **Protocol clients in other languages**, built against [docs/protocol.md](docs/protocol.md) and the schemas in [schemas/](schemas/).
- **Security review of the verb gates**, especially the git write verbs and the agent worker example.

[CONTRIBUTING.md](CONTRIBUTING.md) gives each route a short path and states the review bar in advance. Issue templates collect use case proposals and worker recipes in a structured form: the problem, the proposed verbs, the gates, the fences, and the evidence.

## Showcase

Use cases contributed from real setups land in this table. The first rows are the author's own proven use cases, and the empty row shows exactly where a first contribution lands.

| Use case | Contributor | Label |
| --- | --- | --- |
| Cloud agent in a local repository | Author | Proven |
| Human-approved commits | Author | Proven |
| Multi-repository supervision | Author | Proven |
| Local command-line agent delegation | Author | Proven |
| Your use case here | You | Proven or illustrative |

## License and credit

Mailbox Runners is released under the MIT license. See [LICENSE](LICENSE).

Created by John Madrid. Assisted with Muse Spark.
