# Illustrative use cases

**Label: illustrative.** Nothing on this page is proven in the author's setup. Each sketch shows the Verb Contract travelling to a new domain, and each sketch ends with an invitation: build the worker, prove the worker in a real setup, and contribute the recipe so the sketch can graduate to a proven use case page with evidence.

## Media render worker

**Problem.** Video and audio renders run for minutes to hours on a local machine, and an agent preparing edits needs renders started, queued, and verified without shell access to the render machine.

**Sketch.** A single worker exposes `render` with a project file argument fenced inside a media root, a preset argument validated against a pinned preset list, and a confirm argument, because renders consume serious compute. Read verbs `queue-status` and `render-log` report progress and bounded output. The evidence is the result file with the output path, duration, and exit code, plus a follow-up read verb that reports output file size and duration metadata. The absent verbs matter as much as the present verbs: no arbitrary encoder flags, no output paths outside the media root, and no delete verb for source media.

**Invitation.** If renders run on your machine, build the render worker from `templates/worker/`, prove the refusal tests and one real render, and contribute the recipe through [CONTRIBUTING.md](../../CONTRIBUTING.md).

## Home-lab backup worker

**Problem.** A home lab needs backups verified, and verification is the step everyone skips. An agent can remind, and a reminder is not evidence that a backup exists and restores.

**Sketch.** A worker exposes read verbs first: `backup-status` reports the latest backup per target with age and size, and `verify-backup` runs the backup tool's integrity check for one named target from a pinned target list. A mutating `run-backup` verb, gated by confirm and exact approval of the target, comes only after the read surface proves useful. Restore verbs stay absent: restoring is a human operation with human eyes on the destination. The evidence is the verification result file with exit code and checked object count, read on a schedule the human chooses.

**Invitation.** If your home lab runs backups, build the read verbs first, prove a verification run against a real backup set, and contribute the recipe with the target list generalized into example configuration.

## Data pipeline check worker

**Problem.** A local data pipeline produces files on a schedule, and downstream work depends on the pipeline output being present, fresh, and well-formed. An agent building on the output needs facts, not assumptions.

**Sketch.** A worker exposes `pipeline-status` for the latest run state, `check-output` for schema and row-count validation of one named dataset from a pinned dataset list, and `freshness` for output age against a stated threshold. Every verb reads. A `run-pipeline` verb is a later, gated addition after the checks prove trustworthy, because triggering production data work deserves exact approval of the dataset and the window. The evidence is the check result with row counts, schema verdict, and output timestamps.

**Invitation.** If a pipeline runs on your machine, pin the dataset list, build the check verbs, and contribute the recipe with example configuration that names no real datasets.

## 3D-print queue worker

**Problem.** A 3D printer runs long jobs, and an agent preparing print files needs queue state, print progress, and completion evidence without general access to the printer host.

**Sketch.** A worker exposes `printer-status` and `queue-list` as read verbs, `queue-add` with a model file argument fenced inside a print-files root and a confirm argument, and `queue-cancel` gated by exact approval of the queue entry. Temperature, motion, and firmware commands have no verbs, because direct machine control belongs to the printer interface and the human standing near the printer. The evidence is the queue result files and a completion record with duration and outcome per print.

**Invitation.** If a printer runs in your space, build the read verbs against your printer host, prove the status evidence over real prints, and contribute the recipe so the sketch can be replaced by a proven page.
