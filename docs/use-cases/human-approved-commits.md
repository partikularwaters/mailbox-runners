# Human-approved commits

**Label: proven** in the author's daily setup.

## The problem

An agent that edits a repository eventually needs the edit committed, and committing is where bounded authority matters most. A general shell lets the agent stage anything, write any message, amend history, and push, with the human reviewing after the fact if the human reviews at all. The human wants the opposite order: the exact change set and the exact message approved first, the commit executed exactly as approved, and evidence read back afterward.

## The actors

- The **human** approves the exact file list and the exact commit message, and separately approves any push.
- The **agent** drafts the commit from the actual diff, writes the approved job, and reads back the result.
- The **git runner** stages exactly the listed files, commits with exactly the listed message, and reports the new hash and the remaining status.

## The worker and its verbs

The read verbs `git-status` and `git-diff` produce the draft inputs. The write verb `commit` accepts a `files` list, a `subject`, an optional `body`, an optional `trailer`, and a `confirm` argument equal to `"commit"`. The related write verbs `amend`, `push`, `checkout`, and `restore` follow the same pattern. The git runner is read-only by default: write verbs require the owner-enabled opt-in flag in the runner, and the opt-in decision belongs to the owner alone. There is no merge, rebase, stash, tag, or branch creation verb.

## Where the human gate sits

The gate sits between the draft and the job. The agent runs `git-status` and `git-diff`, drafts the commit from the actual diff output rather than from memory of the edits, and shows the human the file list, the subject, the body, and the trailer. The human approves the draft as written, edits the draft, or declines the draft. Only an approved draft becomes a job, and the job carries the approved file list and message exactly. Pushing is a separate verb with a separate approval, and push is plain push only, never force.

## Example job and result

After approval, the agent writes the commit job into `dev/agent-runner/git/jobs/`:

```json
{
  "verb": "commit",
  "args": {
    "files": ["src/parser.ts", "src/parser.test.ts"],
    "subject": "fix(parser): reject empty input",
    "body": "Empty input reached the tokenizer and crashed the parse.\n\nThe parser now refuses empty input at the entry check, and the test file covers the refusal.",
    "confirm": "commit"
  }
}
```

The git runner stages exactly the two listed files, logs the staged stat, commits with one message flag per field, and answers:

```json
{
  "id": "021",
  "verb": "commit",
  "ok": true,
  "exit_code": 0,
  "error": null,
  "started_at": "2026-12-18T11:15:02+00:00",
  "finished_at": "2026-12-18T11:15:03+00:00",
  "duration_s": 0.8,
  "summary": "Committed 9f31c2a, 2 files, working tree clean",
  "log": "021.log"
}
```

The agent then runs `git-status` again and reports the new hash and the remaining status from the two result files.

## The evidence the human checks

The human checks the staged stat in the commit log against the approved file list, the commit hash in the result summary against the repository log, and the follow-up `git-status` result for leftover changes. Because the commit verb stages exactly the listed files, an unrelated modified file in the working tree stays uncommitted and visible in the follow-up status, instead of riding along silently.

## Limits

The confirm argument proves intent, not approval, and the approval conversation remains the real gate, as [docs/security.md](../security.md) states. A job writer with mailbox access and the opt-in flag enabled can write a commit job without approval, so mailbox access plus the opt-in flag together form a history-writing grant. Owners who want a harder boundary keep the opt-in flag disabled and commit by hand, using the read verbs for drafting only.
