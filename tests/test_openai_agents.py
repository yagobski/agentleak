# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT

from __future__ import annotations

import sys
from types import SimpleNamespace as Obj

import pytest

from agentleak import capture
from agentleak.integrations.openai_agents import tracing_processor


@pytest.fixture
def processor(monkeypatch):
    class TracingProcessor:
        pass

    monkeypatch.setitem(sys.modules, "agents.tracing", Obj(TracingProcessor=TracingProcessor))
    processor = tracing_processor()
    assert isinstance(processor, TracingProcessor)
    return processor


def span(kind, trace_id="one", span_id="child", parent="first", **fields):
    return Obj(
        trace_id=trace_id, span_id=span_id, parent_id=parent, span_data=Obj(type=kind, **fields)
    )


def test_missing_optional_sdk(monkeypatch):
    monkeypatch.setitem(sys.modules, "agents.tracing", None)
    with pytest.raises(RuntimeError, match="pip install openai-agents"):
        tracing_processor()


def test_trace_handoff_filters_history_and_keeps_tool_results_as_sources(processor):
    trace = Obj(trace_id="one")
    with capture() as cap:
        processor.on_trace_start(trace)
        processor.on_span_start(span("agent", span_id="first", name="support"))
        processor.on_span_start(span("turn", span_id="turn", agent_name="support"))
        processor.on_span_end(
            span("response", parent="turn", input="private@example.com", response=None)
        )
        processor.on_span_end(
            span(
                "function",
                name="crm",
                input='{"to":"a@example.com"}',
                output={"email": "b@example.com"},
            )
        )
        processor.on_span_end(span("handoff", from_agent="support", to_agent="billing"))
        processor.on_span_start(span("agent", span_id="second", name="billing"))
        processor.on_span_end(
            span(
                "response",
                parent="second",
                input=[
                    {"role": "developer", "content": "instructions"},
                    {"role": "user", "content": "b@example.com"},
                ],
                response=Obj(output_text="done"),
            )
        )
        processor.on_trace_end(trace)
    assert [(e.channel_value, e.source, e.target) for e in cap.trace.events] == [
        ("user_input", "user", "support"),
        ("tool_call", "support", "crm"),
        ("tool_response", "crm", "support"),
        ("inter_agent_message", "support", "billing"),
        ("final_output", "billing", "user"),
    ]
    assert cap.trace.events[1].content == {"to": "a@example.com"}
    assert cap.trace.events[3].content == [{"role": "user", "content": "b@example.com"}]
    assert {f.channel for f in cap.analyze().leaked_findings()} == {
        "tool_call",
        "inter_agent_message",
    }


def test_interleaved_traces_and_shutdown(processor):
    one, two = Obj(trace_id="one"), Obj(trace_id="two")
    processor.on_trace_start(one)
    with capture() as outer:
        processor.on_span_end(span("function", name="ignored"))
        processor.on_trace_start(one)
        processor.on_span_start(span("agent", span_id="first", name="a"))
        with capture() as inner:
            processor.on_trace_start(two)
            processor.on_span_start(span("agent", "two", span_id="first", name="b"))
            processor.on_span_end(
                span(
                    "generation",
                    input=[{"role": "user", "content": "hi"}],
                    output=[{"role": "assistant", "content": "done"}],
                )
            )
            processor.on_span_end(span("function", "two", name="redacted", input=None, output=None))
            processor.on_span_end(span("handoff", "two", from_agent="b", to_agent=None))
            processor.on_span_end(span("handoff", "two", from_agent="b", to_agent="c"))
            processor.on_trace_end(one)
            processor.force_flush()
            processor.shutdown()
            processor.on_span_end(span("function", "two", name="ignored"))
            processor.on_trace_end(two)
    assert [(e.source, e.target) for e in outer.trace.events] == [("user", "a"), ("a", "user")]
    assert [e.content for e in inner.trace.events] == [{"from_agent": "b", "to_agent": "c"}]


def test_streamed_generation_response_and_nested_span(processor):
    trace = Obj(trace_id="one")
    with capture() as cap:
        processor.on_trace_start(trace)
        processor.on_span_start(span("agent", span_id="first", name="support"))
        processor.on_span_start(span("custom", span_id="wrapper"))
        processor.on_span_end(
            span(
                "generation",
                parent="wrapper",
                input=[],
                output=[
                    {
                        "output": [
                            {
                                "type": "message",
                                "role": "assistant",
                                "content": [{"type": "output_text", "text": "done"}],
                            }
                        ]
                    }
                ],
            )
        )
        processor.on_trace_end(trace)
    (answer,) = cap.trace.events
    assert (answer.channel_value, answer.source, answer.content) == (
        "final_output",
        "support",
        "done",
    )
