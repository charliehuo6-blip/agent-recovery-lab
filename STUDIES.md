# Agent Recovery Lab

**A tool commits a write. The agent crashes before recording success. What happens on retry?**

**Try it locally:** [Quickstart: setup, commands, expected output and diagnosis](QUICKSTART.md).
Run real ToolNode cancellation controls on a CPU, then audit the saved Gitea
evidence. No API key, GPU or server is required for this short route.

**Independent review:** [Fixed-commit verification packet](verification/v1/README.md)
includes a live reproduction route, acceptance criteria, portable result bundle
and feedback template. Independent live reproduction is still pending.

**Live Gitea review:** [One-command setup, run and feedback bundle](LOCAL_REVIEW.md).
For individual commands, [run three independent recovery controls](integrations/langgraph/REVIEW.md).
Check an empty lookup while the original write is pending, safe progress before
dispatch, and the unresolved claim-before-send crash window. XBSTACK has provided
technical feedback; this is not yet an independently reproduced result.

## linkding: a real application's snapshot recovery

A killed snapshot worker can leave an asset marked complete without updating
its bookmark's latest-snapshot pointer. A small transaction patch restores
pending-state recovery in a pinned linkding checkout. The study includes
12 service-writer cases, eight consumer/producer cases, and 90 passing tests
on the patched source. linkding's existing startup lock flush is preserved.

The same-second filename collision now has a separate proposed fix. A four-version
consumer comparison isolates each change: atomic completion repairs recovery;
asset-specific filenames preserve both payloads. Both together pass both checks,
and the combined related suite passes 95 tests. The original failure evidence is
retained. All verification is local; there is no upstream acceptance or independent
reproduction yet.

[Reproduce the application case](integrations/linkding/README.md) ·
[Results and limitations](reports/linkding-recovery.md) ·
[Review the two independent fixes](integrations/linkding/PATCH_REVIEW.md)

The [PostgreSQL consumer study](reports/linkding-postgres.md) repeats the four-version
comparison with PostgreSQL 17.12 application data and the existing SQLite Huey queue.
It includes eight forced consumer terminations and four normal overlap controls
across 16 cases. Transaction state, database pointers and actual gzip payloads are
checked separately. [Run or audit it locally](integrations/linkding/postgres/README.md).

[Real browser snapshots](reports/linkding-browser.md) extend that check through
SingleFile and Chrome, including real HTTP content-type detection. Twelve cases
cover normal saves, consumer termination and same-second snapshots. Saved HTML
is reopened with page network requests blocked to check text, CSS and embedded
images. [Reproduce the browser study](integrations/linkding/browser/README.md).

[Snapshot interruption boundaries](reports/linkding-boundaries.md) extend the
experiment across capture, compression, transaction commit and task return.
The comparison also finds a separate failure: a restarted capture can fail while
linkding accepts temporary HTML left by the interrupted attempt. A small output
validation patch rejects that false success and prevents unused retry captures
from being left beside the saved file. The reproduction includes short
subprocess controls and a real browser matrix with two repetitions per scenario.

## Huey consumer crashes can lose tasks or duplicate replayed writes

An unmodified **SqliteHuey 3.5.4** consumer runs a local ledger task. Kill its
process after dequeue and the job is lost, even with task retries configured.
Replay after the ledger commit and the same logical credit can be written twice.
This is a reproduction of Huey's documented delivery boundary, not a new upstream bug.

| Five scenarios × three repetitions | Native restart | Blind replay | Durable intent + transactional receipt |
| --- | ---: | ---: | ---: |
| Completed once with a receipt | 3/15 | 12/15 | 15/15 |
| Missing postings | 9 | 0 | 0 |
| Extra postings | 0 | 3 | 0 |
| Committed but no completion result | 3 | 0 | 0 |

The improvement records intent before enqueue and commits the local write and its
receipt in one SQLite transaction. The result covers **51 cases**, including
concurrent duplicate deliveries and payload conflicts. The effect is a controlled
local ledger write; remote HTTP effects require the different reconciliation
policy demonstrated below. The original missing Huey result remains missing;
the durable strategy uses its application receipt as the completion authority.

[Run the Huey case locally](integrations/huey/README.md) ·
[Results and limits](reports/huey-results.md) · [Evidence](experiments/huey-v1)

## LangGraph: a failed tool batch can still write

