# Contributing the Windows adapter for Mailbox Runners

## The invitation

Mailbox Runners is proven on macOS. Many people who need Mailbox
Runners work on Windows, and the maintainer develops on macOS, so
Windows support needs a Windows contributor. If you run Windows
and you want fixed-verb mailbox runners on your machine, you are
the person this page is written for.

The recommended route is a pull request. Open an issue first to
claim the work and agree the slice, then open a draft pull request
early, while the adapter is still small. A small draft that proves
process identity on Windows is worth more than a large finished
port that arrives all at once, because process identity is the
safety-critical part and the maintainer wants to review that part
before anything builds on it.

You do not need to port everything. The work splits into four
slices, and one slice is a complete contribution:

1. Process identity and liveness on Windows.
2. Spawning and stopping workers on Windows.
3. Login-time startup through Task Scheduler.
4. Windows documentation, installer steps, and continuous
   integration.

## What "adapter" means here

One codebase serves every platform. There is no Windows fork, and
there must never be a Windows fork, because a fork would split the
protocol and the safety rules into two versions that drift apart.

The mailbox protocol is identical on every platform: numbered job
files, one fixed verb per job, validated arguments, result files
with exit codes, status files, audit logs, and fail-closed halts.
A job file written on macOS and a job file written on Windows are
the same format. The Verb Contract in `docs/principles.md` holds
on Windows exactly as the contract holds on macOS.

Only the platform layer differs. The platform layer is the small
set of operations where operating systems genuinely disagree: how
to tell whether a process is alive, how to prove a process is the
worker and not a stranger that reused the process identifier, how
to start a detached worker, how to stop a worker gracefully and
then forcefully, how to find tools on the PATH, and how to start
the watchdog at login. The Windows adapter implements that layer
for Windows. Everything above the platform layer stays shared.

Two boundaries keep the adapter honest:

- **Native Windows is the target.** Running under WSL is running
  under Linux, and WSL support follows the Linux path. A WSL
  workaround does not count as the Windows adapter, because the
  people who need Windows support need workers that run their
  Windows tools, in their Windows folders, under their Windows
  user account.
- **Standard library first.** The current code uses only the
  Python standard library, and that property is part of the
  project's trust boundary, because a stranger can read every
  line that will run on the stranger's machine. A new dependency needs a written
  justification in the pull request: what the dependency does,
  why the standard library cannot do the same work safely, and
  what the dependency costs every future reader. Process
  inspection through `ctypes` and documented Windows APIs is
  preferred over adding a dependency for convenience.

## The current POSIX assumptions, named plainly

The adapter work starts from an honest inventory. These are the
places where the current code assumes a POSIX system, and each
place needs a Windows implementation behind the platform layer.

**Process identity.** The watchdog and the conductor prove that a
process identifier still belongs to the expected script before
signalling the process. The current proof reads `/proc/<pid>/cmdline`
on Linux and falls back to `ps -o command=` on macOS. Neither
exists on Windows. This proof is the heart of the adapter,
because the rule "never signal a stranger" is a core principle:
process identifiers are reused on Windows too, and a reused
identifier must never receive a stop signal meant for a worker.

Acceptable Windows identity evidence, strongest first: a process
handle held since spawn, where the parent still holds the handle;
the process creation time together with the executable image
path, recorded at spawn and compared before signalling; or the
full command line obtained through a documented Windows API.
Weak evidence does not pass review: a process identifier alone
proves nothing, `tasklist` output does not carry the command
line, and `wmic` is deprecated and must not become a new
dependency. Whatever evidence the adapter uses, the pull request
must include a test where a stranger process holds the recorded
identifier and the adapter refuses to signal the stranger.

**Liveness.** The current code tests liveness with
`os.kill(pid, 0)`. Do not port that line literally. Signal
semantics on Windows differ from POSIX signal semantics, and a
literal port can terminate the very process the code meant to
observe. The Windows implementation should open the process and
check the exit code through documented APIs, treating access
denied as alive-but-unverifiable rather than dead, and the pull
request should state how each error case is classified.

**Stopping.** The graceful path is already portable: every worker
stops when a STOP file appears in the worker mailbox, and the
conductor and watchdog already prefer file-based requests. Keep
the STOP file as the first step on Windows. Escalation after the
grace period is where Windows differs. POSIX escalation sends
SIGTERM and then SIGKILL. The Windows equivalent needs a design
the pull request states explicitly: for example, a console
control event to the worker's process group first, a grace wait,
identity re-verification, and `TerminateProcess` only as the last
step. Identity is re-verified before every escalation step, not
only before the first step, because the process could exit and
the identifier could be reused during the grace wait.

**Spawning.** The current code starts detached workers with
`start_new_session=True`. The Windows equivalent uses creation
flags, and the choice has visible trade-offs the pull request
must name: a new process group enables console control events,
detached process flags affect console windows, and `pythonw.exe`
hides the console while also hiding early crash output. Workers
must survive the conductor exiting, must not die when the
terminal that started the watchdog closes, and must write their
output to log files so that a hidden console never hides a
failure. Child Python processes should launch through
`sys.executable`, so that workers run the same interpreter as the
conductor instead of whichever `python` the PATH happens to name.

