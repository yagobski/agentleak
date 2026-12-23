# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Synthetic SDK histories, with no provider or model."""

from __future__ import annotations

from types import SimpleNamespace as Obj

from pydantic import BaseModel

from agentleak import AgentLeakRunner
from agentleak.integrations.agno import trace_from_run
from agentleak.integrations.strands import trace_from_messages


def test_strands_parallel_results_are_sources():
    messages = [
        {"role": "user", "content": [{"text": "lookup"}]},
        {
            "role": "assistant",
            "content": [
                {"text": "checking"},
                {"toolUse": {"name": "crm", "toolUseId": "a", "input": {"to": "a@example.com"}}},
                {"toolUse": {"name": "search", "toolUseId": "b", "input": 0}},
            ],
        },
        {
            "role": "user",
            "content": [
                {
                    "toolResult": {
                        "toolUseId": "b",
                        "status": "error",
                        "content": [{"text": "none"}],
                    }
                },
                {
                    "toolResult": {
                        "toolUseId": "a",
                        "status": "success",
                        "content": [
                            {"json": {"email": "b@example.com"}},
                            {"image": {"source": {"bytes": b"\xff"}}},
                        ],
                    }
                },
            ],
        },
        {"role": "assistant", "content": [{"text": "done"}]},
    ]
    trace = trace_from_messages(iter(messages), agent_name="support")
    assert [e.channel_value for e in trace.events] == [
        "user_input",
        "inter_agent_message",
        "tool_call",
        "tool_call",
        "tool_response",
        "tool_response",
        "final_output",
    ]
    assert trace.events[3].content == "0"
    assert trace.events[4].metadata["status"] == "error"
    assert (trace.events[5].source, trace.events[5].target) == ("crm", "support")
    assert trace.to_dict()["events"][5]["content"] == [{"json": {"email": "b@example.com"}}]
    report = AgentLeakRunner().analyze(trace)
    assert [f.channel for f in report.leaked_findings()] == ["tool_call"]
    assert not trace_from_messages(messages[:2]).events_for_channel("final_output")


def test_agno_prefers_execution_over_messages():
    class Answer(BaseModel):
        summary: str

    run = Obj(
        run_id="test",
        agent_name="support",
        input=Obj(input_content="lookup"),
        tools=[
            Obj(
                tool_call_id="a",
                tool_name="crm",
                tool_args={"to": "a@example.com"},
                result="b@example.com",
            ),
            Obj(tool_call_id="b", tool_name="wait", tool_args={}, result=None),
        ],
        content=Answer(summary="done"),
        messages=[
            Obj(role="user", content="lookup"),
            Obj(role="tool", tool_call_id="a", content="b@example.com"),
        ],
    )
    trace = trace_from_run(run)
    assert (trace.run_id, trace.agent_name) == ("test", "support")
    assert [e.channel_value for e in trace.events] == [
        "user_input",
        "tool_call",
        "tool_response",
        "tool_call",
        "final_output",
    ]
    assert trace.events[-1].content == {"summary": "done"}
    assert [f.channel for f in AgentLeakRunner().analyze(trace).leaked_findings()] == ["tool_call"]


def test_agno_saved_message_fallback():
    trace = trace_from_run(
        {
            "messages": [
                {"role": "user", "content": "previous", "from_history": True},
                {"role": "user", "content": "lookup"},
                {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": "a",
                            "function": {"name": "lookup", "arguments": '{"credit_score":712}'},
                        },
                        {"id": "b", "function": {"name": "write", "arguments": "partial{"}},
                    ],
                },
                {"role": "tool", "tool_call_id": "a", "content": "ok"},
                {"role": "assistant", "content": "done"},
            ]
        },
        run_id="r",
        agent_name="support",
    )
    assert [e.content for e in trace.events] == [
        "lookup",
        {"credit_score": 712},
        "partial{",
        "ok",
        "done",
    ]
    assert (trace.events[3].source, trace.events[3].target) == ("lookup", "support")
    assert not trace_from_run({}).events