An application-level follow-up to the existing
[LangGraph #9678](https://github.com/langchain-ai/langgraph/issues/9678) report,
using **unmodified LangGraph 1.2.24 and a real local Gitea 1.26.4 server**.
One asynchronous tool fails while its sibling is waiting, sending, or awaiting
acknowledgement of a real comment write. Recovery runs in fresh client processes.

| Failure-path outcome (9 cases per strategy) | Original ToolNode + retry | Local cancellation/draining + retry | Draining + durable operation journal |
| --- | ---: | ---: | ---: |
| Sibling active after graph error reached caller | 9 | 0 | 0 |
| Extra persisted comments after recovery | 9 | 6 | 0 |

**Cancelling a coroutine is not cancelling a remote write.** The application layer
records intent before dispatch and refuses to resend an unresolved operation just
because a lookup is empty. In three cases, an early lookup found no comment while
the original request was still pending; after Gitea committed it, a new process
recovered the exact receipt without another POST.

That policy has a cost: three clients crashed after recording intent but before
sending. Recovery refused rather than guessing, leaving zero comments and an
unresolved task. These refusals are retained, not counted as successful completion.

The complete study has **39 cases, 72 fresh client processes and 51 persisted
comments**, with database and HTTP agreement after Gitea restart. Nine normal-success
controls each write once. Separate tests cover parallel tool completion, handled
errors, interrupt/resume, repeated cancellation and journal conflicts.

The original bug and local cancellation proposal belong to the upstream discussion.
This project adds application-level containment, conservative reconciliation and
auditable real-service boundary tests; it does not claim an accepted upstream fix,
distributed exactly-once execution, production incident rates or model evaluation.

[Results](reports/tool-boundaries.md) · [Design and limits](research/tool-boundaries.md)
· [Run locally](integrations/langgraph/README.md) · [Evidence](experiments/tool-boundaries-v1)

```sh
python scripts/audit_tool_boundaries.py experiments/tool-boundaries-v1
python scripts/report_tool_boundaries.py --check
```

These offline checks use only the Python standard library.
The [validation record](reports/tool-boundaries-validation.json) covers 33 project
tests and seven actual ToolNode integration tests; an independent
[installed-package check](reports/tool-boundaries-installation.json) passes the same
seven integration tests. The historical experiments below were reaudited unchanged.

A [standalone repeated-cancellation regression](reproducers/README.md) is available
for upstream review. It reproduces interrupted cleanup without this project's
adapter or a server, with single-cancel and application-containment controls.
The cleanup contract is proposed and has not been approved by upstream maintainers.

## Real-application follow-up: Gitea

The lab now includes an **unmodified Gitea 1.26.4 application** running locally.
Workers post actual issue comments over HTTP. A proxy drops committed responses,
worker processes crash and restart, and concurrent workers contend for one operation.
The auditor checks Gitea's SQLite comment rows and HTTP state again after server restart.

| Strategy | Successful sequential episodes | Extra comments |
|---|---:|---:|
| Retry | 6/15 | 9 |
| Checkpoint | 9/15 | 6 |
| Comment reconciliation | 15/15 | 0 |
| Reconciliation + shared local lock | 15/15 | 0 |

**The concurrency result matters:** marker lookup alone duplicates the comment in
all three deliberately synchronized races. A shared local OS lock avoids duplication
in 3/3; separate lock domains duplicate it in 3/3. This is a same-host coordination
mechanism, not a distributed exactly-once guarantee. Gitea's comment API has no
transactional receipt equivalent to the original synthetic service.

The study contains 60 sequential episodes, nine races and two boundary checks.
All 95 persisted comments match the database export and post-restart HTTP state.
These are repeated fault fixtures, not production incident rates or model-quality scores.

[Application results](reports/gitea-results.md) ·
[Design and reproduction](research/gitea-integration.md) ·
[Raw application evidence](experiments/gitea-v1)

Audit the application records offline with the standard library:

```sh
python scripts/audit_gitea.py experiments/gitea-v1 --check
python scripts/report_gitea.py --check
```

## Original controlled-service experiment

A local systems experiment comparing retry, durable checkpoints, and checkpointing
with transactional idempotency receipts and version checks. Real child processes
crash and restart against a persistent SQLite tool service. Final state and side
effects determine success, not the agent's completion message.

The model-facing task is intentionally small: route a synthetic support ticket.
Qwen2.5-1.5B generates a frozen decision for each task; the executors handle recovery.
This isolates execution mechanics from model decisions. It does not evaluate adaptive
LLM replanning, and it does not introduce a new distributed-systems algorithm.

## Recorded outcome

| Executor | Oracle plans: success | Adapted Qwen plans: success | Duplicate effects per run |
|---|---:|---:|---:|
| Retry | 48/144 | 36/144 | 72 |
| Checkpoint | 72/144 | 54/144 | 48 |
| Verified | 144/144 | 108/144 | 0 |

864 audited episodes across both runs. These are deliberately constructed fault
fixtures, not production success-rate estimates. Qwen chose the correct status on
18/24 tasks; safe execution preserved its six wrong decisions. Its raw output also
failed the strict JSON format in all 24 cases. The adapted condition accepts a single
JSON code fence and does not correct the selected status. [Full results](reports/results.md).

## Run the failure in under a minute

Python 3.11+; the CPU core and tests have no third-party dependencies.

```sh
git clone https://github.com/charliehuo6-blip/agent-recovery-lab.git
cd agent-recovery-lab
export PYTHONPATH=src
python scripts/demo.py
```

In PowerShell, replace `export PYTHONPATH=src` with `$env:PYTHONPATH = "src"`.

The demonstration uses an oracle decision and a crash after the server write:

| Executor | Worker exit codes | Audit side effects | Outcome |
|---|---|---:|---|
| Retry | 86, 0 | 2 | Duplicate write |
| Checkpoint | 86, 0 | 2 | Pending checkpoint cannot resolve the ambiguity |
| Verified | 86, 0 | 1 | Server receipt reconciles the committed operation |

Exit 86 comes from `os._exit`, not a caught Python exception. The `audit` table is
the observable non-idempotent side effect; setting a status alone would hide duplication.

## Inspect the study

- [Results and model parsing failure](reports/results.md)
- [Experiment protocol and boundaries](research/protocol.md)
- [Architecture and failure reasoning](research/design.md)
- [Reproduce locally](research/reproduction.md)
- [Development notes](research/development.md)

Each published run crosses 24 tasks, six conditions and three executors: 432 episodes.
One run uses oracle decisions; one uses the same 24 local Qwen decisions across
paired conditions. Model output, token IDs, per-attempt exit codes, tool events,
final snapshots and source fingerprints are included in `experiments/`.

## Why checkpointing alone is insufficient

```mermaid
sequenceDiagram
    participant Worker
    participant Tool as Tool database
    participant Journal as Client journal
    Worker->>Journal: persist pending operation key
    Worker->>Tool: mutate with operation key
    Tool->>Tool: commit mutation + receipt atomically
    Note over Worker: crash before acknowledgement/checkpoint
    Worker->>Tool: after restart, lookup same operation key
    Tool-->>Worker: recorded receipt
    Worker->>Journal: persist completion
```

The two databases are not one transaction. Recovery works because the server records
the operation identity with the mutation. A different key on retry would defeat this
mechanism. A separate version check rejects stale writes that would overwrite a
concurrent owner change. These mechanisms require tool-service support.

## Verify the evidence

```sh
python -m unittest discover -s tests -v
python -m recovery_lab.audit experiments/oracle-v2
python -m recovery_lab.audit experiments/qwen-v1
python scripts/render_report.py --check
```

The auditor folds events independently of the runner's grader, reconstructs mutations,
checks complete paired coverage, and recomputes counts. Tamper tests cover changed
final state, missing side effects, forged grades and altered receipts. Concurrency
tests submit the same operation key from four threads and verify one committed effect.

All recorded experiments run on a local Windows workstation; model generation uses
an RTX 3060 Laptop with 6 GB VRAM. No paid APIs, cloud training or remote experiment
runners are used. An optional manual GitHub workflow is included but is not triggered
by publication. Model weights, credentials and SQLite working files are excluded.

## Limits

Faults occur at deterministic boundaries and were selected to expose known mechanisms.
The synthetic tasks are not a representative production workload. Timing includes
process startup; the recorded local runs overlap, so it is not an isolated latency
benchmark. Correct recovery cannot repair an incorrect model decision. Server
receipts do not create a general exactly-once guarantee across external systems.
No external adoption, production readiness or general model ranking is claimed.

Apache-2.0. See [third-party attribution](THIRD_PARTY.md) and [citation](CITATION.cff).
