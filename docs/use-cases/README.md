# Use cases

Each use case page follows one shape: the problem, the actors, the worker and its verbs, where the human gate sits, an example job and result, the evidence the human checks, the limits, and a label. The label states whether the use case is proven in the author's daily setup or illustrative. Honest labels matter, because the project's whole claim is evidence over assertion, and the claim applies to the project's own documentation first. Example job files and example result files on the use case pages use placeholder paths, placeholder hashes, and placeholder counts, so an example shows the shape of the evidence without presenting invented numbers as a record.

## Proven use cases

- [A cloud agent working in a local repository](cloud-agent-local-repo.md): proven. A file-only agent edits code and verifies the edit through the verification runner and the git runner.
- [Human-approved commits](human-approved-commits.md): proven. The agent drafts the commit from the actual diff, the human approves the exact file list and message, and the git runner commits exactly the approved change set.
- [Many repositories under one conductor](multi-repo-supervision.md): proven. One registry, desired state per worker, and recovery of the desired set after restarts.
- [Delegating to a local command-line agent](cli-agent-delegation.md): proven. A worker runs a local agent from a prompt file inside allowlisted folders, and repository runners verify the delegated work.
- [A verification battery pinned to each stack](verification-battery.md): proven for Node and TypeScript, with example tables for other stacks. Each repository declares typecheck, lint, test, and build verbs pinned to the repository stack.
- [A click battery generated from the codebase](click-battery.md): proven. The app runner clicks the major surface in a real browser and returns one battery record with screenshots.
- [Read-only inspection workers](read-only-inspection.md): proven as a pattern. A worker exposes only read verbs over an external system, such as continuous-integration status through the GitHub CLI.
- [Writing repositories with exact-file commits](writing-repos.md): proven. One single worker serves several writing repositories through an allowlist, with no push verb at all.
- [Overnight work with recovery](overnight-recovery.md): proven in part. The watchdog and the conductor keep workers alive across crashes and restarts, and audit logs reconstruct the night.

## Illustrative use cases

- [Illustrative use cases](illustrative.md): media render, home-lab backup, data pipeline checks, and a 3D-print queue, each labelled illustrative and each ending with an invitation to build the worker and contribute the recipe.

## Contributing a use case

A use case from a real setup is a wanted contribution, including a setup where the Verb Contract failed. [CONTRIBUTING.md](../../CONTRIBUTING.md) describes the route and the review bar, and the use case proposal issue template collects the problem, the verbs, the gates, the fences, and the evidence in structured form.
