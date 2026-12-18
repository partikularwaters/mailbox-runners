# Contributing to Mailbox Runners

Mailbox Runners grows through contributions from real setups. The maintainer develops on macOS, the protocol is platform-neutral, and several of the most wanted contributions need hands and machines the maintainer does not have. This document names the contribution routes, states the review bar for each route in advance, and explains how to send work so that review checks the work against criteria stated in advance.

## Most wanted contributions

- **The Windows adapter.** Native Windows support through a platform layer, in four claimable slices. Start with the [Windows adapter guide](docs/contributing-windows.md), claim a slice in an issue, and open a draft pull request early.
- **Use cases from real setups.** A page describing how Mailbox Runners serves a real workflow, labelled proven or illustrative, including setups where the Verb Contract failed. Failure reports improve the principles.
- **Worker recipes for new domains.** A tested worker built from `templates/worker/`, with the design worksheet answered and refusal tests included.
- **Verification tables for more stacks.** Verb tables beside the tables in `examples/ver-configs/`, proven against a real repository of that stack.
- **Linux proof and a systemd unit.** Linux is expected to work and is unproven, so a proof report from a real Linux machine is a contribution even without code.
- **Protocol clients in other languages.** A job-writing client or a worker implementation built against [docs/protocol.md](docs/protocol.md) and the schemas in `schemas/`.
- **Security review of the verb gates.** Reading the git write verbs, the path fences, and the agent example with adversarial eyes, and reporting what the reading finds.

## The review bar that applies to every route

- **The Verb Contract holds.** Fixed verbs, no command lines in job files, confirm arguments on mutating verbs, path fences, fail-closed halts, and evidence files for every job. A contribution that needs a contract exception starts with an issue discussing the exception, before code.
- **Tests prove the refusals as well as the successes.** Unknown verbs, malformed jobs, unknown keys, path traversal, and missing confirms are refused in tests, not only in prose.
- **No personal material enters the repository.** No personal paths, usernames, machine names, secrets, live registries, live configuration, mailbox contents, or logs. Example configuration uses placeholder paths.
- **Claims match evidence.** Platform claims, use case labels, and performance statements stay inside what the contribution proves. Proven means proven in a real setup with result files to show. Illustrative means illustrative, labelled as illustrative.
- **Standard library first.** New dependencies need written justification: what the dependency does, why the standard library cannot do the same work safely, and what the dependency costs every future reader.

## Route: use case page

Open an issue with the use case proposal template, or send the page directly as a pull request when the page follows the established shape. The shape is fixed so readers can compare use cases: the problem, the actors, the worker and its verbs, where the human gate sits, an example job and result, the evidence the human checks, the limits, and the proven or illustrative label. Example job and result JSON uses placeholder paths and generic names. A proven label requires a real setup behind the page, and the pull request description states the setup in general terms without personal details.

## Route: worker recipe

Build from `templates/worker/` and follow [docs/creating-a-worker.md](docs/creating-a-worker.md): answer the design worksheet, write the verb catalog entries first, implement the verbs with fences and timeouts, and write the refusal tests. The pull request description carries the worksheet answers, the verb list with mutating flags, the absent verbs, the test output, and the hand-proof checklist with results. Recipes land under `examples/` with a README, a verb catalog, example configuration with placeholder paths, and tests that run in continuous integration.

## Route: verification table

Add the table under `examples/ver-configs/` with a short note naming the stack, the commands each verb pins, and the verbs the stack honestly lacks. Prove the table against a real repository of the stack: the pull request description names the repository kind, the verbs run, and the result summaries. A table copied from documentation without a run is a proposal, and proposals belong in an issue until a run proves the table.

## Route: platform port

Platform work implements the platform layer for one operating system without forking the codebase or splitting the protocol. Windows contributors follow the [Windows adapter guide](docs/contributing-windows.md), including the slice structure and acceptance criteria in the guide. Linux contributors prove the current code on a real distribution, report the proof, and contribute a systemd unit with install and uninstall steps a non-administrator user can reverse. Every platform pull request states the operating system version, the Python version, the exact commands run, and the known limits.

## Route: documentation fix

Documentation fixes need no issue first. A fix that changes a safety statement, a platform claim, or a use case label needs evidence in the pull request description, because those statements carry the project's honesty. Copy style follows the house rules: no em dashes, serial commas, explicit connections between sentences, and key nouns repeated instead of replaced by pronouns where a cold reader could lose the thread.

## How to send a pull request

1. Fork the repository and branch from `main` with a descriptive name.
2. Keep the pull request to one route and one slice, so a reviewer can hold the whole safety argument in view at once.
3. Open a draft pull request early for safety-critical work, such as process identity, verb gates, and path fences. Early review of the design saves rework.
4. Write the description as evidence: what changed, which Verb Contract principles the change touches, the exact test commands and output, the smoke proof where the route requires a smoke proof, and known limits stated plainly.
5. Expect review against the bar stated in this document. Review comments cite principles and criteria, and a contribution that meets the bar merges without negotiation about taste.

Contributors are credited in the changelog and in the README showcase. The showcase table is where a contributed use case lands, and the showcase table carries an empty contributor row for the first contribution.