**Login-time startup.** The macOS path installs a LaunchAgent.
The recommended Windows equivalent for the first slice is a Task
Scheduler task that runs at logon under the user's own account,
with no administrator rights required. A Startup folder shortcut
is an acceptable fallback to document. A Windows Service is a
later slice, not the first slice, because a service runs in a
different session with a different profile and PATH, and that
difference surprises users whose tools live in their user
profile. The pull request includes install and uninstall steps
that a non-administrator user can run and fully reverse.

**Tools and PATH.** Tool discovery must handle Windows realities:
`git.exe`, `npm.cmd`, and `npx.cmd` are different kinds of files,
`shutil.which` consults PATHEXT, virtual environments put tools
in `Scripts` rather than `bin`, and paths contain spaces often
enough that unquoted paths are a bug. Commands still run as
argument lists with `shell=False`. Batch-file shims such as
`npm.cmd` deserve explicit care in argument validation, because
arguments pass through `cmd.exe` parsing rules for batch files
even when no shell was requested. The verification runner
examples should be proven against a real Node installation on
Windows, not assumed to work.

**Paths, files, and encoding.** Path handling goes through
`pathlib` everywhere, and the adapter keeps that discipline:
drive letters, UNC paths, case-insensitive comparison, and long
paths are the cases to test. Job files may arrive with CRLF line
endings and must parse. Text files are read and written with
explicit UTF-8 encoding, never the console code page, and worker
output encoding is handled so that a tool printing non-ASCII text
cannot crash the result writer. Atomic job publication uses
rename within the same folder, and the adapter should tolerate
brief file-locking contention from antivirus scanners with a
bounded retry, because a scanner holding a new job file for a
moment is normal Windows life, while an unbounded retry would
hide a real failure.

## Acceptance criteria for the Windows adapter

A Windows adapter pull request is ready to merge when every item
below is true. The list is the review bar, stated in advance so
that review checks the pull request against criteria the
contributor read before writing code.

- The full test suite passes on Windows in continuous integration
  (`windows-latest`), and the macOS and Ubuntu suites still pass.
- A stranger-process test proves the adapter refuses to signal a
  process that reused a worker's identifier.
- A clean-machine smoke test passes from the documentation alone:
  install the runner family into a sample repository, run a
  read-only `git-status` job, run one verification verb, register
  the worker with the conductor, activate the worker through a
  conductor job, stop the worker through a conductor job, and
  prove the watchdog restarts a killed conductor.
- A timeout test proves a timed-out job leaves no orphan
  processes behind.
- Paths with spaces appear in the test evidence, because the
  default install locations on Windows contain spaces.
- The documentation a Windows user follows is written from the
  proof, with exact PowerShell commands, expected output, and
  uninstall steps. Documentation written from assumption does not
  pass.
- No personal paths, usernames, secrets, or machine-specific
  configuration enter the repository. Example configuration uses
  placeholder paths.
- The Verb Contract holds without exception: fixed verbs, no
  command lines in job files, confirm arguments on mutating
  verbs, fail-closed halts, and evidence files for every job.

## How to send the pull request

1. Open an issue titled with the slice, for example "Windows
   adapter slice 1: process identity and liveness", and state
   your Windows version, your Python version, and the slice you
   claim. The maintainer replies with agreement or a smaller
   slice before you invest in code.
2. Fork the repository and branch from `main` with a name such as
   `windows-process-identity`.
3. Open a draft pull request as soon as the first test runs on
   your machine. Draft status invites early review of the safety
   design, which is the part where early review saves the most
   rework.
4. Keep the pull request to one slice. Protocol changes, new
   verbs, and unrelated cleanups travel in their own pull
   requests, because a reviewer must be able to hold the whole
   safety argument of one slice in view at once.
5. Write the pull request description as evidence: Windows
   version, Python version, the exact commands run, test output,
   the smoke-test checklist with results, and known limits stated
   plainly. "Works on my machine" is a claim; the checklist is
   the evidence, and this project merges evidence.
6. Expect review against the acceptance criteria above. The
   maintainer reviews the design and the contract from macOS, and
   a Windows tester is asked to reproduce the smoke test before
   merge, because the maintainer cannot personally verify Windows
   behaviour. That two-person proof is a feature: Windows support
   that only one machine has ever run is not support yet.

Contributors are credited in the changelog and in the README
showcase. The Windows adapter is the single most wanted
contribution to Mailbox Runners, and the contributor who lands
the adapter writes the first Windows install path that Windows
users will follow.

## Seeded issue text, ready to paste at launch

Title: Windows adapter: native Windows support through a platform
layer (help wanted)

Body: Mailbox Runners is proven on macOS, and many people who
need fixed-verb mailbox runners work on Windows. The maintainer
develops on macOS, so native Windows support needs a Windows
contributor, and a pull request is the recommended route.

The full contributor guide is `docs/contributing-windows.md`. The
short version: one codebase, identical mailbox protocol on every
platform, and a platform layer where Windows differs: process
identity and liveness, spawning and stopping, Task Scheduler
login startup, tool discovery, and path handling. Native Windows
is the target; WSL follows the Linux path and does not count as
the Windows adapter. Standard library first, with any new
dependency justified in writing.

The work splits into four slices, and one slice is a complete
contribution: process identity and liveness; spawning and
stopping; Task Scheduler startup; documentation and continuous
integration. Claim a slice in a comment with your Windows and
Python versions, then open a draft pull request early. The
acceptance criteria and the smoke-test checklist are in the
guide, and review checks the pull request against that list.
