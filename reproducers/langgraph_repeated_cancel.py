"""Standalone proposed cancellation contract; no recovery_lab imports or remote calls.

Run: python -m pytest langgraph_repeated_cancel.py -q
The single-cancel case is a control; double cancellation must not abandon cleanup.
"""

import asyncio

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel_count", [1, 2], ids=["single_cancel", "double_cancel"])
async def test_cancellation_waits_for_tool_cleanup(cancel_count):
    started = asyncio.Event()
    cleanup_started = asyncio.Event()
    release_cleanup = asyncio.Event()
    cleanup_finished = asyncio.Event()

    @tool
    async def wait_for_cancellation() -> str:
        """Wait indefinitely, then perform cooperative asynchronous cleanup."""
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleanup_started.set()
            await release_cleanup.wait()
            cleanup_finished.set()
        return "unused"

    graph = (
        StateGraph(MessagesState)
        .add_node("tools", ToolNode([wait_for_cancellation], handle_tool_errors=False))
        .add_edge(START, "tools")
        .compile()
    )
    invocation = asyncio.create_task(
        graph.ainvoke(
            {
                "messages": [
                    AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "name": "wait_for_cancellation",
                                "id": "wait",
                                "args": {},
                            }
                        ],
                    )
                ]
            }
        )
    )
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        invocation.cancel()
        await asyncio.wait_for(cleanup_started.wait(), timeout=5)
        if cancel_count == 2:
            invocation.cancel()
            # Yield to cancellation delivery; no wall-clock sleep selects the fault.
            await asyncio.sleep(0)
        release_cleanup.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(asyncio.shield(invocation), timeout=5)
        assert cleanup_finished.is_set(), "graph returned cancellation before tool cleanup finished"
    finally:
        release_cleanup.set()
        if not invocation.done():
            invocation.cancel()
        await asyncio.gather(invocation, return_exceptions=True)
