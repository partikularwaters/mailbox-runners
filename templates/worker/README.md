# Single-worker template

Copy this folder, rename the worker, and replace the example
verbs with your domain's verbs. One worker owns one domain,
exposes a small list of fixed verbs, and serves one mailbox.

## Files

- `worker.py`: the worker, with example verbs `ping` (read-only)
  and `write-note` (mutating, confirm-gated). The mailbox loop,
  strict job keys, bounded logs, halt rules, and evidence files
  are already wired; your work is the verb table.
- `platform_adapter.py`: the platform layer, duplicated
  byte-identical into each component. Keep the copy with the
  worker.
- `verbs.json`: the machine-readable verb catalog. Keep the
  catalog beside the script and update the catalog in the same
  change as the verbs, so an agent can discover the worker
  before writing its first job.
- `tests/test_worker.py`: verb and refusal tests. Extend the
  tests with every verb you add, because the refusal tests prove
  the boundary each verb claims.

## Making it yours

1. Rename `LABEL` in `worker.py` and `worker` in `verbs.json`.
2. Replace the example verbs. Each verb validates its arguments,
   keeps paths inside an allowlisted root, and returns
   `(ok, exit_code, output)`. Raise `ValueError` for invalid
   arguments; the loop halts, because a job the worker cannot
   validate is a job the worker must not improvise around.
3. Mutating verbs require `args.confirm` equal to the verb name,
   and the owner approves the exact action before the job is
   written. The confirm argument is an intent gate, not
   authentication: anyone who can write to the mailbox can
   invoke every verb the worker exposes.
4. Declare every argument key in `ARG_KEYS` and in `verbs.json`.
   Unknown keys halt the worker.
5. Run the tests: `python3 -m unittest discover -s tests -v`
6. Start the worker by hand, write a `ping` job into
   `mailbox/jobs/001.request.json`, and read
   `001.result.json`. Then register the worker with the
   conductor as kind `single` for supervision.

Perpetual running is earned by proof, not granted at birth.
