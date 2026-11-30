"""Application-level containment for async LangGraph ToolNode invocations.

Uses the public awrap_tool_call hook; does not patch LangGraph internals.
The hook observes local coroutines, never the terminal state of a remote service.
"""

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class _Scope:
    tasks: set = field(default_factory=set)


class SettledTools:
    """Pair wrap with invoke around the same ToolNode.

    Ordinary failures and caller cancellation cancel and drain local siblings.
    GraphBubbleUp (including interrupts) drains without cancelling, preserving
    completed sibling results. Cancellation-resistant cleanup has no deadline:
    use an external process boundary if bounded termination is required.
    """

    def __init__(self):
        self._scope = ContextVar("settled_tool_scope", default=None)

    async def wrap(self, request, execute):
        scope = self._scope.get()
        if scope is None:
            raise RuntimeError("SettledTools.wrap requires SettledTools.invoke")
        scope.tasks.add(asyncio.current_task())
        return await execute(request)

    async def _drain(self, scope, *, cancel):
        tasks = list(scope.tasks)
        if cancel:
            for task in tasks:
                if not task.done() and not task.cancelling():
                    task.cancel()
        if not tasks:
            return
        drain = asyncio.gather(*tasks, return_exceptions=True)
        # A second cancellation must not abandon siblings during cleanup.
        while not drain.done():
            try:
                await asyncio.shield(drain)
            except asyncio.CancelledError:
                continue
        drain.result()

    async def invoke(self, node, value, config=None):
        from langgraph.errors import GraphBubbleUp

        scope = _Scope()
        token = self._scope.set(scope)
        invocation = asyncio.create_task(node.ainvoke(value, config))
        try:
            # Do not forward repeated caller cancellation into tool cleanup.
            return await asyncio.shield(invocation)
        except GraphBubbleUp:
            await self._drain(scope, cancel=False)
            raise
        except BaseException:
            if not scope.tasks and not invocation.done():
                invocation.cancel()
            await self._drain(scope, cancel=True)
            terminal = _Scope(tasks={invocation})
            await self._drain(terminal, cancel=False)
            raise
        finally:
            self._scope.reset(token)
