"""Actual ToolNode contracts; requires the pinned integration environment."""

import asyncio

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt

from recovery_lab.settled_tools import SettledTools


def graph_for(tools, settled=True, handled=False, saver=None):
    supervisor = SettledTools()
    node = ToolNode(
        tools,
        handle_tool_errors=handled,
        awrap_tool_call=supervisor.wrap if settled else None,
    )

    async def run(state, config):
        return await supervisor.invoke(node, state, config)

    return (
        StateGraph(MessagesState)
        .add_node("tools", run if settled else node)
        .add_edge(START, "tools")
        .compile(checkpointer=saver)
    )


def calls(*names):
    return {
        "messages": [
            AIMessage(content="", tool_calls=[{"name": n, "id": n, "args": {}} for n in names])
        ]
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("settled", [False, True])
async def test_sibling_after_error(settled):
    started, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()
    writes = []

    @tool
    async def fail() -> str:
        """Fail after the sibling starts."""
        await started.wait()
        raise ValueError("original")

    @tool
    async def write() -> str:
        """Record a local effect after release."""
        started.set()
        try:
            await release.wait()
            writes.append(1)
            return "written"
        finally:
            finished.set()

    graph = graph_for([fail, write], settled)
    with pytest.raises(ValueError, match="original"):
        await graph.ainvoke(calls("fail", "write"))
    assert finished.is_set() is settled
    release.set()
    await asyncio.wait_for(finished.wait(), 2)
    assert writes == ([] if settled else [1])


@pytest.mark.asyncio
async def test_parallel_success_and_handled_error():
    started = asyncio.Event()

    @tool
    async def first() -> str:
        """Wait for concurrent sibling."""
        await asyncio.wait_for(started.wait(), 2)
        return "first"

    @tool
    async def second() -> str:
        """Release first then return an ordinary tool error."""
        started.set()
        raise ValueError("handled")

    result = await graph_for([first, second], handled=True).ainvoke(calls("first", "second"))
    assert [m.tool_call_id for m in result["messages"][1:]] == ["first", "second"]
    assert [m.status for m in result["messages"][1:]] == ["success", "error"]


@pytest.mark.asyncio
async def test_interrupt_preserves_sibling_and_resumes():
    finished = asyncio.Event()

    @tool
    async def ask() -> str:
        """Ask for a value."""
        return str(interrupt("approve"))

    @tool
    async def other() -> str:
        """Finish while another tool interrupts."""
        await asyncio.sleep(0)
        finished.set()
        return "done"

    graph = graph_for([ask, other], saver=InMemorySaver())
    cfg = {"configurable": {"thread_id": "interrupt-control"}}
    result = await graph.ainvoke(calls("ask", "other"), cfg)
    assert result["__interrupt__"] and finished.is_set()
    result = await graph.ainvoke(Command(resume=True), cfg)
    assert result["messages"][-2].content == "True"


@pytest.mark.asyncio
async def test_repeated_cancellation_waits_for_cleanup():
    started, cleanup, release, done = [asyncio.Event() for _ in range(4)]

    @tool
    async def wait() -> str:
        """Wait until cancelled; then perform cooperative cleanup."""
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleanup.set()
            await release.wait()
            done.set()
        return "unused"

    graph = graph_for([wait])
    task = asyncio.create_task(graph.ainvoke(calls("wait")))
    await started.wait()
    task.cancel()
    await cleanup.wait()
    task.cancel()
    await asyncio.sleep(0)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert done.is_set()


@pytest.mark.asyncio
async def test_cleanup_error_does_not_replace_original_failure():
    started = asyncio.Event()

    @tool
    async def fail() -> str:
        """Raise the initiating error."""
        await started.wait()
        raise ValueError("original")

    @tool
    async def cleanup_error() -> str:
        """Raise during cleanup after cancellation."""
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            raise RuntimeError("cleanup failed")

    with pytest.raises(ValueError, match="original"):
        await graph_for([fail, cleanup_error]).ainvoke(calls("fail", "cleanup_error"))


@pytest.mark.asyncio
async def test_concurrent_scopes_do_not_cancel_each_other():
    supervisor = SettledTools()
    good_started, good_release = asyncio.Event(), asyncio.Event()

    @tool
    async def good() -> str:
        """Wait for an independent invocation to fail."""
        good_started.set()
        await good_release.wait()
        return "survived"

    @tool
    async def bad() -> str:
        """Fail in an independent scope."""
        await good_started.wait()
        raise ValueError("independent")

    # Real graphs provide the ToolRuntime context required by ToolNode.
    node = ToolNode([good, bad], handle_tool_errors=False, awrap_tool_call=supervisor.wrap)

    async def run(state, config):
        return await supervisor.invoke(node, state, config)

    graph = StateGraph(MessagesState).add_node("tools", run).add_edge(START, "tools").compile()
    good_task = asyncio.create_task(graph.ainvoke(calls("good")))
    with pytest.raises(ValueError, match="independent"):
        await graph.ainvoke(calls("bad"))
    assert not good_task.done()
    good_release.set()
    result = await good_task
    assert result["messages"][-1].content == "survived"
