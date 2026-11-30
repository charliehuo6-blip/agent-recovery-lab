# Huey: queue loss and unsafe replay after a consumer crash

A local application experiment with **unmodified SqliteHuey 3.5.4**.
The task writes an integer credit to a purpose-built SQLite ledger.
The queue, consumer, dequeue and result storage are actual Huey code;
the ledger is a controlled local effect, not a remote service or real payment.

| Strategy | Cases | Completed once with receipt | Missing posting | Extra postings | Committed but no result |
| --- | ---: | ---: | ---: | ---: | ---: |
| Native restart | 15 | 3 | 9 | 0 | 3 |
| Blind replay | 15 | 12 | 0 | 3 | 0 |
| Durable intent + transactional receipt | 15 | 15 | 0 | 0 | 0 |

Each strategy covers five scenarios repeated 3 times,
including normal-success controls. Failures are gated fixtures, not production rates.
For native/replay, a returned Huey result is the completion receipt. For the
durable strategy, the application receipt is authoritative, even when the
original Huey task result remains absent. That original result is not repaired.

The full study has **51 cases**, **27 hard-killed consumers**, and **291 fresh child processes** including producers, consumers and inspectors.
The 6 additional controls cover concurrent duplicate delivery
and conflicting operation payloads. Every ledger passes SQLite integrity checks
and matches the independent fresh-process reinspection.

Recorded runtime: Windows, Python 3.13.2; matrix execution 154.0 seconds, excluding installation.

## What changed

Native restart cannot redeliver a message already removed from the queue.
A caller that remembers the original request can replay it, but replaying after
the business commit creates a second posting. The application improvement records
intent before enqueue and applies the posting plus receipt in one SQLite transaction.
Recovery scans missing receipts; duplicate deliveries reuse an existing receipt.

This is a tested application of established outbox/idempotency techniques, not
a new delivery algorithm or an upstream Huey bug fix. Huey documents its crash
behavior. The atomicity depends on the local effect and receipt sharing the same
SQLite transaction. HTTP requests, separate databases and lost disks are outside it.

## Reproduce and inspect

- [Setup and failure diagnosis](../integrations/huey/README.md)
- [Raw episodes, protocol, source hashes and manifest](../experiments/huey-v1)
- [Local validation record](huey-validation.json)

```sh
python scripts/audit_huey.py experiments/huey-v1
python scripts/report_huey.py --check
```

These two commands use only the Python standard library and audit saved evidence.
The separate reproduction command actually starts and kills local Huey consumers.
