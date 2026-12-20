# Runner family

The repo runner family is the part a first install usually starts with:
fixed-verb mailbox runners that live inside your
repository, so an agent with file access but no shell can run
bounded local work and read the evidence back.

## The family

- `runner_core.py`: the shared mailbox loop: poll, job parsing,
  strict job keys, results, bounded logs, status, audit log,
  single-instance guard, halt rules, and process-group timeouts.
  The one place the protocol lives.
- `platform_adapter.py`: the platform layer, duplicated
  byte-identical into each component. See the file header.
- `act-runner.py`: starts and restarts the other runners. One
  verb, `activate`, target git, ver, or all, with
  `args.confirm == "activate"`. Compile-checks a child's script
  before touching a healthy instance. The one runner the owner
  starts by hand.
- `git-runner.py`: read-only verbs `git-status`, `git-diff`,
  `git-diff-staged`, `git-log`, `git-branch`, `git-show`,
  `git-remote`, `git-stash-list`, `git-fetch`. Write verbs
  `commit`, `amend`, `push` (plain push only, never force),
  `checkout`, and `restore` are disabled by default. The owner
  enables them by setting `ENABLE_WRITE_VERBS = True` in the
  installed file, and each write verb then requires
  `args.confirm` equal to the verb name plus the owner's approval
  of the exact action. No merge, rebase, stash push/pop, tag, or
  branch create/delete verb exists.
- `ver-runner.py`: `typecheck`, `lint`, `test`, `test-file`,
  `build`. The shipped verb table is the Node and TypeScript
  example; adapt the CONFIG block to your stack, or copy a table
  from `examples/ver-configs/`. Build is the last step of the
  battery, a check, never a delivery step.
- `app-runner.py` (repositories with a user interface only):
  pinned dev lifecycle, `route-check`, `inventory`, `clicks`,
  `screenshot`, `battery`, and local-database `db-status` and
  `db-start`. Generated per repository by the survey process in
  `docs/app-runner.md`; only the CONFIG block adapts, and an
  unadapted CONFIG refuses to run. `click-battery.mjs` is the
  deterministic click script the runner invokes, and
  `click-inventory.example.json` shows the inventory shape. The
  verification runner stays static gates only.

Each runner has its own mailbox under `dev/agent-runner/`
(`act/`, `git/`, `ver/`, and `app/` where installed), each with its own `jobs/` folder,
`status.json`, `STOP`, `audit.log`, and job sequence starting at
001. Execution stays in the repository: the family is one source,
and the installed runners are per-repository copies.

Two further files appear in the `git/` and `ver/` mailboxes. `child.json` records the child process the act runner spawned, and `runner.log` collects the child's console output. Both files are supervision records for the act runner and for human debugging. Job writers neither write nor depend on either file.

Mailbox write access is authority. Anyone who can write a job
file can invoke every verb the runner exposes. The confirm
argument is an intent gate, not authentication.

## Stopping the family

Each runner stops when a `STOP` file appears in the runner's own
mailbox, and each runner writes a stopped state to `status.json`
before exiting. Stop order: create `STOP` in the `git/` mailbox
and the `ver/` mailbox first, confirm both status files report
stopped, then create `STOP` in the `act/` mailbox. Stopping the
act runner alone, by `STOP` file or by Ctrl-C in the act runner
terminal, does not stop the git runner or the verification
runner. The children keep polling their own mailboxes until
their own `STOP` files appear.

## Installing into a repository

Recommended, with the installer from the mailbox-runners
repository root:

```sh
python3 scripts/install-family.py /path/to/your-repo
```

The installer copies the five family files into
`<repo>/scripts/`, refuses to overwrite existing runner files,
and adds `dev/agent-runner/` to the repository `.gitignore`.
With `--with-app`, the installer also copies the app runner
files for a repository with a user interface.

Manual install is the same files copied by hand into
`<repo>/scripts/`, plus the `.gitignore` line.

Then:

1. Adapt only the CONFIG block in `scripts/ver-runner.py` to the
   repository stack. A stack with no honest analogue for a verb
   has no such verb.
2. The mailboxes are created by the runners on first start; no
   setup step creates them.
3. The owner starts act-runner from the repository root:
   `python3 scripts/act-runner.py`. Act activates git and ver on
   boot. The owner never starts the children by hand.
4. Smoke-test in order: a `git-status` job in the git mailbox
   (read-only), one check verb in the ver mailbox, and only then
   rely on the family. A commit job is never a smoke test, and
   write verbs stay disabled until the owner enables them.

A job file looks like this, written to `001.request.json.tmp`
and renamed to `001.request.json` in the git mailbox jobs folder:

```json
{"verb": "git-status", "args": {}}
```

The result lands in `001.result.json` with an exit code, a
summary, and a bounded log in `001.log`. Unknown verbs, unknown
keys, malformed jobs, invalid arguments, and timeouts halt the
runner. A failed command is information: result written, loop
continues.

## Restarting after an edit

- Editing a child's script: write an `activate` job for that
  target, or `all`, into the act mailbox. Act compile-checks
  first and refuses when the script does not parse, leaving the
  healthy instance running.
- Editing `act-runner.py` itself: the owner restarts it by hand;
  act re-activates the children on boot.
- Editing `runner_core.py` or `platform_adapter.py`: every
  runner needs the new code, so restart act-runner by hand, then
  activate `all`.

Native Windows support does not exist yet. The runners refuse to
start on Windows. See `docs/contributing-windows.md`.
