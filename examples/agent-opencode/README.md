# Agent worker example: OpenCode and agy delegation

An optional example worker that delegates work to a local
command-line agent, OpenCode or agy, through fixed verbs. The worker is
supervised by the conductor like any other worker, or started by
hand for a first proof.

## Verbs

- `opencode-models`: list models from `opencode models`. No
  arguments.
- `agy-models`: list models from `agy models`. No arguments.
- `agy-run`: run one prompt file in plan mode. Arguments:
  `prompt_path`, `workdir`, and `timeout` as for
  `opencode-run`; `model` matching the agy model pattern;
  `effort` one of `low`, `medium`, `high`, `xhigh`, default
  `medium`. The argv is pinned: plan mode, the workdir added
  explicitly, a print timeout, and the prompt text from the
  file. No other mode exists.
- `opencode-run`: run one prompt file. Arguments:
  - `prompt_path`: a file under an allowlisted prompt root.
  - `workdir`: a folder under the workdir allowlist.
  - `model`: a `provider/model` string matching the validated
    pattern.
  - `timeout`: optional, 10 to 1800 seconds, default 600.

The job never carries a command line or inline prompt text. The
prompt lives in a file the owner can read before the run. Output
is bounded to the last 200,000 characters in the job log. A
timeout halts the worker and stops the whole process group.

Fail closed: unknown verb, unknown job keys, unknown argument
keys, malformed job, or invalid arguments halt the worker. A
failed agent run is a normal result.

The delegated agent's self-report is never evidence. Verify its
work through repo runners and file reads.

## Configuration

Allowlists come from a configuration file, never from code:

```sh
cp agent.example.json agent.json
```

Edit `agent.json` so `workdir_allowlist` names the folders the
delegated agent may work in, and `prompt_roots` names the folders
prompt files may live in. With no configuration file, or an
empty allowlist, the worker refuses to start. The live
`agent.json` contains real paths and is never committed.

Mailbox: `mailbox/` beside the script, with `jobs/`,
`status.json`, `audit.log`, and `STOP`.

Native Windows support does not exist yet. The worker refuses to
start on Windows. See `docs/contributing-windows.md`.
