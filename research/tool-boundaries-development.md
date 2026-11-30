# Development checks and case selection

## Why this case

The investigation considered LangGraph retry/subgraph identity issues
[#9478](https://github.com/langchain-ai/langgraph/issues/9478) and
[#9749](https://github.com/langchain-ai/langgraph/issues/9749). Existing contributors
had already prepared fixes and regression suites. Reimplementing those patches
would not constitute a new discovery. The selected
[#9678](https://github.com/langchain-ai/langgraph/issues/9678) also has an existing
reporter and proposed fix; this project explicitly builds an application-level
boundary experiment rather than competing for that upstream repair.

## Preflight and a failed cleanup design

The first containment implementation cancelled and awaited registered siblings but
did not shield the ToolNode invocation from repeated caller cancellation. Its test
run passed 9 of 10 checks: a second cancellation interrupted asynchronous cleanup,
leaving the test's cleanup-complete event unset. The revised implementation shields
the invocation and drains through further caller cancellations. The same regression
then passed. Additional tests cover independent simultaneous scopes and cleanup
exceptions without replacing the initiating error.

An initial restricted execution environment blocked Windows asyncio loopback setup;
tests were rerun with local socket access. This is not a LangGraph failure.

A one-repeat preflight exercised 13 real Gitea cases and produced 17 persisted
comments. It checked the expected duplicate/refusal patterns and post-restart
database agreement. Source formatting changed during that preflight, so it is not
used as frozen-source evidence or included in the formal counts. The formal run
records its source fingerprints before the first case and uses three repetitions.

## Interpretation discipline

The paired baseline test deliberately expects the known problematic behavior;
passing it means the symptom was observed, not that upstream behavior is correct.
The conservative intent-only crash control is deliberately unresolved. Replacing
that refusal with a retry would improve task completion in this particular fixture
while reopening the indistinguishable accepted-request duplication window.

Evidence audits reconstruct graph-return ordering, HTTP dispatch/commit counts,
durable journal identities, marker receipts and post-restart database state.
Tamper tests remove a case, forge local-settlement evidence and change a database
row while bypassing byte checksums; each must still be rejected semantically.

The public evidence excludes disposable server configuration, credentials and raw
machine-local logs. It retains technical events, source hashes, package versions,
all formal cases and the unresolved controls. No upstream outreach, review or
acceptance is implied by publishing this follow-up.
