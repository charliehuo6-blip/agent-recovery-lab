# Repeated cancellation: proposed cleanup regression

For environment setup and a single command that checks all expected outcomes, use
the [local quickstart](../QUICKSTART.md).

This standalone test asks whether graph cancellation should wait for cooperative
tool cleanup even when the caller cancels twice. It is a **proposed contract for
review**, not an accepted upstream guarantee or a maintainer-confirmed bug.
Repeated cancellation can intentionally interrupt cleanup; choosing the desired
contract is part of the review.

## Run the standalone test

Copy [langgraph_repeated_cancel.py](langgraph_repeated_cancel.py) into an environment
with LangGraph, pytest and pytest-asyncio, then run:

```sh
python -m pytest langgraph_repeated_cancel.py -q -o asyncio_default_fixture_loop_scope=function
```

The file imports no `recovery_lab` code, makes no network or model calls, and needs
no server, credentials or comparison driver. It deliberately does not start with
`test_`: the expected failing reproduction must be requested explicitly rather
than included in this project's normal test discovery.

To reproduce the recorded baseline from this repository, install the pinned
[integration requirements](../integrations/langgraph/requirements.txt) in a fresh
virtual environment, then run:

```sh
python -m pip install -r integrations/langgraph/requirements.txt
python -m pytest reproducers/langgraph_repeated_cancel.py -q -o asyncio_default_fixture_loop_scope=function
```

When evaluating an upstream candidate, use that candidate's development environment
instead of installing the historical LangGraph pins over it. The baseline result
is **1 passed, 1 failed**, exit status 1. A candidate satisfying the proposed
contract should produce **2 passed**. There is no `xfail` hiding the assertion.

## What the test measures

One real ToolNode runs one asynchronous tool inside a compiled StateGraph:

1. Wait until the tool has started, then cancel the graph invocation.
2. Wait until the tool enters its asynchronous `finally` cleanup.
3. In the double-cancel case, cancel the invocation again and yield once to the
   event loop. In the single-cancel control, do not cancel again.
4. Release the cleanup gate and await the caller's cancellation result.
5. Assert that cleanup completed before cancellation reached the caller.

Events establish the ordering. Five-second timeouts bound stalled tests; no
wall-clock delay selects the fault. The failure assertion is:

```text
graph returned cancellation before tool cleanup finished
```

This is adjacent to [LangGraph #9678](https://github.com/langchain-ai/langgraph/issues/9678),
originally reported by jjhong011001. That issue concerns sibling tools after a
tool error; this test instead isolates caller-driven repeated cancellation with
one tool. It does not establish remote write rollback or exactly-once execution.

## Recorded local controls

Windows, Python 3.13.2, LangGraph 1.2.24, langgraph-prebuilt 1.1.3,
langchain-core 1.8.5, pytest 8.3.5 and pytest-asyncio 0.26.0:

| Mode | Single cancellation | Double cancellation |
| --- | --- | --- |
| Unmodified upstream | Pass | Cleanup assertion fails |
| Illustrative cancel-and-drain wrapper | Pass | Cleanup assertion fails |
| Existing application containment | Pass | Pass |

Each mode ran in three fresh processes: 18 test executions in total. An additional
two-case run against upstream source commit
`3e3dbd42c5329dd404669ccd923c005c814bee3a` reproduced the baseline result.
The [machine-readable record](../reports/repeated-cancellation.json) contains case
outcomes, package versions and SHA-256 hashes of UTF-8 source text normalized to LF.
These are local results; external review has not occurred.

The optional [comparison driver](compare_cancellation.py) runs the same test with
explicit application controls. The naive wrapper is illustrative, **not a test
of another contributor's patch**. Only the test module's ToolNode factory is
replaced for the two application modes; installed upstream modules are unchanged.
Install this project for the contained mode (`python -m pip install -e .`), then:

```sh
python reproducers/compare_cancellation.py --mode upstream --output upstream.json
python reproducers/compare_cancellation.py --mode naive_drain --output naive.json
python reproducers/compare_cancellation.py --mode contained --output contained.json
```

Use a new output path on every run. The first two commands intentionally return
exit status 1. The contained mode uses the existing settlement implementation;
this addition changes neither that implementation nor the frozen real-service
experiment. Protecting cleanup also means waiting indefinitely if cleanup itself
never terminates; this test covers only cooperative asynchronous cleanup.
