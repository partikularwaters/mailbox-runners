# The app runner: survey, then generate

Route checks prove pages load. Route checks do not prove buttons
work. A repository with a user interface earns an app runner
generated from the nature of that repository: a pinned dev server,
a route allowlist, deterministic click flows in a real browser, and
one battery verb that runs the full sequence and returns one
record. The verification runner stays static gates only. The app
runner owns the dev lifecycle and the browser.

## The process

1. **Survey, read-only, before any runner code exists.** Record
   with evidence per claim: stack manifests, framework, the real
   script surface, the test runner, honest typecheck and lint
   presence, the dev command and port, the route surface, the auth
   shape (middleware, login route, sample or demo mode, seeded
   test user), environment variable names only, and runners
   already installed. Unknowns are flagged, never guessed. A verb
   with no honest analogue in the repository does not exist.
2. **Build the click inventory once.** The inventory is one
   committed file (`scripts/click-inventory.json`) listing every
   route and clickable element with stable ids. At install, only
   the major surface becomes flows: main-page navigation, major
   buttons, sign in and out, and main calls to action. The human
   never reviews a long list. Further flows are authored only
   when the task at hand requires them, and every bug the human
   finds first becomes a flow in the pass that fixes the bug.
3. **Ask before installing Playwright.** The agent explains the
   options plainly and the human decides: a per-repository dev
   dependency pinned in the lockfile, one unified install that
   every repository calls by absolute path, or no Playwright and
   HTTP checks only. Nothing installs before the choice, and a
   check verb never installs anything.
4. **Propose the verb table from the survey.** Each verb carries
   its exact argv, timeout, confirm requirement, and mutation
   class. The human approves the table and the major flows before
   generation.
5. **Generate from the family source, CONFIG only.** Copy
   `family/app-runner.py` and `family/click-battery.mjs` into the
   repository `scripts/` folder and adapt only the CONFIG block:
   dev argv, pinned port, pinned environment, route allowlist,
   battery gates, Playwright location. An unadapted CONFIG
   refuses to run. The click script is a committed file generated
   once, never rewritten per run.
6. **Prove in order.** Fixture tests first, including the
   refusals: missing confirm, unknown flow id, inventory routes
   outside the allowlist, port occupied, dev server not up, red
   gate, console-error flow. Read-only proof on the machine
   second: `inventory`, `db-status`, dev `status`. Confirm-gated
   clicks last.

## The verbs

- `dev`: `action` start, stop, or status. Start and stop are
  confirm-matched (`dev-start`, `dev-stop`). The command, port,
  and environment are pinned in CONFIG, localhost only.
- `db-status`: local database health preflight, read-only.
- `db-start`: confirm `db-start`. Starts the pinned local stack
  only. Reset and migrations stay out of reach.
- `route-check`: GET every allowlisted route, record statuses
  and dev-log errors.
- `inventory`: validated click inventory summary, read-only.
- `clicks`: `flows` names flow ids only, confirm `clicks`. A job
  never carries a selector, a URL, or a step. Unknown ids halt
  the runner, fail closed.
- `screenshot`: one allowlisted route, confirm `screenshot`.
- `battery`: confirm `battery`. The full sequence in fixed
  order: database preflight, static gates, dev start if not up,
  route check, major flows, screenshots, dev stop only if the
  battery started the server. One record lands in the mailbox
  reports folder. A build counts as done only on a green battery
  record, never on composed slices, and screenshots are inspected
  at real size before reporting.

Single verbs serve working slices. The battery verb serves
proving.

## Flows are declarative and deterministic

A flow is a list of steps: `goto`, `click`, `fill`,
`expect-text`, `expect-url`, `screenshot`. Steps reference
inventory elements by id. Selectors resolve by role and
accessible name first, visible text as fallback, CSS flagged
brittle. Waits are on conditions, never fixed sleeps. Execution
is deterministic code; the model surveys and authors, and the
model never runs clicks. One shared browser context per click
run carries the session, so sign-in runs first and sign-out runs
last.

## Credentials and the local database

Sign-in flows fill credentials by `value_env` only: the
inventory names variables, and the values live in a git-ignored
credentials file inside the repository. The runner refuses a
credentials file that is tracked or not git-ignored, the values
reach the click script environment only, and the values are
never logged. Auth runs through sample mode or a seeded test
user only, and writes land only against sample or seeded data
with a named reset path.

When the dev app talks to a local database, pin `DB_HEALTH_URL`
to a localhost endpoint. The battery preflights the endpoint and
refuses by name when the stack is down, instead of failing
mysteriously inside a click flow. An optional env-local guard
refuses dev start unless a named environment variable points at
localhost, so a battery can never click against a remote
database by accident. The guard reads the value inside the
runner and never logs the value.

## The localhost lesson

The click and route-check base is `localhost`, never
`127.0.0.1`. Some dev servers, Next.js among them, block their
JavaScript chunks cross-origin when the page base is
`127.0.0.1`: pages render, links work, and buttons stay inert
because hydration never runs. The failure looks exactly like
broken buttons. The family template carries the localhost base
with the reason commented, and the lesson is recorded here so
the next install does not relearn it.

## Safety shape

Localhost only. The route allowlist is pinned from the survey,
and inventory routes outside the allowlist halt the runner.
Reports and screenshots land in the git-ignored mailbox folder.
Refusals (dev server not up, port occupied, red gate, failed
flow, database down) are normal results with names. Invalid
arguments, unknown flow ids, and a broken inventory halt the
runner, fail closed.
