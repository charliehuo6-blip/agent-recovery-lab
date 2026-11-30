"""Explicit local comparison controls; never patches an installed upstream module."""

import argparse
import asyncio
import importlib.metadata
import json
from pathlib import Path

import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.prebuilt import ToolNode


def controlled_node(mode, tools, **kwargs):
    if mode == "contained":
        from recovery_lab.settled_tools import SettledTools

        supervisor = SettledTools()
        node = ToolNode(tools, **kwargs, awrap_tool_call=supervisor.wrap)

        async def execute(state, config):
            return await supervisor.invoke(node, state, config)
    else:
        tasks = set()

        async def track(request, execute):
            tasks.add(asyncio.current_task())
            return await execute(request)

        node = ToolNode(tools, **kwargs, awrap_tool_call=track)

        async def execute(state, config):
            try:
                return await node.ainvoke(state, config)
            except BaseException:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise

    return RunnableLambda(execute)


class Results:
    def __init__(self, mode):
        self.mode = mode
        self.rows = []

    def pytest_runtest_setup(self, item):
        # Replace only the test module's factory for these named comparison modes.
        if self.mode != "upstream":
            item.module.ToolNode = lambda tools, **kw: controlled_node(self.mode, tools, **kw)

    def pytest_runtest_logreport(self, report):
        if report.when == "call" or (report.when in ("setup", "teardown") and report.failed):
            self.rows.append(
                {
                    "case": report.nodeid.split("::")[-1],
                    "phase": report.when,
                    "outcome": report.outcome,
                    "cleanup_assertion": report.failed
                    and "graph returned cancellation before tool cleanup finished"
                    in str(report.longrepr),
                }
            )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["upstream", "naive_drain", "contained"], required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output already exists")
    plugin = Results(args.mode)
    code = pytest.main(
        [
            str(Path(__file__).with_name("langgraph_repeated_cancel.py")),
            "-q",
            "-o",
            "asyncio_default_fixture_loop_scope=function",
        ],
        plugins=[plugin],
    )
    result = {
        "mode": args.mode,
        "pytest_exit": int(code),
        "cases": plugin.rows,
        "packages": {
            n: importlib.metadata.version(n)
            for n in (
                "langgraph",
                "langgraph-prebuilt",
                "langchain-core",
                "pytest",
                "pytest-asyncio",
            )
        },
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    raise SystemExit(int(code))


if __name__ == "__main__":
    main()
