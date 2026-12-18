# GitHub worker example: repo create and establish

An optional example worker that inspects GitHub through the
`gh` CLI and carries two gated write verbs for publishing a new
repository, so the human approves and never couriers git
commands. Supervised by the conductor like any other worker, or
started by hand for a first proof. Requires the `gh` CLI signed
in as the owner.

## Configuration

- `GH_RUNNER_OWNER`: the GitHub owner every verb is pinned to.
  Set it in the worker environment before starting. The shipped
  default is the author's owner; change it to yours.
- `GH_RUNNER_REPOS_ROOT`: folder that holds new local repos.
  Default `~/repos`. `repo-establish` refuses any local path
  outside `<repos root>/<name>`.

## Verbs

Read-only: `runs`, `view`, `log-failed` (Actions inspection),
and `repo-view` (existence, URL, visibility for `<owner>/<name>`).

Gated writes, each needing the human's approval of the exact
action in chat before the job is written:

- `repo-create`: create the empty GitHub repo. Args `name`,
  `visibility` (`public` or `private`), optional one-line
  `description`, `confirm` exactly `repo-create <name>`.
  Refuses when the repo exists or the existence check is
  inconclusive. No clone, no init files.
- `repo-establish`: initial publish from the local folder.
  Args `name`, `local_path`, `branch` (`main`), `remote_url`
  (exactly `https://github.com/<owner>/<name>.git`), exactly
  one of `files` (exact list) or `add_all`, `subject`, optional
  `body` and `trailer`, `confirm` exactly
  `repo-establish <name>`. The verb verifies the repo exists,
  refuses existing commits, a pre-staged index, secret-shaped
  names, traversal, and any other origin; then init, remote,
  add, staged-set verification, commit, plain push (never
  force), and verification by repo view, clean status, and head
  hash. One approval covers files, message, and push because
  the job carries all three exactly. A mid-sequence failure
  reports the partial state; nothing rolls back.

No delete, rename, settings, or rerun verb exists. Establishing
a repo is three gated steps: `repo-create`, local files written
and byte-verified, then `repo-establish`. Approval for one step
is not approval for the next.

Mailbox: `dev/agent-runner/gh/` inside the host repository,
with `jobs/`, `status.json`, `audit.log`, and `STOP`.
