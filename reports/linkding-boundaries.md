# Interrupted captures can be reported as successful

A consumer stops after SingleFile has written a temporary HTML file. On restart,
the next capture fails. linkding checks whether the file exists, finds the previous
attempt's output, compresses it and marks the snapshot complete. The database
transaction and unique filename fixes do not prevent this false success.

The proposed patch removes an existing temporary output before starting a new
capture and checks the process exit code afterward. It changes six production
lines in `singlefile.py`. A failed retry then produces a failed asset with no
latest-snapshot pointer. This is failure detection, not automatic recovery from
a broken browser installation.

[Run the experiment](../integrations/linkding/boundaries/README.md) ·
[Small patch and service tests](../integrations/linkding/patches/03-singlefile-output-validation.patch) ·
[Machine-readable observations](../experiments/linkding-v5/consumer-results.json)

## Comparison

Both variants use linkding `27b7303baf41bb28babc610ac8eaa486e1ddfab5` with the
previous atomic completion and filename patches. Only the second variant adds
SingleFile output validation. Production source hashes are recorded in the result.
There are two repetitions of each scenario on each variant.

The matrix has 36 observations: four normal saves, 20 clean successful restarts,
four restarts that leave unused capture files, four false successes without output
validation, and four correctly reported
capture failures with the patch. The related SQLite service/task suite passes
94 tests. Twelve short subprocess observations check the validation rules
separately. These counts are also available in the
[result summary](../experiments/linkding-v5/summary.json).

The final matrix combines two execution batches. The initial run completed 35
cases, then its last case stopped on a harness assertion about Windows `taskkill`
status before recording the capture process's exit. That observation is incomplete,
not a pass. After separating those two exit statuses, all four capture-termination
cases were rerun with fresh databases. The matrix uses 32 unaffected observations
and those four reruns. The [original batches](../experiments/linkding-v5/batches/)
retain the superseded observations and the incomplete case. The rerun also uses
a clean checkout with the published patches applied in order.

| Scenario | Existing two patches | With output validation |
| --- | --- | --- |
| Normal save | Completes | Completes |
| Consumer killed while Chrome waits for CSS | Recaptures on restart | Recaptures on restart |
| Consumer killed after temporary HTML is written | Saves the previous output and leaves a new temporary file | Recaptures without leftover temporary output |
| Consumer killed during gzip compression | Replaces gzip using previous output and leaves a new temporary file | Replaces the incomplete gzip without leftover temporary output |
| Consumer killed before bookmark save | Transaction rolls back, then capture completes | Same |
| Consumer killed after commit | Keeps the completed snapshot without recapturing | Same |
| Consumer killed in the post-execute hook | Keeps the completed snapshot without recapturing | Same |
| Retry cannot start its browser | Incorrectly completes using old output | Reports failure |
| Retry's SingleFile process tree is killed | Incorrectly completes using old output | Reports failure |

These are deterministic boundary tests, not a production reliability estimate.
The failure cases deliberately preserve the consumer during the retry so it can
observe the capture process exiting. A real Chrome capture produces the leftover
file in the first attempt. The harness does not fabricate that HTML.

## How the boundaries are tested

The local page contains text, an external stylesheet and a PNG. For the
mid-capture case, the HTTP server holds the CSS response after Chrome requests it.
For the compression case, instrumentation pauses after writing and flushing
64 bytes of HTML into gzip, before its trailer is written. The driver terminates
only its own consumer process tree and then inspects PostgreSQL from a separate
process before starting the replacement consumer.

The two retry failures are different. One supplies a nonexistent Chrome executable
to the real SingleFile CLI. The other starts a real capture and kills its process
tree while Chrome is waiting for CSS. The observed exit codes, file presence and
database outcomes are recorded separately.

In the false-success cases, the temporary file's hash is unchanged across the
failed retry and matches the decompressed final snapshot. This identifies the
accepted output as the previous capture. With the patch, that temporary file
is absent after the failed capture and no gzip is published.

The reused HTML in these browser cases is valid. The finding is false reporting
of a failed retry as a successful capture, not demonstrated corruption of an
already completed snapshot. Rejection of new output from a failed process is covered
by the separate subprocess control, not by a claimed browser write interruption.

The final file audit found another consequence in four ordinary restart cases.
With the existing temporary file still present, SingleFile wrote the retry to a
name ending in ` (2).tmp`. linkding compressed the original filename instead.
The saved gzip contains the earlier capture timestamp; the unused temporary HTML
contains a later timestamp. Both have the same fixture text, so this does not
demonstrate loss of changed page content. The
[orphan-output evidence](../experiments/linkding-v5/orphan-outputs.json) preserves
both hashes, timestamps and offline render checks. These four cases are not
counted as clean recoveries. Removing old temporary output before launching
prevents this outcome in the matching patched cases.

The fixed version must reject those captures. Clean recovery cases must have
one complete asset, a matching bookmark pointer, one readable gzip, no temporary
files, no remaining lock and no pending assets. A committed snapshot must not
trigger another capture. Saved HTML is opened in a separate Chrome process with
HTTP and HTTPS requests blocked, checking the text, computed CSS and embedded PNG.

Huey dequeues work before executing it. There is no separate durable acknowledgment
step in this setup. Recovery relies on linkding's startup scan of pending assets
and its existing lock-flushing behavior. Task-level success alone is insufficient:
linkding catches capture errors internally, so the asset's terminal status matters.

## Review without the full environment

The short subprocess controls take the real production function and launch small
Python children. They cover successful output, missing output, nonzero exits with
old or newly written output, and a zero exit that leaves only an old file. These
controls isolate the validation rules; the browser matrix supplies application
evidence. The zero-exit stale-file control is synthetic and is not a claim about
the observed SingleFile failure's exit code.

```text
python scripts/audit_linkding_boundaries.py experiments/linkding-v5
```

This command checks the published observations and hashes using the standard
library. It does not independently reproduce the live experiment. Setup and live
commands are in the linked reproduction guide.

## Limits

All runs are local on Windows with PostgreSQL 17.12, a SQLite Huey queue,
SingleFile 2.0.75 and Chrome. PostgreSQL stays alive; there is no power-loss or
database-crash claim. One consumer uses two threads. The fixture is small and
does not establish capture fidelity for arbitrary websites. The test does not
cover multiple independent consumers, disk exhaustion or user-interface behavior.

Removing an old temporary output deliberately prevents reuse of a previous
attempt. It does not remove completed snapshots. The patch does not validate all
possible HTML contents and does not implement cleanup for every failed capture.
No upstream acceptance or independent reproduction is claimed. Development
attempts and environment details are recorded with the evidence.
