# Delegating to a local command-line agent

**Label: proven** in the author's daily setup, with the OpenCode worker shipped as the optional example in `examples/agent-opencode/`.

## The problem

A cloud agent and a local command-line agent have complementary strengths: the cloud agent holds the conversation and the plan, and the local agent runs beside the code with local tools and local models. Delegating work to the local agent usually means pasting prompts into a terminal and pasting reports back, with no bound on where the local agent works and no evidence beyond the local agent's own summary.

## The actors

- The **human** approves the prompt file, the workdir, and the model for each delegated run, and owns the allowlist configuration.
- The **delegating agent** writes the prompt file, writes the job, reads the result, and verifies the delegated work.
- The **agent worker** runs the local command-line agent as one fixed verb, inside allowlisted folders, with a timeout.
- The **repository runners** verify the delegated work through test, typecheck, status, and diff verbs.

## The worker and its verbs

The example worker exposes two verbs. `opencode-models` lists available models and takes no arguments. `opencode-run` accepts a `prompt_path` naming a prompt file under an allowlisted root, a `workdir` inside the allowlist, a `model` matching a provider and model pattern, and a `timeout` between 10 and 1800 seconds. The worker reads the prompt text from the prompt file, runs the local agent as an argument list with no shell in the workdir, and bounds the output in the job log. Prompt files carry the instructions, so job files stay small and the exact prompt persists as a file the human can read. Allowlists come from `agent.json`, copied from the shipped `agent.example.json` beside the worker script, and the worker refuses to start without `agent.json`.

## Where the human gate sits

The gate sits at the allowlist and at each run. The human defines which folders delegation may touch by writing the allowlist configuration, and the human approves the prompt file, the workdir, and the model before a run job is written. A workdir outside the allowlist is refused before anything runs, and a prompt file outside the allowlisted roots is refused the same way.

## Example job and result

```json
{
  "verb": "opencode-run",
  "args": {
    "prompt_path": "/path/to/example-app/prompts/fix-parser.md",
    "workdir": "/path/to/example-app",
    "model": "provider/model-name",
    "timeout": 900
  }
}
```

The result records the exit code and duration, and the log holds the bounded agent output:

```json
{
  "id": "007",
  "verb": "opencode-run",
  "ok": true,
  "exit_code": 0,
  "error": null,
  "started_at": "2026-12-18T13:40:00+00:00",
  "finished_at": "2026-12-18T13:44:31+00:00",
  "duration_s": 271.4,
  "summary": "opencode-run finished, exit 0, output in log",
  "log": "007.log"
}
```

The delegating agent then verifies through the repository runners: a `test` job for the suite, a `git-diff` job for the change set, and a `git-status` job for leftover files. The verification result files, not the delegated agent's summary, settle whether the delegated work is done.

## The evidence the human checks

The human checks the prompt file that was approved, the run result and log, and the verification results from the repository runners. The three records together answer what was asked, what the delegated agent claimed, and what the repository proves.

## Limits

The allowlist fences the workdir and the prompt file, and the fence does not sandbox the delegated agent inside the workdir. The delegated agent holds whatever authority the delegated agent's own configuration grants, so the allowlist should name folders where that authority is acceptable. Long runs serialize through one worker mailbox, and a timeout halts the worker after recording the timeout result, so a hung delegation needs a human decision before the next run.
