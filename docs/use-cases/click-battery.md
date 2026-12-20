# A click battery generated from the codebase

**Label: proven.** The app runner runs in the author's daily
setup in two repositories of different natures: one in sample
mode with browser-local writes, and one against a local database
with real sign-in and sign-out. Both batteries are green with
screenshots inspected.

## The problem

Route checks prove pages load, and route checks do not prove
buttons work. A create button can break while every page returns
200, and the human finds the breakage by clicking. The battery
should click the major surface the way a user clicks the major
surface, in a real browser, deterministically, and the battery
should name the flow that failed.

## The actors

- The **human** approves the verb table and the major flows, and
  decides how Playwright is installed.
- The **agent** surveys the codebase read-only, builds the click
  inventory, generates the CONFIG, and invokes verbs by name.
- The **app runner** owns the pinned dev lifecycle and the
  browser. The verification runner stays static gates only.

## The worker and its verbs

The verbs are `dev` (start, stop, status), `db-status`,
`db-start`, `route-check`, `inventory`, `clicks`, `screenshot`,
and `battery`. The full process, from survey to proof order, is
[docs/app-runner.md](../app-runner.md). The short form: survey
the codebase nature, inventory every route and clickable element
once, make only the major surface into flows at install, ask the
human before installing Playwright, generate from the family
source with CONFIG only, and prove fixture first, read-only
second, clicks last.

A `clicks` job names flow ids only. The job never carries a
selector, a URL, or a step, and an unknown flow id halts the
runner. Flows are declarative steps validated against a fixed
schema, executed by a committed click script, so the same test
runs the same way every time and no model improvises clicks.

## Where the human gate sits

The gate sits at generation: the verb table, the major flows,
and the Playwright install shape. Mutating verbs carry confirm
arguments (`dev-start`, `clicks`, `battery`, `db-start`).
Credentials enter flows by variable name only, from a
git-ignored file the runner refuses when tracked. Writes land
only against sample or seeded data, and a local-database
preflight refuses by name when the stack is down.

## Example job and result

```json
{"verb": "battery", "args": {"confirm": "battery"}}
```

```json
{
  "id": "073",
  "verb": "battery",
  "ok": true,
  "exit_code": 0,
  "error": null,
  "summary": "battery green",
  "log": "073.log"
}
```

The battery record in the mailbox reports folder carries gate
exit codes, route statuses, flows passed or failed by name,
console errors per flow, and screenshot paths.

## The evidence the human checks

The battery record, the screenshots at real size, and the order
of jobs. A build counts as done only on a green battery record,
never on composed slices. One lesson from the author's setup is
recorded in the process document: the click base is `localhost`,
never `127.0.0.1`, because some dev servers block their
JavaScript chunks cross-origin from `127.0.0.1` and buttons stay
inert while pages render.

## Limits

The battery clicks the major surface, not every element; the
inventory holds the rest for flows authored when a task needs
them. Click tests need Playwright and a browser download, which
is why the install shape is the human's decision. Templates are
earned per stack: the proven installs are Next.js, and another
stack earns its template through the same survey process.
