# linkding consumer recovery on PostgreSQL

This study runs the same pinned application production code with PostgreSQL 17.12
instead of SQLite for Django models. Huey's task queue and locks remain SQLite.
It complements the historical v1 and v2 evidence, which is retained unchanged.

The proposed production fixes are tracked in upstream
[PR #1571](https://github.com/sissbruecker/linkding/pull/1571) and
[PR #1572](https://github.com/sissbruecker/linkding/pull/1572).
They are not described as accepted changes.

## Question and outcome

Can a real consumer restart repair a snapshot after a kill between two database
saves, and can overlapping producers preserve snapshots created in the same second?

| Production source | Correct pointer after kill and lock flush | Both same-second payloads survive | Distinct-second control |
| --- | --- | --- | --- |
| Original | No | No | Pass |
| Atomic completion only | Yes | No | Pass |
| Asset-specific names only | No | Yes | Pass |
| Both patches | Yes | Yes | Pass |

The full matrix has 16 cases, one run per case. Eight forcibly terminate a real
Huey consumer. Four use the normal startup lock flush and four intentionally omit
it. The remaining eight use a second producer while the first snapshot is paused,
with four distinct-second controls and four same-second collision cases.
All 16 match their stated expectations. Expected broken outcomes are retained,
not counted as successful recoveries.

## What the observations establish

Immediately before the kill, the worker has saved the complete asset but has not
saved the bookmark pointer. The transaction patches place this boundary inside
an atomic block with autocommit disabled; the other variants do not.

A fresh inspector process reads PostgreSQL after termination. With an atomic
patch, the asset update has rolled back and the asset remains pending. Without it,
the complete status has committed even though the bookmark still has no pointer.
Restart with lock flushing processes the pending asset only in the atomic variants.

File creation occurs before the transaction and is not rolled back. The inspector
therefore also records physical gzip files, decompressed fixture payloads and hashes.
The restart must complete the pending work, not merely report a successful task.
Same-second overlap checks show that only the naming variants preserve both payloads.

Without lock flushing, even the atomic variants remain blocked by the stale lock.
This negative control respects linkding's actual startup use of `run_huey -f`.
It does not claim that linkding normally forgets to clear locks.

## Evidence and reproduction

[Setup, execution and diagnosis](../integrations/linkding/postgres/README.md)
describe the fixed upstream commit, frozen patches and local connection settings.
[Portable observations](../experiments/linkding-v3/consumer-results.json) contain
per-case rows, locks, boundaries, killed-process exit codes and file payloads.
[Manifest](../experiments/linkding-v3/manifest.json) pins code and observations.

```text
python scripts/audit_linkding_postgres.py experiments/linkding-v3
```

The offline auditor verifies the observations, including that content-match flags
agree with the actual saved payloads and their hashes. Tests deliberately corrupt
five kinds of evidence to check that the auditor rejects inconsistent results.
An offline audit is not an independent live reproduction.

The first development run stopped after two completed baseline cases because
the driver incorrectly applied a crash-only assertion to a concurrent case.
The assertion was fixed and the complete matrix rerun from new databases and a
fresh output directory. The partial run is not included in the final case count.
This was a harness error, not a failure attributed to either production patch.

## Limits

Recorded locally on Windows with Python 3.13.2, Django 6.0.7, Huey 2.5.5,
psycopg 3.3.2 and PostgreSQL 17.12. No Linux or external developer verification.
One consumer with two thread workers, not multiple independent consumers.
The PostgreSQL server stays running; this does not test server failure or power loss.
Browser and content-type operations use local fixtures, not a running browser.
Database read checks are ordinary queries, not physical integrity scans.
One run per scenario is boundary coverage, not a reliability-rate estimate.

No previously overwritten files are recovered by the filename patch. The atomic
patch does not make database commits and file writes a single transaction.
The separate upstream TestCase cleanup proposal [#1489](https://github.com/sissbruecker/linkding/pull/1489)
is not applied here; these are consumer processes, not TestCase-based unit tests.
