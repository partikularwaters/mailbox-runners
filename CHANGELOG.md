# Changelog

## 0.1.0 (unreleased)

First public release, in preparation.

- Watchdog, conductor, and runner family core, proven on macOS.
- Fixed-verb mailbox protocol with strict job keys, bounded job
  logs, process-group timeouts, and fail-closed halts.
- Git write verbs disabled by default, opt-in per repository,
  confirm argument enforced by the runner.
- Platform adapter seam in every component. Native Windows
  support is contributor-led; components refuse to start on
  Windows with a pointer to the contributor guide.
- Agent worker as an optional example, allowlists from a
  configuration file: OpenCode verbs plus `agy-models` and
  plan-mode `agy-run` with an effort level, prompt files only.
- GitHub worker as an optional example: Actions inspection plus
  gated `repo-create` and `repo-establish` verbs, so publishing
  a new repository is approval-only for the human. The example
  also carries read-only `repo-status`, exact-file
  `repo-commit`, and the gated history verbs
  `repo-refresh-history` and `repo-scrub-history`, the latter
  removing a credential-shaped code from the head commit with
  the code extracted inside the runner and never logged.
- Verification verb table examples for Python, Laravel and PHP,
  and Rust, beside the shipped Node and TypeScript table.
- Single-worker template with tests and a verb catalog.
- JSON Schemas for job, result, status, registry, and verb
  catalog files.
- Family installer that refuses to overwrite existing runners.
- App runner in the family: survey-then-generate process, pinned
  dev lifecycle, route check, deterministic click flows from a
  committed inventory, local-database preflight, credentials by
  variable name from a git-ignored file, and one battery verb
  returning one record. Playwright install shape is asked first:
  per-repository, unified, or none. Proven in two repositories
  of different natures, sample mode and local database.
