# Agent Recovery Lab

What actually happened when a worker stopped halfway through a tool call?

This project tests recovery by stopping real processes and checking the resulting
database rows, files and remote writes. It includes experiments with linkding,
LangGraph, Gitea and Huey, plus small patches with reproducible failure cases.
All experiments run locally without paid APIs or hosted infrastructure.

## Start with linkding

A snapshot can look complete in the task log while its database pointer is missing,
its file has been overwritten, or its content came from a previous capture.
The experiments check those outcomes independently of the task's return value.

| Problem | Proposed change | Upstream PR |
| --- | --- | --- |
| Worker stops between asset completion and bookmark update | Commit both database changes together | [#1571](https://github.com/sissbruecker/linkding/pull/1571) |
| Assets created in the same second share a filename | Give each asset a distinct filename | [#1572](https://github.com/sissbruecker/linkding/pull/1572) |
| A retry accepts old temporary output or leaves a new capture unused | Remove old output before capture and check the exit code | [#1573](https://github.com/sissbruecker/linkding/pull/1573) |

**Status checked December 1, 2026:** all three PRs are open, not merged.
Local results are published. Independent live reproduction is still pending.
Submitting a PR is not evidence of upstream acceptance.

The latest study uses real SingleFile and Chrome captures, PostgreSQL application
data and a SQLite Huey queue. Nine scenarios run twice on two source variants.
The 36 observations include 20 clean restarts, four normal saves, four restarts
with unused capture files, four false successes and four correctly reported
capture failures. These are controlled fault cases, not production failure rates.

One harness failure required a focused rerun. The original batches, incomplete
observation and unused HTML files are retained alongside the final comparison.
The related service/task suite passes 94 tests; the standalone SingleFile PR
passes its seven service tests without the other two patches.

**[Read the case study](reports/linkding-boundaries.md)** ·
**[Try the short independent check](verification/linkding-v1/README.md)** ·
**[Run the real browser comparison](integrations/linkding/boundaries/README.md)**

## Check the evidence without installing dependencies

From this checkout, with Python 3.11 or later:

```text
python scripts/audit_linkding_boundaries.py experiments/linkding-v5
```

Expected output: `PASS: 36 boundary observations`.
This checks recorded coverage, hashes, file contents and outcome classifications.
It is an audit of the existing evidence, not an independent execution of the faults.
The short live check above needs Python 3.13, Git and Django; it launches real
child processes but does not need Chrome, PostgreSQL, a model or a GPU.

## Other recovery boundaries

| Study | What it demonstrates | Read or run |
| --- | --- | --- |
| LangGraph with Gitea | Cancelling a tool does not undo a remote write; refusing an ambiguous retry trades availability for avoiding duplicates | [Results](reports/tool-boundaries.md), [local review](LOCAL_REVIEW.md) |
| Huey | Restart can lose dequeued work; blind replay can duplicate an effect; local transactional receipts change the recovery outcome | [Results](reports/huey-results.md), [verification packet](verification/v1/README.md) |
| Gitea concurrency | A lookup alone cannot prevent concurrent duplicate writes; a shared local lock has a limited coordination scope | [Results](reports/gitea-results.md) |
| Controlled tool service | Durable receipts can recover an execution without correcting a wrong model decision | [Results](reports/results.md), [quickstart](QUICKSTART.md) |

An external contributor reported three passing checks in a separate SQLite policy
fixture on macOS. This is [external policy evidence](reports/external-policy-check.md),
not an independent run of the Gitea/LangGraph integration.

The project does not claim distributed exactly-once execution, production readiness
or improved model reasoning. Windows is the validated platform for this project's
live integrations. Independent live runs on other platforms remain open.

## Current milestone

The implementation and local evidence are ready for external review. The next work
is one independent reproduction and responding to concrete upstream feedback.
New applications and broader fault matrices are outside this milestone.

[Milestone status and completion criteria](MILESTONE.md) ·
[Full study index and historical results](STUDIES.md) ·
[Third-party attribution](THIRD_PARTY.md) · [Citation](CITATION.cff)

Apache-2.0.
