# Three recovery cases to run independently

For automatic environment setup and a small feedback ZIP, use the
[local review launcher](../../LOCAL_REVIEW.md). The commands below let you run
individual cases directly.

Can an empty lookup justify sending a write again? This small live run separates
three answers using unmodified LangGraph and a disposable local Gitea server.
It reuses the original integration's worker, proxy and recovery policy. No new
recovery algorithm or upstream LangGraph fix is claimed.

| Case | Boundary | Required outcome |
| --- | --- | --- |
| `pending` | Proxy holds the original POST; fresh recovery sees an empty lookup | Recovery sends no POST; releasing the original produces one comment; later recovery finds its receipt |
| `undispatched` | Sibling is cancelled and settled before the journal claim and HTTP send | Fresh recovery makes the first POST and completes with one comment |
| `ambiguous` | Process exits after durable claim but before sending | Recovery finds nothing and refuses; zero comments, operation still unresolved |

The third case is an availability limitation, not a successful task completion.
The experiment knows where it killed the worker; the recovery process does not.
An empty lookup, a local lease expiry or an elapsed timeout cannot prove that an
earlier remote request can no longer commit. The second case only progresses
because execution stopped before the send path and no dispatch claim was made.
It does not repair the claim-before-send crash window.

## Setup

Use Git, Python 3.13 and Gitea 1.26.4. The author's validation uses Windows and
Python 3.13.2. Other operating systems remain unverified. Downloads are free;
the run uses only local CPU, child processes and IPv4 loopback sockets.

From the repository root, create a virtual environment:

```sh
python -m venv .venv-review
```

Activate it with `.venv-review\Scripts\Activate.ps1` in PowerShell, or
`source .venv-review/bin/activate` in a POSIX shell. Then:

```sh
python -m pip install -r integrations/langgraph/requirements.txt
python -m pip install --no-deps .
git rev-parse HEAD
```

Record that commit in your feedback. For reproducibility, use a detached checkout
of the full commit linked in your invitation, not a moving branch. The runner
also fingerprints every source file used by these cases.

Download the platform binary from the
[official Gitea 1.26.4 directory](https://dl.gitea.com/gitea/1.26.4/).
On POSIX systems make it executable. Gitea requires Git on PATH.

## Run

Replace `/path/to/gitea` with the downloaded binary path. On Windows this can be
a quoted path ending in `gitea.exe`.

```sh
python integrations/langgraph/review_cases.py --binary /path/to/gitea --work experiments/local/review-work --output experiments/local/review-evidence
python scripts/audit_review_cases.py experiments/local/review-evidence
```

Both commands must exit 0. Expected summary:

```json
{
  "result": "PASS",
  "cases": {
    "pending": "PASS: empty lookup; no redispatch; original commits once",
    "undispatched": "PASS: cancelled before claim/send; fresh recovery writes once",
    "ambiguous": "PASS: zero writes; remains unresolved (availability limitation)"
  },
  "persisted_comments": 2,
  "client_processes": 7
}
```

PASS means the declared boundary and limitation were observed. It does not mean
all three tasks completed. The auditor checks proxy ordering, child-process
events, durable journal state, Gitea's database and HTTP reads after server restart.
No sleeps are used to choose the commit order; events gate the original request.
Timeouts bound failed runs rather than deciding the expected result.

To run just one case, add `--case pending`, `--case undispatched` or
`--case ambiguous`. Use new work and evidence directories for each invocation.
The individual cases expect 1, 1 and 0 comments, and 3, 2 and 2 client processes,
respectively. They do not depend on earlier runs.

## Results and failure diagnosis

The evidence folder contains `protocol.json`, `episodes.jsonl`, `persistence.json`,
`status.json` and `manifest.json`. They include source/binary hashes, software
versions, proxy events, journal states and comment snapshots. No automatic upload
occurs. Keep the separate work folder private: it contains generated credentials,
databases and logs. Never share that folder.

| Failure | What to check |
| --- | --- |
| Missing binary or imports | Same activated environment, installed requirements, actual binary path |
| Existing directories | Choose two new non-nested directories; nothing is overwritten |
| Gitea startup failure | Git on PATH and the private server log; redact paths and credentials before sharing excerpts |
| Gate timeout / child failure | Preserve partial evidence and inspect private logs; a timeout is not PASS |
| Audit assertion | Preserve the original files; record the failing command, do not edit results to pass |
| Source hash mismatch | Audit with the exact checkout that generated the evidence |
| Optimized Python | Remove `-O` and unset `PYTHONOPTIMIZE` |

The full three-case run is smaller than the original 39-case study. See the
[author's measured validation](../../reports/recovery-review-validation.json)
for per-case local runtime (about 32 to 45 seconds in the final self-check).
Installation time is not included; this is not a performance benchmark.

## Send useful feedback

Review the five evidence files before sharing. A reply can be this short:

```text
Commit:
OS / Python / Gitea:
Case(s) I actually ran:
Result: PASS / failed at ...
Does this boundary occur in my application? Yes / no / unsure, because ...
Evidence: attached five files, or a link
```

Reading the code or auditing archived evidence is welcome; label it accordingly.
An independent live reproduction requires actually running the server and workers.
No production data, API keys, model or paid service is needed.

## Why these controls are separate

[XBSTACK's technical review](https://github.com/xbstack/langgraph-timeout-resume-side-effect-repro/issues/1#issuecomment-7273349760)
identified the delayed-original-write case as a useful missing regression in
their fixtures and requested a separate undispatched control. They reviewed the
pinned README but explicitly had not independently run the Gitea fixture.
That is external technical feedback, not an independent reproduction or endorsement.
Their commit-before-timeout fixture and this empty-lookup-before-commit case test
different boundaries. No comment or pull request is submitted by this runner.

In a December 1 follow-up, the reviewer reported three passing cases in a separate
SQLite policy fixture. They still had not run the live integration. See the
[external check record](../../reports/external-policy-check.md) for the fixed source,
environment and limits of that result.
