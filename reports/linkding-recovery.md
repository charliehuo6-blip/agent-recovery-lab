# linkding recovery at the snapshot completion boundary

Source: `27b7303baf41bb28babc610ac8eaa486e1ddfab5`. Environment: Django 6.0.7,
Huey 2.5.5, Python 3.13.2, Windows, SQLite. SingleFile and content-type lookup
use local fixtures; database writes, gzip files, task queues, locks, consumer
loops and startup hooks are real. No external page or paid API is used.

## Persistence result

The original helper commits the completed asset before the bookmark pointer.
A process kill between those writes leaves a complete asset outside the
pending-only recovery path. The proposed patch makes those two database writes
atomic, keeping browser and file work outside the transaction. Recovery can
then select the pending asset and complete it.

The service-writer experiment has 12 cases, including eight process terminations
and both empty and existing previous pointers. All match their expected states,
including the original-code failures. The regression fails twice on original
code; the patched regression and two related upstream modules pass all 90 tests.

## Consumer restart and overlapping production

The follow-up runs `Consumer.run()` with two thread workers. It kills the whole
consumer child at the save boundary and starts a fresh consumer. Recovery is
queued by the real startup hooks. The pinned Supervisor configuration already
uses `run_huey -f` to clear stale locks. With that option the lock clears in both
versions, but only the patch preserves pending work for recovery. Without it,
the stale lock blocks recovery. This is a configuration control, not a missing
default in linkding.

A second producer adds a snapshot while the first task holds the snapshot lock.
The trigger skips enqueue, and the active task picks up the new pending asset.
With timestamps two seconds apart, both versions process both assets once and
preserve their different content. The final pointer selects the newer asset.

With both timestamps forced into the same second, the filenames collide. Both
rows become complete, but the earlier row reads the later asset's payload. The
transaction patch does not resolve this separate failure. The experiment tests
a deterministic boundary, not production frequency, and requires no simultaneous
browser execution.

## Reproduction and evidence

[Setup and live commands](../integrations/linkding/README.md) include expected
outcomes and diagnosis. [Saved results](../experiments/linkding-v1) contain
portable observations. Audit them without application dependencies:

```sh
python scripts/audit_linkding.py experiments/linkding-v1
```

This audit does not run the application. `PASS` means the stated expectation was
observed, including known failures; it does not mean every case recovers.

## Limits

All results are local author runs. There is no independent reproduction,
upstream acceptance, or production deployment evidence. The consumer uses short
polling delays and disables periodic jobs. It is invoked directly without
Supervisor, the web server, or a real browser. The overlap case covers one
consumer, two workers and another producer, not multiple independent consumers.
Lock flushing is tested only after the old consumer is confirmed dead.

PostgreSQL, power loss, PDF snapshots, uploads, filesystem transactions, and
repairing pre-existing inconsistent rows are outside the patch. A separate
filename change needs compatibility review and same-second payload tests.

## Validation history

Initial service setup exposed a restricted Windows console lookup and an
incomplete fixture; neither attempt produced recovery evidence. Three initial
related-suite failures came from long temporary paths. A shorter directory
resolved them; the patched suite subsequently passed all 90 tests.

The consumer prototype completed eight cases. A pre-publication rerun hit a
Windows race replacing a progress file while the parent read it. The published
harness retries that transient sharing error for up to two seconds. This was a
test-harness failure, not an application recovery result. Failed attempts remain
distinct from completed live results in the validation record.

The corrected publication run completed seven cases before the last child
failed to emit its ready marker before the deadline; the cause of that startup
timeout was not established. A separate rerun of the final case passed. The
archived eight cases therefore combine seven completed cases and that targeted
rerun, not one uninterrupted eight-case publication run. The repository's
63 core tests also passed locally with normal subprocess permissions.
