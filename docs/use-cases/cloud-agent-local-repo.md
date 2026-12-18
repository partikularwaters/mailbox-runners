# A cloud agent working in a local repository

**Label: proven** in the author's daily setup.

## The problem

A cloud or desktop agent can read and write files in a local repository, and the agent cannot run commands on the local machine. The agent edits a source file and cannot run the test suite, cannot typecheck the edit, and cannot show the diff. The human carries terminal output between the agent and the machine, and the verification loop depends on pasted text with no durable record.

## The actors

- The **human** owns the repository, installs the runner family, starts the act runner, and reads result files.
- The **agent** edits files directly and writes job files into the runner mailboxes.
- The **runner family** lives in the repository `scripts/` folder: the act runner supervises the family, the git runner answers git questions, and the verification runner runs the check battery.

## The worker and its verbs

The verification runner verbs are `typecheck`, `lint`, `test`, `test-file`, and `build`, pinned to the repository stack in the verification CONFIG block. The git runner read verbs are `git-status`, `git-diff`, `git-diff-staged`, `git-log`, `git-branch`, `git-show`, `git-remote`, `git-stash-list`, and `git-fetch`. Mailboxes sit under `dev/agent-runner/` with `act/`, `git/`, and `ver/` folders.

## Where the human gate sits

The gate sits at installation and at the verb list. The human chose the verbs when the family was installed, and every verb in this use case is a read verb or a check verb, so individual jobs need no approval. The human gate returns the moment the work turns mutating: committing the verified edit is a separate use case with exact approval, described in [human-approved-commits.md](human-approved-commits.md).

## Example job and result

The agent finishes an edit and asks for the test suite:

```json
{"verb": "test", "args": {}}
```

The verification runner answers in `dev/agent-runner/ver/jobs/`:

```json
{
  "id": "014",
  "verb": "test",
  "ok": true,
  "exit_code": 0,
  "error": null,
  "started_at": "2026-12-18T10:02:11+00:00",
  "finished_at": "2026-12-18T10:02:40+00:00",
  "duration_s": 29.1,
  "summary": "128 tests passed",
  "log": "014.log"
}
```

A failing run returns `"ok": false`, the nonzero exit code, and the failure output in the log file, and the agent edits again based on the log. The debugging sequence of numbered jobs reconstructs the whole session afterward.

## The evidence the human checks

The human checks result files, not agent claims: the exit code in the result, the test output in the log, and the `git-diff` result showing exactly which files changed. The audit log in each mailbox shows the order of jobs, so the human can confirm the tests ran after the final edit and not before the final edit.

## Limits

The agent still cannot run arbitrary commands, start a development server, or run migrations, because no verbs expose those operations. A stack whose checks need environment setup beyond the pinned commands needs the setup folded into the pinned command or into a new verb approved by the human. Long test suites serialize through one verification mailbox, so parallel test shards need separate workers by design.
