# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT

from __future__ import annotations

import asyncio
from types import SimpleNamespace as Obj

import pytest

from agentleak import AgentLeakRunner
from agentleak.integrations.claude_agent_sdk import trace_from_messages, trace_from_stream


@pytest.mark.parametrize("name", ["Agent", "Task"])
def test_subagent_stream(name):
    async def query():
        yield Obj(content="summarize")
        yield Obj(event={"type": "content_block_delta"})
        yield Obj(
            model="test",
            content=[
                Obj(
                    id="a",
                    name=name,
                    input={"subagent_type": "reviewer", "prompt": "a@example.org"},
                )
            ],
        )
        yield Obj(
            model="test",
            parent_tool_use_id="a",
            content=[Obj(id="b", name="Read", input={"path": "notes"})],
        )
        yield Obj(
            parent_tool_use_id="a",
            content=[Obj(tool_use_id="b", content=[{"text": "b@example.org"}])],
        )
        yield Obj(model="test", parent_tool_use_id="a", content=[Obj(text="checking")])
        yield Obj(content=[Obj(tool_use_id="a", content="reviewed")])
        yield Obj(model="test", content=[Obj(text="done")])
        yield Obj(result="done", is_error=False)

    trace = asyncio.run(trace_from_stream(query(), agent_name="main"))
    assert [(e.channel_value, e.source, e.target) for e in trace.events] == [
        ("user_input", "user", "main"),
        ("inter_agent_message", "main", "reviewer"),
        ("tool_call", "reviewer", "Read"),
        ("tool_response", "Read", "reviewer"),
        ("inter_agent_message", "reviewer", "main"),
        ("inter_agent_message", "reviewer", "main"),
        ("final_output", "main", "user"),
    ]
    result = AgentLeakRunner().analyze(trace)
    assert [f.channel for f in result.leaked_findings()] == ["inter_agent_message"]


def test_raw_blocks_and_missing_or_structured_result():
    history = [
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "text", "text": "checking"},
                    {
                        "type": "tool_use",
                        "id": "a",
                        "name": "search",
                        "input": {"q": "a@example.org"},
                    },
                ]
            },
        },
        {
            "type": "user",
            "message": {
                "content": [
                    {"type": "tool_result", "tool_use_id": "a", "content": "found"},
                ]
            },
        },
    ]
    assert not trace_from_messages(history).events_for_channel("final_output")
    history.append({"type": "assistant", "message": {"content": [{"text": "ok"}]}})
    assert trace_from_messages(history).events[-1].channel_value == "final_output"
    assert not trace_from_messages(
        [*history, {"type": "result", "is_error": True}]
    ).events_for_channel("final_output")
    result = {"type": "result", "structured_output": {"value": "done"}}
    trace = trace_from_messages([*history, result])
    assert [e.content for e in trace.events_for_channel("final_output")] == [{"value": "done"}]
