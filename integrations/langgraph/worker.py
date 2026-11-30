"""Fresh-process LangGraph/Gitea reproduction and recovery client."""

import argparse
import asyncio
import json
import os
from pathlib import Path

import httpx
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from recovery_lab.effect_journal import EffectJournal, GuardedComment, UnresolvedEffect
from recovery_lab.gitea import body_for
from recovery_lab.settled_tools import SettledTools


async def run(config, action, folder):
    events = []

    def record(event, **fields):
        events.append({"seq": len(events), "event": event, **fields})

    async with httpx.AsyncClient(
        base_url=config["url"],
        auth=(config["username"], config["password"]),
        trust_env=False,
        timeout=20,
    ) as client:

        async def api(method, path, value):
            record("http_start", method=method)
            response = await client.request(method, path, json=value)
            response.raise_for_status()
            record("http_ack", method=method, status=response.status_code)
            return response.json()

        journal = EffectJournal(folder / "journal.db")
        guard = GuardedComment(journal, api, "disposable-gitea", config["username"])

        async def send():
            if config["strategy"] == "guarded":
                return await guard.run(config["operation"], config["endpoint"], "Recovery write")
            response = await api(
                "POST",
                config["endpoint"],
                {"body": body_for(config["operation"], "Recovery write")},
            )
            return response["id"]

        if action == "recover":
            try:
                receipt = await send()
                record("recovery_completed", receipt=receipt)
            except UnresolvedEffect:
                record("recovery_unresolved")
            return {"events": events}

        if config["scenario"] == "claim_without_send":
            identity = journal.identity(
                "disposable-gitea",
                config["endpoint"],
                body_for(config["operation"], "Recovery write"),
            )
            journal.claim(config["operation"], identity)
            record("intent_without_send")
            (folder / "crash.json").write_text(json.dumps(events), encoding="utf-8")
            os._exit(86)

        started, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

        @tool
        async def comment() -> str:
            """Write a comment to the disposable local issue."""
            record("tool_started")
            started.set()
            try:
                if config["scenario"] == "before_dispatch":
                    await release.wait()
                receipt = await send()
                record("tool_completed", receipt=receipt)
                return str(receipt)
            except asyncio.CancelledError:
                record("tool_cancelled")
                raise
            finally:
                record("tool_settled")
                finished.set()

        @tool
        async def fail() -> str:
            """Fail only after the intended effect boundary is reached."""
            await started.wait()
            boundary = {"accepted": "accepted", "committed": "committed"}.get(config["scenario"])
            if boundary:
                async with asyncio.timeout(15):
                    while True:
                        status = (await client.get("/lab/state")).json()
                        if status[boundary]:
                            break
                        await asyncio.sleep(0.01)
            record("failure_triggered", boundary=boundary or "before_dispatch")
            raise ValueError("controlled sibling failure")

        supervisor = SettledTools()
        tools = [comment] if config["scenario"] == "success" else [fail, comment]
        node = ToolNode(
            tools,
            handle_tool_errors=False,
            awrap_tool_call=supervisor.wrap if config["strategy"] != "baseline" else None,
        )

        async def contained(state, config):
            return await supervisor.invoke(node, state, config)

        graph = (
            StateGraph(MessagesState)
            .add_node("tools", node if config["strategy"] == "baseline" else contained)
            .add_edge(START, "tools")
            .compile()
        )
        value = {
            "messages": [
                AIMessage(
                    content="",
                    tool_calls=[{"name": t.name, "id": t.name, "args": {}} for t in tools],
                )
            ]
        }
        try:
            await graph.ainvoke(value)
            record("graph_completed", sibling_settled=finished.is_set())
        except ValueError as error:
            if str(error) != "controlled sibling failure":
                raise
            record("graph_failed", sibling_settled=finished.is_set())
            (folder / "returned.json").write_text(json.dumps(events), encoding="utf-8")
            async with asyncio.timeout(20):
                while not (folder / "release").exists():
                    await asyncio.sleep(0.01)
            release.set()
            await asyncio.wait_for(finished.wait(), 15)
        return {"events": events}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--action", choices=["invoke", "recover"], required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError("output already exists")
    config = json.loads(args.config.read_text())
    result = asyncio.run(run(config, args.action, args.config.parent))
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
