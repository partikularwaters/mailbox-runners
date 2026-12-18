# Writing repositories with exact-file commits

**Label: proven** in the author's daily setup.

## The problem

Writing work spreads across several small repositories: manuscripts, notes, and document projects, each with a git history the author cares about. The repositories need status, diff, and commit operations, and the repositories do not need a full runner family each. The author also wants a hard boundary: commits may be prepared and approved, and pushing stays a manual act with no verb at all.

## The actors

- The **human** approves each commit batch: the exact files and the exact message, repository by repository.
- The **agent** surveys status across repositories, drafts batches, writes approved jobs, and reads back hashes.
- The **single writing worker** serves every writing repository through one mailbox and an allowlist of repository roots pinned in the worker script.

## The worker and its verbs

The worker exposes three verbs: `git-status` and `git-diff` as read verbs with a repository argument, and `git-commit` as the one mutating verb. The commit verb accepts the repository, the exact file list, the subject, an optional body, an optional trailer, and a confirm argument. The worker refuses a repository outside the allowlist, a dirty index, a detached HEAD, a merge in progress, missing or ignored or unchanged tracked files, path traversal, secret-shaped file names, and unknown arguments. Untracked listed files are committable, because writing repositories regularly gain new chapters, and an unborn branch is allowed, because a new writing repository starts with a first commit.

There is no push verb. The absence is the boundary: history leaves the machine only by the author's hand, and no job file can change that fact.

## Where the human gate sits

The gate sits at each batch. The agent surveys every repository with read verbs, proposes batches with file lists and messages, and the human approves, edits, or declines each batch. Only approved batches become jobs, and each job commits exactly the approved files in exactly one repository. Batch approval keeps the human's attention on content boundaries: which draft belongs in which commit, and which files stay uncommitted for another day.

## Example job and result

```json
{
  "verb": "git-commit",
  "args": {
    "repo": "/path/to/writing-repo",
    "files": ["chapters/chapter-04.md"],
    "subject": "docs: draft chapter four",
    "confirm": "git-commit"
  }
}
```

```json
{
  "id": "017",
  "verb": "git-commit",
  "ok": true,
  "exit_code": 0,
  "error": null,
  "started_at": "2026-12-18T16:02:00+00:00",
  "finished_at": "2026-12-18T16:02:01+00:00",
  "duration_s": 0.6,
  "summary": "Committed a41d9e0 in writing-repo, 1 file",
  "log": "017.log"
}
```

The worker stages exactly the listed file, verifies the staged set equals the approved set, commits, and reads back the hash and the remaining status into the log.

## The evidence the human checks

The human checks each batch result against the approved batch list: the hash, the file count, and the remaining status showing what stayed uncommitted. The single mailbox sequence interleaves every repository in job order, so the whole committing session reads as one numbered history across repositories.

## Limits

One worker serving several repositories serializes commits across repositories, which suits writing batches and would bottleneck a busy code monorepo. The allowlist is pinned in the worker script, so adding a repository is a code edit the owner reviews, and the edit is deliberate friction at the authority boundary. The pattern fits repositories where commit batches are occasional and considered, and the pattern fits poorly where commits are frequent and automated.
