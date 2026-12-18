# Verification verb table examples

The runner family ships with a Node and TypeScript verification
table in `family/ver-runner.py`. This folder carries example
tables for other stacks:

- `python.py`: mypy, ruff, pytest, and `python -m build`.
- `laravel.py`: Pint and `php artisan test`. No typecheck verb,
  because the default Laravel stack has no honest analogue.
- `rust.py`: cargo check, clippy, test, and release build.

To use an example, copy its builders, `VERBS`, `ARG_KEYS`, and
`REQUIRED_TOOLS` into the CONFIG block of your installed
`scripts/ver-runner.py`, replacing the shipped table, and pass
`required_tools=REQUIRED_TOOLS` and `arg_keys=ARG_KEYS` in the
`runner_core.main(...)` call at the bottom of that file.

Adapt the commands to the commands your project runs. A verb
exists only when the project has the command; delete a builder
instead of inventing one. Build is the last step of the battery,
a check, never a delivery step.

A verification table for another stack is a welcome contribution.
Keep the refusal tests honest: path arguments stay inside the
repository, and unknown argument keys halt the runner.
