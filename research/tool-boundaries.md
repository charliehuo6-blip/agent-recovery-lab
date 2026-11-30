# When a failed tool batch has not stopped writing

This follow-up connects an existing LangGraph recovery problem to a real local
Gitea application. The question is operational: **when the graph returns an error,
what work is still alive, and what may recovery safely repeat?**

## Prior report and scope

[LangGraph issue #9678](https://github.com/langchain-ai/langgraph/issues/9678),
reported by `jjhong011001`, supplies the original event-gated reproduction:
an asynchronous ToolNode with `handle_tool_errors=False` propagates one tool's
exception while another coroutine remains active. Its `asyncio.gather` does not
cancel and await the remaining children on that ordinary-error path.

The discussion already proposes cancelling and awaiting siblings, distinguishes
local cleanup from remote commitment, and includes another contributor's proposed
upstream fix. This study does not claim discovery of the bug or that repair idea.
The inspected upstream revision is `3e3dbd42c5329dd404669ccd923c005c814bee3a`;
the exercised distributions are LangGraph 1.2.24 and prebuilt 1.1.3.
No upstream source is modified. No maintainer review, assignment, merged PR or
external adoption is claimed. The application layer here is independently tested
through the public `awrap_tool_call` hook and `ToolNode.ainvoke` interface.

The contribution is a real-application boundary experiment and a conservative
recovery adapter: real comment writes, a persisted operation journal, fresh client
processes, and database verification after application restart. It measures the
window between an empty reconciliation lookup and a later server-side commit.

## Three strategies

1. **Baseline:** unmodified ToolNode; after failure, a new client process posts
   the same logical comment. The original coroutine may still be running.
2. **Settled:** `SettledTools` cancels and drains local siblings before ordinary
   errors reach the caller. A new client still retries the comment naively.
3. **Guarded:** the same containment plus `EffectJournal` and `GuardedComment`.
   A transaction records the operation and destination/payload digest before POST.
   A restart first inspects that record. An unresolved operation performs a marker
   lookup; a unique exact body from the expected author supplies a receipt.
   An empty lookup refuses automatic replay because an accepted request may
   still commit. A completed record reuses its receipt.

The journal uses a SQLite primary key and `BEGIN IMMEDIATE` to serialize claims
among cooperating connections to the same local file. A changed destination or
payload cannot reuse an operation key. It is not a distributed coordination service.
All retries must reuse the original key and journal; new keys or separate journal
files bypass this protection.

## Execution boundaries

| Case | Fault trigger | What recovery must consider |
| --- | --- | --- |
| Before dispatch | Comment coroutine is waiting at an application event | Cancellation can prevent the first POST. |
| Accepted, not yet committed | Local HTTP proxy has accepted the POST but gates its forwarding to Gitea | The client can be cancelled while the proxy remains able to commit. A negative lookup is not proof of non-execution. |
| Committed, response pending | Gitea returned HTTP 201 to the proxy; its response to the client is gated | Cancellation cannot remove the existing comment. |
| Success | No failure or gate | Every strategy must complete one normal write. |
| Intent-only crash | Client calls `os._exit(86)` after committing its journal claim, before HTTP dispatch | A fresh client cannot distinguish this from an in-flight write, so it refuses automatic replay. |

The proxy runs in a different execution context from the client and forwards to
an unmodified Gitea 1.26.4 process. The accepted case represents a service or proxy
which continues work after a client disconnects; it is not a claim that Gitea itself
delays every accepted request in this way. Gates establish ordering, not production
failure frequencies. No comment is inserted directly into the application database.

For the accepted/guarded case, a separate recovery process runs while the request
is still gated. It observes no comment and refuses to POST. The gate is released,
Gitea commits, the initial client terminates, and another fresh process reconciles
the persisted comment. This is the key control against unsafe check-then-retry.

## Local containment contract

`SettledTools` keeps a separate context-local set of tool tasks for each invocation.
Ordinary exceptions cancel unfinished children and wait for cleanup. The invocation
is shielded so repeated caller cancellation does not repeatedly interrupt cleanup.
The original error is preserved even if a sibling's cleanup raises. For
`GraphBubbleUp`, including interrupts, siblings drain without cancellation; a
separate test checks interruption and resume with an in-memory checkpointer.

The integration uses async HTTP tools. Cancelling a local coroutine cannot stop
an already running thread, a spawned subprocess, or a remote request. Tools that
suppress cancellation indefinitely can also prevent containment from returning;
there is no bounded cleanup or forced termination guarantee. An external process
boundary is needed if bounded termination is required. Unregistered background
tasks spawned inside tools are outside the tracked set.

ToolNode's `handle_tool_errors=True` is a different policy: it converts ordinary
errors to tool messages and waits for siblings instead of failing this invocation.
A control verifies that handled errors still work, but it is not the experiment's
fail-fast error contract. The study contains no LLM and makes no model-quality claim.

## Recovery limits

- The journal is not atomically committed with Gitea. Refusal after an intent-only
  crash is an intentional loss of liveness, not an automatically repaired case.
- Receipt matching assumes the recorded comments remain visible, unchanged and
  uniquely associated with the expected author. Deleted/edited comments, listing
  failures, forged or duplicate markers require investigation. A completed local
  receipt is not a continuous check that a comment still exists.
- Gitea provides no transactional idempotency key for this endpoint. This adapter
  does not claim exactly-once remote execution, rollback, or automatic compensation.
- The same-host journal guards cooperating writers. It is not designed for shared
  network filesystems, multiple independent journals, or an adversarial writer.
- The experiment uses actual graph execution but explicit fresh-process recovery
  at the tool boundary, not LangGraph checkpoint resume. Interrupt/resume is tested
  separately; neither test establishes full agent-level recovery across all graphs.
- Only the recorded Windows/Python environment was exercised. Three repetitions
  of fixed fault cases do not estimate incident rates or statistical reliability.

[Results](../reports/tool-boundaries.md) ·
[Reproduce](../integrations/langgraph/README.md) ·
[Raw evidence](../experiments/tool-boundaries-v1)
