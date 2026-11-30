# Huey consumer crash recovery

**A task leaves the queue, the worker crashes, and `retries=1` does not bring it
back. Blindly replaying the task can instead duplicate an already committed write.**

This is a real SqliteHuey consumer experiment with a small local ledger application.
Huey 3.5.4 is unmodified. No Redis, Docker, GPU, model, API key or paid service is
needed. The ledger is a controlled SQLite effect, not an external service or an
actual financial transaction. See the [measured results](../../reports/huey-results.md).

## Known upstream behavior and scope

Huey's [consumer shutdown documentation](https://huey.readthedocs.io/en/stable/guide.html#consumer-shutdown-and-interrupted-tasks)
describes loss of tasks interrupted by a consumer crash. Its dequeue removes the
message before execution; task retries handle exceptions that reach the consumer,
not an abruptly terminated process. An interruption hook cannot run after a hard
process kill. This experiment measures that documented boundary; it does not claim
discovery of an upstream bug or an upstream-approved fix.

The installed `api.py`, `storage.py` and `consumer.py` were compared with the
[3.5.4 release source](https://github.com/coleifer/huey/tree/5aba8d35a2504a35be46d39734d02eebb1471c62).
Their normalized source hashes are pinned in the evidence and checked by the auditor.
The application uses public task, consumer, result and queue-count APIs. It does
not patch Huey internals or directly edit Huey's queue database.

## Run locally

Use an existing clone of this repository and start in its root. Python 3.13.2 on
Windows is verified; the project requires Python 3.11+, but other environments are
not covered by the published validation. Dependencies are free. Installation may
download packages; the experiment itself uses only local files, threads and child
processes, with no network services.

Windows PowerShell:

```powershell
py -3.13 -m venv .venv-huey
.venv-huey\Scripts\python.exe -m pip install --require-hashes -r integrations/huey/requirements.txt
.venv-huey\Scripts\python.exe -m pip install -e .
.venv-huey\Scripts\python.exe integrations/huey/run.py --work experiments/local/huey-work --output experiments/local/huey-evidence --repeats 1
.venv-huey\Scripts\python.exe scripts/audit_huey.py experiments/local/huey-evidence
```

Both run directories must be new and separate. Private work contains the live
databases and diagnostic logs. The output directory contains portable JSON evidence.
The default `--repeats 3` produces the 51-case matrix; `--repeats 1` runs 17 cases.
On the recorded Windows machine, the formal matrix took 154 seconds and a separate
one-repeat run using a freshly installed non-editable package took 55 seconds,
excluding installation. These are local measurements, not timing guarantees.
For another run choose new directory names. Do not publish the private work folder.

On macOS/Linux use `python3.13 -m venv .venv-huey` and
`.venv-huey/bin/python` in place of the Windows interpreter. These commands are
provided for portability and have not been validated on those platforms here.
With uv, use `uv pip install --python .venv-huey --require-hashes -r integrations/huey/requirements.txt`
followed by `uv pip install --python .venv-huey -e .`; a complete local package
cache permits `--offline`. The published installation was verified using uv.

The run prints `Recorded ...` for each completed case, then:

```text
Recorded 17 cases. Run scripts/audit_huey.py to verify outcomes.
```

The one-repeat audit should report:

| Strategy | Cases | Completed once | Missing posting | Extra postings | Committed without result |
| --- | ---: | ---: | ---: | ---: | ---: |
| native | 5 | 1 | 3 | 0 | 1 |
| replay | 5 | 4 | 0 | 1 | 0 |
| durable | 5 | 5 | 0 | 0 | 0 |

It also reports 97 fresh child processes, nine hard-killed consumers, one
concurrency control and one payload-conflict control. A failed baseline is an
expected measured outcome, not a suppressed exception: the auditor checks the
exact missing or duplicate effect and the process evidence before accepting it.

## Strategies and fault boundaries

- **Native:** enqueue once, restart the actual consumer, and do not manufacture
  a replacement message. A probe verifies that the restarted consumer works.
- **Replay:** after a failure, the experiment's caller supplies the same remembered
  request again. This is an application retry policy, not automatic Huey recovery.
- **Durable:** commit a stable operation key and payload before enqueue. A recovery
  scan enqueues intents without receipts. The task commits its ledger posting and
  receipt atomically; concurrent/repeated deliveries return the same receipt.

| Scenario | Exact interruption | Expected boundary |
| --- | --- | --- |
| `enqueue_gap` | Producer exits with code 86 before enqueue; durable intent was already committed | Queue cannot discover a request never enqueued; the durable scan can |
| `before_effect` | Entire consumer process killed after the task begins, before the write | Message is no longer queued; the write is absent |
| `inside_transaction` | Entire consumer killed after posting INSERT, before receipt/COMMIT | SQLite rolls back the incomplete transaction |
| `after_commit` | Entire consumer killed after business commit, before task returns to Huey | Effect survives but original Huey result is absent |
| `success` | No fault | Every strategy writes once and receives its normal result |

The task records a boundary event and flushes it before creating a gate marker.
The parent waits for that marker, kills and waits for the entire consumer process,
then starts recovery in a new process. Sleeps only poll gates/results; they do not
select the fault boundary. Threads are used inside the real Huey consumer for
Windows compatibility; the process containing all of them is terminated.

The two extra controls concurrently deliver the same key to two consumer threads
and reject reuse of an operation key with a different amount. After each case,
fresh inspector processes reopen the ledger and queue. Evidence retains both the
original missing Huey result and the application receipt; recovery does not repair
the old Huey result key or disguise it as a successful upstream retry.

## Application improvement

The [LedgerOutbox](../../src/recovery_lab/ledger_outbox.py) stores immutable intents,
postings and unique receipts in one local SQLite file. `BEGIN IMMEDIATE` serializes
the posting-plus-receipt transaction. Reusing a key with different arguments fails.
The queue submission occurs outside that transaction: a crash can lose the enqueue
or deliver it twice, so recovery rescans unfinished intents and task execution is
idempotent at the business-write boundary.

This is an application of established outbox and idempotency techniques. It is not
a general reliable-queue replacement. It requires an operational recovery scan,
stable operation keys, the same database file, cooperative callers and durable
storage. Requests lost before intent commit, permanent task failures, expired work,
disk loss, remote writes and effects in another database require different handling.
It preserves one **committed posting**, not one task execution. Repeated scans can
produce redundant queue messages, although those messages cannot duplicate this
transactional effect. The study does not measure throughput or production failure rates.

The native and replay strategies use Huey's result as the completion receipt; the
durable strategy uses its application receipt. This explicit contract change is
why it can resolve a committed operation while the old Huey result stays missing.

## Diagnose a failed reproduction

| Symptom | Check |
| --- | --- |
| Import error or wrong version | Install the pinned requirements and project with the same environment Python |
| Existing/overlapping directories | Choose two fresh, separate `--work` and `--output` paths |
| Consumer exits before the gate | Inspect the case's private `.log`; this is not counted as a successful injected failure |
| Gate or child timeout | Check local process restrictions, CPU load and file permissions; the harness kills and waits for a surviving child |
| SQLite lock error | Use a local writable disk, not a synchronized/network folder; keep different runs in separate directories |
| Audit assertion | Preserve the evidence and check its exact case/version/source hashes; do not change the expected outcome to hide it |
| Run interrupted | `status.json` remains incomplete unless all cases finish; rerun into new directories |

To inspect the published evidence without installing Huey:

```sh
python scripts/audit_huey.py experiments/huey-v1
python scripts/report_huey.py --check
```

Share the portable evidence plus Python/OS version when reporting a mismatch.
Private logs may contain machine paths and should be reviewed before sharing.
Nothing in this workflow posts comments, opens a PR or triggers remote CI.
