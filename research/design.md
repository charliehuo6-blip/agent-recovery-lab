# Design and failure boundaries

## Two durable stores

The tool service owns a SQLite database with `ticket`, `audit`, `receipt`, `trace`
and `fault` tables. The client owns a separate journal file. Every worker attempt is
a fresh process with the same operation identity. Temporary databases are unique per
episode and never shared across tasks or executor comparisons.

The service's receipt check, version check, ticket mutation and audit append execute
inside one `BEGIN IMMEDIATE` transaction. The receipt key is unique. A duplicate key
with a different intended status is rejected. Trace writes are committed alongside
the tool events they describe. This is a local single-database experiment, not a
claim about transactions across independent remote services.

The client writes its journal to a temporary file, flushes and fsyncs it, then replaces
the journal path. Tests cover abrupt process exit, not host power loss or filesystem
corruption. Journal identity includes the operation and intended status; reusing it
for another operation fails closed.

## Executor contracts

| Executor | Persist pending/done | Server receipt | Version precondition |
|---|---|---|---|
| retry | No | No | No |
| checkpoint | Yes | No | No |
| verified | Yes | Yes | Yes |

On verified restart, lookup precedes another write. A receipt reconciles the previous
commit. On a version conflict, discard the stale snapshot, read again and retry with
the same logical operation key. The three-executor comparison bundles mechanisms;
it is not an ablation isolating receipt lookup from server deduplication or versioning.

## Fault injection

| Condition | Boundary | Failure mechanism |
|---|---|---|
| none | No injection | Baseline execution |
| timeout_before_commit | Before mutation | Retry is safe because no effect happened |
| timeout_after_commit | After mutation, before acknowledgement | Ambiguous success can duplicate effects |
| crash_after_commit | After mutation, before client completion | Pending journal does not prove whether the server committed |
| crash_after_checkpoint | After completion checkpoint, before supervisor acknowledgement | Client completion record avoids another mutation |
| stale_read | Owner changes after snapshot is read | Full-record write can overwrite the concurrent owner update |

The retry executor has no checkpoint; the last crash condition occurs at the equivalent
post-operation acknowledgement boundary. All faults fire once per episode, tracked in
the service database. Timeout results are explicitly injected, without real packet loss.

## What the evidence establishes

The audit side effect distinguishes idempotent-looking final status from duplicate
execution. A ticket being closed twice can look correct unless its history is checked.
The stale-read case checks preservation of an independently updated owner, not just
the requested status. Semantic grading is computed from task inputs, not model text.

The event auditor is independent code, but it consumes records produced by this same
implementation. It is an internal consistency check, not independent third-party
attestation or a cryptographic proof that the experiment happened.

## Existing mechanisms

- [AWS Builders' Library: Making retries safe with idempotent APIs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/)
  discusses operation identity and retry side effects. This project applies these established ideas.
- [SQLite transactions](https://www.sqlite.org/lang_transaction.html) document transaction behavior;
  local receipt and mutation atomicity depends on the same database transaction.
- [Python `os._exit`](https://docs.python.org/3/library/os.html#os._exit) bypasses cleanup handlers.
  It is used only in disposable worker subprocesses at controlled boundaries.
