# Read-only inspection workers

**Label: proven as a pattern** in the author's daily setup, with a GitHub Actions inspection worker as the working example of the pattern.

## The problem

Agents constantly need facts from external systems: did the continuous-integration run pass, which job failed, what does the failed log say. Giving the agent general access to the external system's command-line tool grants write authority along with read authority, because the same tool that lists runs can rerun, cancel, and delete. The human wants the facts without the authority.

## The actors

- The **human** defines the inspection surface and owns the credentials the inspection tool uses.
- The **agent** asks inspection questions through read verbs and cites result files.
- The **inspection worker** exposes only read verbs over the external system and holds no write verbs at all.

## The worker and its verbs

The pattern worker wraps the GitHub CLI with three read verbs: `runs` lists recent workflow runs with a bounded limit, `view` shows one run by numeric identifier with status, conclusion, and jobs, and `log-failed` returns a bounded tail of the failed job log. Arguments are typed and bounded: the limit has a range, the run identifier must be numeric, and the log tail has a fixed maximum. Rerun, cancel, and comment operations have no verbs, and the absence of write verbs is the security property.

The pattern generalizes to any external system with a command-line tool: cloud dashboards, issue trackers, deployment platforms, and monitoring tools. The recipe is constant: enumerate the questions the agent actually asks, pin each question to one read verb with bounded arguments, and leave every write operation without a verb.

## Where the human gate sits

The gate sits at the verb list, and the gate is the whole design. Because every verb reads and no verb mutates, individual jobs need no approval, and mailbox access to an inspection worker grants only the ability to ask the pinned questions. Read-only workers are a low-risk first worker for a new domain, and a domain should earn write verbs only after the read surface has proven useful.

## Example job and result

```json
{"verb": "runs", "args": {"limit": 5}}
```

```json
{
  "id": "009",
  "verb": "runs",
  "ok": true,
  "exit_code": 0,
  "error": null,
  "started_at": "2026-12-18T15:20:00+00:00",
  "finished_at": "2026-12-18T15:20:02+00:00",
  "duration_s": 1.8,
  "summary": "5 runs listed, latest completed with success",
  "log": "009.log"
}
```

When the latest run failed, the agent follows with `view` for the run identifier and `log-failed` for the bounded failure output, and the three result files together answer what failed and why, without the human opening a browser.

## The evidence the human checks

The human checks the run identifiers, conclusions, and timestamps in the result logs against the external system when a claim matters. The numbered job sequence shows which questions were asked and in what order, so an agent conclusion drawn from a stale run is visible as a conclusion drawn from an early job number.

## Limits

Read verbs still spend rate limits and still reveal whatever the pinned questions reveal, so argument bounds and question choice remain design decisions. Credentials belong to the inspection tool's own configuration on the machine, never in job files. An external system whose read tool prints secrets into output needs output filtering in the verb, or the domain needs a different inspection route.
