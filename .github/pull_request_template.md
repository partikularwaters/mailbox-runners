## What this change does

<!-- One paragraph: the route (use case, worker recipe, stack table, platform port, documentation, code fix) and the slice. Keep the pull request to one route and one slice. -->

## Verb Contract principles touched

<!-- Name the principles from docs/principles.md that the change touches, and state how the change keeps each principle. A contract exception needs an issue discussion before code. -->

## Evidence

<!-- This project merges evidence. Include exact commands and output summaries. -->

- Test commands run:
- Test output summary:
- Refusal tests included (unknown verb, malformed job, unknown keys, path traversal, missing confirm, timeout, missing tool):
- Smoke proof, where the route requires a smoke proof (read-only job first, check verb second, mutating verb never as smoke test):
- Platform and versions (operating system, Python, relevant tools):

## Claims check

- [ ] Platform claims stay inside the proof (macOS proven, Linux unproven until proven, Windows through the adapter guide).
- [ ] Use case labels match the evidence (proven, proven in part, or illustrative).
- [ ] No personal paths, usernames, machine names, secrets, live configuration, mailbox contents, or logs enter the repository. Example configuration uses placeholder paths.
- [ ] New dependencies, if any, carry written justification: what the dependency does, why the standard library cannot do the same work safely, and what the dependency costs future readers.
- [ ] Copy follows house style: no em dashes, serial commas, explicit connections, key nouns repeated where a cold reader could lose the thread.

## Known limits

<!-- State the limits plainly. A stated limit is a feature; a hidden limit is a future bug report. -->
