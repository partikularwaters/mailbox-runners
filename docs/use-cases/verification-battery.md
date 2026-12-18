# A verification battery pinned to each stack

**Label: proven for Node and TypeScript.** Example tables for other stacks ship in `examples/ver-configs/`, and each example table earns a proven label only after a run against a real repository of that stack.

## The problem

Every repository has a check battery, and every battery differs: one repository runs a type checker, a linter, tests, and a build; another repository runs tests only; a third repository runs a framework test command with no typecheck analogue. An agent guessing the battery invents commands, and an agent with a shell runs whatever the guess produces. The battery should be declared once, by the human, pinned to the repository stack, and invoked by name afterward.

## The actors

- The **human** declares the battery in the verification CONFIG block and approves changes to the battery.
- The **agent** invokes battery verbs by name and reads result files.
- The **verification runner** runs exactly the pinned commands, with timeouts, and records exit codes and bounded logs.

## The worker and its verbs

The verbs are `typecheck`, `lint`, `test`, `test-file`, and `build`. Each verb maps to one pinned command in the CONFIG block of `scripts/ver-runner.py`. The shipped table targets Node and TypeScript: the type checker with no emit, the lint script, the test script, one test file through the test script, and the build script. A stack with no honest analogue for a verb has no such verb: a Laravel repository pins `test` to the framework test command and omits `typecheck`, and the omission is honest because the repository runs no type checker.

The `test-file` verb accepts a repository-relative path, resolves the path inside the repository fence, requires a test file suffix, and runs the single test file. Narrow verification first and the full battery second is the debugging order in the author's setup: `test-file` while fixing, then `typecheck`, `test`, `lint`, and `build` before calling the work done.

## Where the human gate sits

The gate sits at the CONFIG block. The human declares which commands the battery runs, and changing the battery is a code change the human reviews like any other code change. Individual battery jobs need no approval, because check verbs mutate nothing beyond build artifacts the repository already produces. Build is classed as a check, never a delivery step, because the battery records check results for the tree and the battery ships nothing.

## Example job and result

```json
{"verb": "test-file", "args": {"file": "src/parser.test.ts"}}
```

```json
{
  "id": "032",
  "verb": "test-file",
  "ok": false,
  "exit_code": 1,
  "error": null,
  "started_at": "2026-12-18T14:05:10+00:00",
  "finished_at": "2026-12-18T14:05:16+00:00",
  "duration_s": 5.6,
  "summary": "1 failed, 11 passed",
  "log": "032.log"
}
```

The failure is a normal result: the result file records the exit code, the log holds the failing assertion, and the worker continues to the next job. The agent fixes the code, writes the next numbered job, and the sequence shows the failure and the fix in order.

## The evidence the human checks

The human checks exit codes across the battery sequence, the log for the failing step, and the order of jobs: narrow test first, full battery last, and no success claim resting on a battery run that predates the final edit. The audit log timestamps make the order checkable.

## Limits

The battery runs the repository's own commands, and those commands run repository code, including test fixtures and dependency scripts. Verifying an untrusted repository is running untrusted code. Verb timeouts bound each step, and a timeout halts the verification runner after recording the timeout result, so a hung test suite needs a human decision instead of silent retries. Parallel shards need separate workers, because one mailbox executes one job at a time by design.
