# GitHub worker example: repo create, establish, and gated history verbs

An optional example worker that inspects GitHub through the
`gh` CLI and carries gated write verbs for publishing and
maintaining a repository, so the human approves and never
couriers git commands. Supervised by the conductor like any other worker, or
started by hand for a first proof. Requires the `gh` CLI signed
in as the owner.

## Configuration

- `GH_RUNNER_OWNER`: the GitHub owner every verb is pinned to.
  Set it in the worker environment before starting. The shipped
  default is the placeholder `your-github-owner`; change it to
  yours.
- `GH_RUNNER_REPOS_ROOT`: folder that holds new local repos.
  Default `~/repos`. `repo-establish` refuses any local path
  outside `<repos root>/<name>`.

## Verbs

Read-only: `runs`, `view`, `log-failed` (Actions inspection),
`repo-view` (existence, URL, visibility for `<owner>/<name>`),
and `repo-status` (branch, head, remote, status, staged set,
log, and tracked checks for the pinned local repo; no mutation).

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

- `repo-commit`: exact-file commit and plain push in an
  established pinned repo. Args `name`, `local_path`,
  `remote_url`, `files` (exact list), `subject`, optional
  `body` and `trailer`, `confirm` exactly `repo-commit <name>`.
  Refuses a non-main branch, work in progress, a pre-staged
  index, a non-pinned remote, a head that differs from
  `origin/main`, secret-shaped names, missing files, and changes
  beyond the approved files.
- `repo-refresh-history`: history refresh of an established
  pinned repo. Args `name`, `local_path`, `remote_url`,
  `remove_files` (exact list), `subject`, optional `body` and
  `trailer`, `confirm` exactly `repo-refresh-history <name>`.
  Preserves the working tree minus `remove_files`, rewrites
  `main` to one clean root commit, and force-pushes with lease
  pinned to the fetched remote head. Refuses on any mismatch,
  secret-shaped files, or a remove file surviving into the new
  tree.
- `repo-scrub-history`: removal of a credential-shaped code
  from the head commit of an established pinned repo. Args
  `name`, `local_path`, `remote_url`, `file`, `expected_head`,
  `confirm` exactly `repo-scrub-history <name>`. The code is
  extracted inside the runner from the head file and never
  logged; the working-tree file is the cleaned replacement and
  the only change. Refuses a code in any commit other than
  HEAD, extra remote refs, and head or origin mismatch. The
  rewrite preserves parent, author, committer, and message,
  force-pushes with lease, and verifies the code absent from
  every reachable commit and tree.

No delete, rename, settings, or rerun verb exists. The two
history verbs rewrite published history; each needs the human's
approval of the exact removal, message, rewrite, and force push
before the job is written. Establishing
a repo is three gated steps: `repo-create`, local files written
and byte-verified, then `repo-establish`. Approval for one step
is not approval for the next.

Mailbox: `dev/agent-runner/gh/` inside the host repository,
with `jobs/`, `status.json`, `audit.log`, and `STOP`.
