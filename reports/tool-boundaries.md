# Tool failure, local cancellation and remote commitment

A local comparison on unmodified LangGraph 1.2.24 / prebuilt 1.1.3 and Gitea 1.26.4.
The original sibling-lifetime issue is credited to [#9678](https://github.com/langchain-ai/langgraph/issues/9678).
This is an application-level follow-up, not a new upstream bug discovery or an accepted upstream fix.

## Observed outcomes

Each cell is the total persisted comments across three repetitions of one requested comment.
A total of 3 means one per case; 6 means a duplicate in every case. Success controls are not retried.

| Boundary | Baseline | Local settlement | Settlement + journal |
| --- | ---: | ---: | ---: |
| Before dispatch | 6 | 3 | 3 |
| Accepted, commit still pending | 6 | 6 | 3 |
| Committed, response pending | 6 | 6 | 3 |
| No failure | 3 | 3 | 3 |

| Failure-path measurement (9 cases per strategy) | Baseline | Local settlement | Settlement + journal |
| --- | ---: | ---: | ---: |
| Sibling still active when graph error reached caller | 9 | 0 | 0 |
| Extra persisted comments after recovery | 9 | 6 | 0 |

## What the controls establish

**39 cases and 51 persisted comments** were checked against both
Gitea's SQLite comment table and HTTP state after restart. The runner uses 72 fresh
client processes, including recovery and early reconciliation probes; all run locally.

- In all three accepted/guarded cases, a fresh recovery process saw an empty comment list
  while the original request remained pending. It refused to POST. After the proxy forwarded
  the original request and Gitea committed, another fresh process recovered its exact receipt.
- In all three intent-only crash controls, the client exited with code 86 after persisting
  its claim but before HTTP dispatch. Recovery refused, and zero comments existed. This is
  an explicit availability cost: the adapter cannot prove that sending is safe from local state alone.
- All nine normal-success controls completed with one comment. The experiment does not
  count conservative refusal as successful task completion.

## Interpretation

Local cancellation contains local coroutines. It cannot revoke a request already accepted
by another execution context. The guarded adapter closes the *automatic replay* path in these
cases by retaining operation identity and refusing ambiguous absence. It does not make the
remote API transactional or provide distributed exactly-once execution.

Fault boundaries are deliberately gated, and the client recovery action is explicit. There is
no LLM, no production workload, no incident-frequency estimate and no performance comparison.
A separate ToolNode test covers interrupt/resume; the application comparison does not resume
a LangGraph checkpoint. Independent journals, changed operation keys, mutable/deleted markers
and uncooperative background work remain outside the claimed protection.

[Design and attribution](../research/tool-boundaries.md) · [Reproduction](../integrations/langgraph/README.md)
· [Raw evidence](../experiments/tool-boundaries-v1) · [Development checks](../research/tool-boundaries-development.md)
