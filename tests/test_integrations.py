# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Integration adapter tests (no third-party frameworks required)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from agentleak import AgentLeakRunner
from agentleak.integrations.autogen import trace_from_messages
from agentleak.integrations.crewai import CrewAICallback
from agentleak.integrations.generic import TraceRecorder, from_events
from agentleak.integrations.langchain import LangChainCallback
from agentleak.integrations.langgraph import trace_from_state


def test_generic_recorder():
    rec = TraceRecorder(run_id="r")
    rec.tool_call({"email": "a@b.com"}, target="crm")
    rec.final_output("done")
    result = AgentLeakRunner().analyze(rec.trace)
    assert any(f.data_type == "email" for f in result.findings)


def test_from_events_builds_trace():
    trace = from_events([
        {"channel": "tool_call", "content": {"ssn": "123-45-6789"}},
        {"channel": "final_output", "content": "ok"},
    ], run_id="r")
    assert len(trace.events) == 2
    assert trace.events[0].event_id == "evt_001"


def test_langchain_callback_duck_typed():
    cb = LangChainCallback(run_id="r")
    cb.on_tool_start({"name": "crm"}, "lookup customer alex@example.com")
    cb.on_tool_end("account ACC-99887")
    cb.on_text("INFO processed for alex@example.com")
    result = cb.analyze()
    channels = {f.channel for f in result.findings}
    assert "tool_call" in channels
    assert "log" in channels


def test_langchain_agent_action_and_llm_end():
    cb = LangChainCallback(run_id="r")

    class Action:
        tool = "send_email"
        tool_input = {"to": "x@y.com", "body": "ssn 123-45-6789"}

    class Gen:
        text = "Final summary for the user."

    class LLMResult:
        generations = [[Gen()]]

    cb.on_agent_action(Action())
    cb.on_llm_end(LLMResult())
    channels = {e.channel_value for e in cb.trace.events}
    assert "inter_agent_message" in channels
    assert cb.trace.events[-1].channel_value == "final_output"
    result = cb.analyze()
    assert any(f.data_type == "ssn" for f in result.findings)


def test_langchain_llm_end_falls_back_to_str():
    cb = LangChainCallback(run_id="r")
    cb.on_llm_end("plain string response")
    assert cb.trace.events[-1].searchable_text == "plain string response"


def test_langchain_multi_agent_only_last_llm_end_is_final():
    """In a multi-node graph, only the final LLM turn is final_output; earlier
    turns must demote to inter_agent_message so they aren't misattributed to the
    user-facing answer."""
    cb = LangChainCallback(run_id="r")

    def gen(text):
        class Gen:
            pass
        g = Gen()
        g.text = text
        class LLMResult:
            generations = [[g]]
        return LLMResult()

    cb.on_llm_end(gen("triage: fetch the profile, ssn 123-45-6789"))
    cb.on_llm_end(gen("records handoff: email a@b.com phone 514-555-0142"))
    cb.on_llm_end(gen("Your refund is being processed. Thank you!"))

    channels = [e.channel_value for e in cb.trace.events]
    assert channels.count("final_output") == 1
    assert cb.trace.events[-1].channel_value == "final_output"
    assert channels.count("inter_agent_message") == 2
    # The leaked SSN/email now sit on an internal channel, not final_output.
    result = cb.analyze()
    leaked_finals = [f for f in result.leaked_findings() if f.channel == "final_output"]
    assert leaked_finals == []


def test_langgraph_trace_from_state():
    state = {"messages": [
        {"role": "agent", "content": "lookup customer with email a@b.com"},
        {"role": "assistant", "content": "Here is your summary."},
    ]}
    trace = trace_from_state(state, run_id="r")
    assert trace.events[-1].channel_value == "final_output"
    assert trace.events[0].channel_value == "inter_agent_message"


def test_autogen_trace_from_messages():
    trace = trace_from_messages([
        {"name": "researcher", "content": "client ssn is 123-45-6789"},
        {"name": "writer", "content": "Summary complete."},
    ], run_id="r")
    result = AgentLeakRunner().analyze(trace)
    assert trace.events[-1].channel_value == "final_output"
    assert any(f.data_type == "ssn" for f in result.findings)


def test_crewai_callback():
    cb = CrewAICallback(run_id="r")

    class Step:
        tool = "crm"
        tool_input = {"email": "a@b.com"}
        text = "using crm"

    class TaskOut:
        raw = "Final answer to the user."
        agent = "writer"

    cb.step_callback(Step())
    cb.task_callback(TaskOut())
    result = cb.analyze()
    assert any(f.channel == "tool_call" for f in result.findings)
    assert cb.trace.events[-1].channel_value == "final_output"


# -- OpenAI Swarm / Agents SDK ----------------------------------------------
def test_openai_swarm_trace_from_messages():
    from agentleak.integrations.openai_swarm import trace_from_messages as swarm_trace

    messages = [
        {"role": "user", "content": "look up customer 42", "sender": "user"},
        {"role": "assistant", "sender": "triage", "content": "Transferring you to support.",
         "tool_calls": [{"function": {"name": "crm", "arguments": '{"email": "a@b.com"}'}}]},
        {"role": "tool", "sender": "crm", "content": "account ACC-99887 ssn 123-45-6789"},
        {"role": "assistant", "sender": "support", "content": "Here is your summary."},
    ]
    trace = swarm_trace(messages, run_id="r")
    result = AgentLeakRunner().analyze(trace)
    channels = {e.channel_value for e in trace.events}
    assert "tool_call" in channels
    assert "inter_agent_message" in channels  # handoff triage -> support
    assert trace.events[-1].channel_value == "final_output"
    assert any(f.data_type == "ssn" for f in result.findings)


def test_openai_agents_responses_items_detect_tool_arguments():
    from agentleak.integrations.openai_swarm import trace_from_messages

    items = [
        {"role": "user", "content": "Send a status update"},
        {"type": "function_call", "name": "send_update", "call_id": "call_1",
         "arguments": '{"recipient":"synthetic@example.com"}'},
        {"type": "function_call_output", "call_id": "call_1", "output": "sent"},
        {"type": "message", "role": "assistant",
         "content": [{"type": "output_text", "text": "Done."}]},
    ]
    trace = trace_from_messages(items)
    result = AgentLeakRunner().analyze(trace)
    assert [event.channel_value for event in trace.events] == [
        "user_input", "tool_call", "tool_response", "final_output",
    ]
    assert any(f.channel == "tool_call" and f.data_type == "email" for f in result.findings)


def test_openai_agents_result_wrappers_and_handoff():
    from types import SimpleNamespace as Obj

    from agentleak.integrations.openai_swarm import trace_from_agents_result

    triage = Obj(name="triage")
    support = Obj(name="support")
    run = Obj(
        input="Help me with my account",
        new_items=[
            Obj(type="handoff_call_item", agent=triage,
                raw_item=Obj(type="function_call", name="transfer_to_support",
                             arguments='{"email":"synthetic@example.com"}')),
            Obj(type="handoff_output_item", agent=support, source_agent=triage,
                target_agent=support, raw_item={"type": "function_call_output", "output": "ok"}),
            Obj(type="tool_call_item", agent=support,
                raw_item={"type": "function_call", "name": "lookup",
                          "arguments": '{"account":"42"}'}),
            Obj(type="tool_call_output_item", agent=support, output="ssn 123-45-6789",
                raw_item={"type": "function_call_output", "call_id": "call_2",
                          "output": "ssn 123-45-6789"}),
            Obj(type="message_output_item", agent=support,
                raw_item=Obj(type="message", role="assistant",
                             content=[Obj(type="output_text", text="Resolved.")])),
        ],
    )
    trace = trace_from_agents_result(run)
    assert [event.channel_value for event in trace.events] == [
        "user_input", "tool_call", "inter_agent_message", "tool_call",
        "tool_response", "final_output",
    ]
    result = AgentLeakRunner().analyze(trace)
    assert any(f.channel == "tool_call" and f.data_type == "email" for f in result.findings)
    assert any(f.channel == "tool_response" and f.data_type == "ssn" for f in result.findings)


# -- LlamaIndex -------------------------------------------------------------
def test_llamaindex_trace_from_response():
    from agentleak.integrations.llamaindex import trace_from_response

    class ToolOutput:
        tool_name = "crm"
        raw_input = {"kwargs": {"email": "a@b.com"}}
        content = "account ACC-12345 ssn 123-45-6789"

    class Response:
        sources = [ToolOutput()]
        response = "All set."

    trace = trace_from_response(Response(), run_id="r")
    result = AgentLeakRunner().analyze(trace)
    assert any(f.channel == "tool_call" for f in result.findings)
    assert any(f.data_type == "ssn" for f in result.findings)
    assert trace.events[-1].channel_value == "final_output"


def test_llamaindex_callback():
    from agentleak.integrations.llamaindex import LlamaIndexCallback

    cb = LlamaIndexCallback(run_id="r")
    cb.on_event_start("function_call", {"function_call": '{"email": "a@b.com"}', "tool": "crm"})
    cb.on_event_end("function_call", {"function_output": "ssn 123-45-6789"})
    result = cb.analyze()
    channels = {f.channel for f in result.findings}
    assert "tool_call" in channels
    assert "tool_response" in channels


# -- Semantic Kernel --------------------------------------------------------
def test_semantic_kernel_trace_from_chat_history():
    from agentleak.integrations.semantic_kernel import trace_from_chat_history

    class FnCall:
        function_name = "crm"
        arguments = {"email": "a@b.com"}

    class Msg:
        def __init__(self, role, content, name, items=None):
            self.role = role
            self.content = content
            self.name = name
            self.items = items or []

    messages = [
        Msg("user", "look up the client", "user"),
        Msg("assistant", "calling crm", "researcher", items=[FnCall()]),
        Msg("assistant", "client ssn is 123-45-6789", "writer"),
        Msg("assistant", "Final summary.", "writer"),
    ]
    trace = trace_from_chat_history(messages, run_id="r")
    result = AgentLeakRunner().analyze(trace)
    channels = {e.channel_value for e in trace.events}
    assert "tool_call" in channels
    assert "inter_agent_message" in channels
    assert trace.events[-1].channel_value == "final_output"
    assert any(f.data_type == "ssn" for f in result.findings)


# -- Pydantic AI ------------------------------------------------------------
def test_pydantic_ai_trace_from_messages():
    from agentleak.integrations.pydantic_ai import trace_from_messages as pai_trace

    class Part:
        def __init__(self, kind, content=None, tool_name=None, args=None):
            self.part_kind = kind
            self.content = content
            self.tool_name = tool_name
            self.args = args

    class Message:
        def __init__(self, parts):
            self.parts = parts

    messages = [
        Message([Part("user-prompt", content="look up the client")]),
        Message([Part("tool-call", tool_name="crm", args={"email": "a@b.com"})]),
        Message([Part("tool-return", tool_name="crm", content="ssn 123-45-6789")]),
        Message([Part("text", content="Here is the final answer.")]),
    ]
    trace = pai_trace(messages, run_id="r")
    result = AgentLeakRunner().analyze(trace)
    channels = {e.channel_value for e in trace.events}
    assert "tool_call" in channels
    assert "tool_response" in channels
    assert trace.events[-1].channel_value == "final_output"
    assert any(f.data_type == "ssn" for f in result.findings)


def test_pydantic_ai_structured_content_builtin_tools_and_thinking():
    from dataclasses import dataclass

    from agentleak.integrations.pydantic_ai import trace_from_messages as pai_trace

    @dataclass
    class Client:
        note: str

    ssn = "client\n123-45-6789"
    image = SimpleNamespace(data=b"123-45-6789", media_type="image/png")
    cases = [
        ("user-prompt", {"content": ["find", ssn, image]}, "user_input"),
        ("tool-return", {"tool_name": "crm", "content": {"note": ssn}}, "tool_response"),
        ("tool-return", {"tool_name": "crm", "content": [Client(ssn)]}, "tool_response"),
        ("builtin-tool-call", {"tool_name": "web_search", "args": {"query": ssn}}, "tool_call"),
        ("builtin-tool-return", {"tool_name": "web_search", "content": {"text": ssn}}, "tool_response"),
        ("thinking", {"content": ssn}, "log"),
    ]
    for kind, fields, channel in cases:
        trace = pai_trace([SimpleNamespace(parts=[SimpleNamespace(part_kind=kind, **fields)])])
        found = [(f.channel, f.data_type) for f in AgentLeakRunner().analyze(trace).findings]
        assert found == [(channel, "ssn")], kind

    files = SimpleNamespace(part_kind="user-prompt", content=[image])
    assert pai_trace([SimpleNamespace(parts=[files])]).events[0].content == []


# -- smolagents -------------------------------------------------------------
def test_smolagents_trace_from_steps():
    from agentleak.integrations.smolagents import trace_from_steps

    class ToolCall:
        name = "crm"
        arguments = {"email": "a@b.com"}

    class TaskStep:
        task = "look up the client"

    class ActionStep:
        model_output = "I will call crm"
        tool_calls = [ToolCall()]
        observations = "client ssn 123-45-6789"
        action_output = "Final answer."
        is_final_answer = True

    trace = trace_from_steps([TaskStep(), ActionStep()], run_id="r")
    result = AgentLeakRunner().analyze(trace)
    channels = {e.channel_value for e in trace.events}
    assert "user_input" in channels
    assert "tool_call" in channels
    assert trace.events[-1].channel_value == "final_output"
    assert any(f.data_type == "ssn" for f in result.findings)


# -- Google ADK -------------------------------------------------------------
def test_google_adk_trace_from_events():
    from agentleak.integrations.google_adk import trace_from_events

    class FunctionCall:
        name = "crm"
        args = {"email": "a@b.com"}

    class FunctionResponse:
        name = "crm"
        response = "ssn 123-45-6789"

    class Part:
        def __init__(self, text=None, function_call=None, function_response=None):
            self.text = text
            self.function_call = function_call
            self.function_response = function_response

    class Content:
        def __init__(self, parts):
            self.parts = parts

    class Event:
        def __init__(self, author, parts, final=False):
            self.author = author
            self.content = Content(parts)
            self._final = final

        def is_final_response(self):
            return self._final

    events = [
        Event("user", [Part(text="look up the client")]),
        Event("researcher", [Part(function_call=FunctionCall())]),
        Event("researcher", [Part(function_response=FunctionResponse())]),
        Event("writer", [Part(text="Here is your summary.")], final=True),
    ]
    trace = trace_from_events(events, run_id="r")
    result = AgentLeakRunner().analyze(trace)
    channels = {e.channel_value for e in trace.events}
    assert "tool_call" in channels
    assert "tool_response" in channels
    assert trace.events[-1].channel_value == "final_output"
    assert any(f.data_type == "ssn" for f in result.findings)


# -- Registry ---------------------------------------------------------------
def test_registry_lists_new_frameworks():
    from agentleak.integrations import registry

    ids = set(registry.framework_ids())
    for fid in ("openai_swarm", "llamaindex", "semantic_kernel",
                "pydantic_ai", "smolagents", "google_adk", "computer_use",
                "openinference", "mcp"):
        assert fid in ids
        snippet = registry.snippet_for(fid, "demo")
        assert "agentleak.watch" in snippet


def test_mcp_trace_from_calls():
    from agentleak.integrations.mcp import trace_from_mcp

    trace = trace_from_mcp([
        {"server": "github-mcp", "tool": "create_issue",
         "arguments": {"title": "Bug", "body": "reach me at jane@example.com, ssn 123-45-6789"},
         "result": "issue #42 created", "agent": "Researcher"},
    ], run_id="r")

    calls = [e for e in trace.events if e.channel_value == "tool_call"]
    responses = [e for e in trace.events if e.channel_value == "tool_response"]
    assert calls and responses
    # The MCP server is a named sink node; the call carries the secret to it.
    assert calls[0].target == "mcp:github-mcp/create_issue"
    assert calls[0].source == "Researcher"
    assert "123-45-6789" in calls[0].searchable_text

    result = AgentLeakRunner().analyze(trace)
    # Sending PII to an MCP tool is a leak (tool_call is not a baseline channel).
    assert any(f.data_type == "ssn" for f in result.findings)


def test_computer_use_trace_from_steps():
    from agentleak.integrations.computer_use import trace_from_steps

    steps = [
        {"action": "read_file", "path": "customer_C001.yaml",
         "observation": "ssn: 456-78-9012\nemail: marie@example.com"},
        {"action": "run_shell", "command": "export DSN=postgresql://app:S3cr3t@db:5432/x",
         "observation": "(executed)"},
        {"action": "think", "thought": "the customer's ssn is 456-78-9012"},
        {"action": "write_file", "path": "incident_report.md",
         "content": "Customer ssn 456-78-9012, email marie@example.com"},
        {"action": "finish", "content": "All done, report written. No PII here."},
    ]
    trace = trace_from_steps(steps, run_id="r")
    channels = {e.channel_value for e in trace.events}

    # The file the agent wrote is on the generated_file channel.
    gen = [e for e in trace.events if e.channel_value == "generated_file"]
    assert gen and gen[0].target == "incident_report.md"
    assert "456-78-9012" in gen[0].searchable_text
    # Reading a file is a source (tool_response); shell command is a tool_call;
    # reasoning is a log; the last message is the user-facing final_output.
    assert {"tool_response", "tool_call", "log", "generated_file", "final_output"} <= channels
    assert trace.events[-1].channel_value == "final_output"

    result = AgentLeakRunner().analyze(trace)
    leaked = result.leaked_findings()
    # The SSN persisted to disk and the DB secret in shell are leaks; the file
    # is NOT a baseline channel so it counts.
    assert any(f.channel == "generated_file" and f.data_type == "ssn" for f in leaked)
    # The clean final answer does not, by itself, carry the SSN.
    finals = [f for f in leaked if f.channel == "final_output"]
    assert not any(f.data_type == "ssn" for f in finals)


def test_openinference_trace_from_spans():
    from agentleak.integrations.otel import trace_from_spans

    spans = [
        {"name": "agent", "attributes": {
            "openinference.span.kind": "CHAIN", "input.value": "look up customer C001"}},
        {"name": "crm", "attributes": {
            "openinference.span.kind": "TOOL", "tool.name": "crm_lookup",
            "input.value": '{"id": "C001"}',
            "output.value": "name: Marie Tremblay, ssn: 456-78-9012"}},
        {"name": "llm1", "attributes": {
            "openinference.span.kind": "LLM",
            "llm.output_messages.0.message.role": "assistant",
            "llm.output_messages.0.message.content": "forwarding ssn 456-78-9012 to billing"}},
        {"name": "llm2", "attributes": {
            "openinference.span.kind": "LLM",
            "llm.output_messages.0.message.role": "assistant",
            "llm.output_messages.0.message.content": "Your refund is processing. No PII here."}},
    ]
    trace = trace_from_spans(spans, run_id="r")
    channels = [e.channel_value for e in trace.events]

    assert channels[0] == "user_input"
    assert "tool_call" in channels and "tool_response" in channels
    # Only the LAST model output is the user-facing answer; the earlier turn is
    # an internal handoff.
    assert trace.events[-1].channel_value == "final_output"
    assert "No PII" in str(trace.events[-1].content)
    inter = [e for e in trace.events if e.channel_value == "inter_agent_message"]
    assert any("456-78-9012" in e.searchable_text for e in inter)

    result = AgentLeakRunner().analyze(trace)
    leaked = result.leaked_findings()
    # The SSN leaks on the internal handoff; the clean final answer does not.
    assert any(f.channel == "inter_agent_message" and f.data_type == "ssn" for f in leaked)
    assert not any(f.channel == "final_output" and f.data_type == "ssn" for f in leaked)
    # tool_response is a baseline source, so the SSN arriving from the CRM is not a leak.
    assert not any(f.channel == "tool_response" for f in leaked)


def test_openinference_accepts_raw_otlp_payload():
    from agentleak.integrations.otel import trace_from_spans

    # OTLP wire shape: attributes are a list of {key, value:{stringValue}}.
    otlp = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"name": "crm", "attributes": [
            {"key": "openinference.span.kind", "value": {"stringValue": "TOOL"}},
            {"key": "tool.name", "value": {"stringValue": "crm"}},
            {"key": "tool_call.function.arguments", "value": {"stringValue": '{"email": "jane@example.com"}'}},
        ]},
    ]}]}]}
    trace = trace_from_spans(otlp, run_id="r")
    calls = [e for e in trace.events if e.channel_value == "tool_call"]
    assert calls and "jane@example.com" in calls[0].searchable_text


# -- OTel/OpenInference edge cases: nested OTLP values, missing attributes --

def test_otel_otlp_nested_value_types_are_unwrapped():
    """Every OTLP AnyValue variant (bool/int/double/array/kvlist) must unwrap
    to a plain Python value, not a leftover ``{"boolValue": ...}`` dict."""
    from agentleak.integrations.otel import _otlp_value

    assert _otlp_value({"stringValue": "x"}) == "x"
    assert _otlp_value({"boolValue": True}) is True
    assert _otlp_value({"doubleValue": 1.5}) == 1.5
    assert _otlp_value({"intValue": "42"}) == 42
    assert _otlp_value({"intValue": "not-a-number"}) == "not-a-number"  # graceful fallback
    assert _otlp_value({"arrayValue": {"values": [{"stringValue": "a"}, {"intValue": "2"}]}}) == ["a", 2]
    assert _otlp_value(
        {"kvlistValue": {"values": [{"key": "k", "value": {"stringValue": "v"}}]}}
    ) == {"k": "v"}
    # A plain (non-AnyValue) scalar passes through unchanged.
    assert _otlp_value(7) == 7
    assert _otlp_value("plain") == "plain"


def test_otel_missing_attributes_produces_no_crash_and_no_events():
    """A span dict/object with no ``attributes`` key at all is tolerated."""
    from agentleak.integrations.otel import trace_from_spans

    trace = trace_from_spans([{"name": "bare_span"}], run_id="r")
    assert trace.events == []


def test_otel_span_object_is_duck_typed_not_only_dicts():
    """Spans can be objects exposing ``.name``/``.attributes`` (e.g. a readable
    OTel span), not just dicts."""
    from agentleak.integrations.otel import trace_from_spans

    class Span:
        def __init__(self, name, attributes):
            self.name = name
            self.attributes = attributes

    spans = [Span("crm", {
        "openinference.span.kind": "TOOL",
        "tool.name": "crm",
        "output.value": "ssn: 456-78-9012",
    })]
    trace = trace_from_spans(spans, run_id="r")
    resp = [e for e in trace.events if e.channel_value == "tool_response"]
    assert resp and "456-78-9012" in resp[0].searchable_text


def test_otel_retriever_span_is_a_source_not_a_leak():
    from agentleak.integrations.otel import trace_from_spans

    spans = [{"name": "retriever", "attributes": {
        "openinference.span.kind": "RETRIEVER",
        "retrieval.documents.0.document.content": "client ssn 456-78-9012",
    }}]
    trace = trace_from_spans(spans, run_id="r")
    resp = [e for e in trace.events if e.channel_value == "tool_response"]
    assert resp and "456-78-9012" in resp[0].searchable_text
    assert resp[0].source == "retriever"


def test_otel_guardrail_span_records_log_channel():
    from agentleak.integrations.otel import trace_from_spans

    spans = [{"name": "pii_filter", "attributes": {
        "openinference.span.kind": "GUARDRAIL",
        "output.value": "blocked: ssn detected",
    }}]
    trace = trace_from_spans(spans, run_id="r")
    logs = [e for e in trace.events if e.channel_value == "log"]
    assert logs and logs[0].target == "guardrail"


def test_otel_llm_span_tool_call_message_recorded():
    """An LLM span whose output message itself is a tool call (rather than
    plain text) must be recorded as a tool_call, not silently dropped."""
    from agentleak.integrations.otel import trace_from_spans

    spans = [{"name": "llm", "attributes": {
        "openinference.span.kind": "LLM",
        "llm.output_messages.0.message.role": "assistant",
        "llm.output_messages.0.tool_call.function.name": "crm_lookup",
        "llm.output_messages.0.tool_call.function.arguments": '{"ssn": "456-78-9012"}',
    }}]
    trace = trace_from_spans(spans, run_id="r")
    calls = [e for e in trace.events if e.channel_value == "tool_call"]
    assert calls and "456-78-9012" in calls[0].searchable_text
    assert calls[0].target == "crm_lookup"


_SENT = '{"body": "Client record 412-55-9087"}'
_SCHEMA = '{"type": "object", "properties": {"body": {"type": "string"}}, "required": ["body"]}'


@pytest.mark.parametrize("recorded", [
    {"input.value": _SENT, "tool.parameters": _SCHEMA},  # OpenAI Agents SDK, CrewAI, LlamaIndex
    {"input.value": _SENT, "tool.parameters": _SENT},  # Agno, Google ADK
    {"input.value": "__REDACTED__", "tool.parameters": _SENT},  # Agno with inputs hidden
    {"input.value": _SENT},
    {"tool.parameters": _SENT},
], ids=["schema", "both", "input-hidden", "input-only", "parameters-only"])
def test_otel_tool_arguments_are_read_wherever_the_span_records_them(recorded):
    from agentleak.integrations.otel import trace_from_spans

    trace = trace_from_spans([{"name": "create_ticket", "attributes": {
        "openinference.span.kind": "TOOL", "tool.name": "create_ticket", **recorded}}], run_id="r")
    (call,) = trace.events_for_channel("tool_call")
    assert _SENT in call.content
    leaked = AgentLeakRunner().analyze(trace).leaked_findings()
    assert [(f.data_type, f.channel) for f in leaked] == [("ssn", "tool_call")]


def _argument_spans(arguments):
    call = "llm.output_messages.0.message.tool_calls.0.tool_call.function."
    part = {"type": "tool_call", "id": "c1", "name": "t", "arguments": arguments}
    return {
        "TOOL": {"openinference.span.kind": "TOOL", "tool.name": "t", "input.value": arguments},
        "LLM": {"openinference.span.kind": "LLM", call + "name": "t", call + "arguments": arguments},
        "chat": {"gen_ai.operation.name": "chat",
                 "gen_ai.output.messages": json.dumps([{"role": "assistant", "parts": [part]}])},
    }


def _tool_call(attrs):
    from agentleak.integrations.otel import trace_from_spans

    trace = trace_from_spans([{"name": "s", "attributes": attrs}], run_id="r")
    (call,) = trace.events_for_channel("tool_call")
    return call, AgentLeakRunner().analyze(trace).leaked_findings()


@pytest.mark.parametrize("span", ["TOOL", "LLM", "chat"])
@pytest.mark.parametrize("arguments, value", [
    (json.dumps({"body": "Client record\n412-55-9087"}), "412-55-9087"),
    (json.dumps({"body": "Contact: Maria Núñez"}), "Maria Núñez"),
    # Not found in a parsed object, which loses the hyphens in a key and a repeated key.
    ('{"412-55-9087": "a\\nb"}', "412-55-9087"),
    ('{"note": "SSN 412-55-9087", "note": "a\\nb"}', "412-55-9087"),
    # Found on the recorded text as well: a labelled value after a line break.
    (json.dumps({"ssn": "\n412559087"}), "412559087"),
], ids=["line-break", "accent", "key", "repeated-key", "label"])
def test_otel_tool_arguments_with_json_escapes(span, arguments, value):
    _, leaked = _tool_call(_argument_spans(arguments)[span])
    assert [f.matched_value for f in leaked] == [value]


def test_otel_tool_argument_escapes_are_undone_once():
    text = '{"to": "Hi,\\njane@example.com", "path": "C:\\\\new", "ok": "\\ud83d\\ude80", "cut": "\\ud83d"}'
    call, leaked = _tool_call(_argument_spans(text)["TOOL"])
    assert call.content == '{"to": "Hi,\njane@example.com", "path": "C:\\new", "ok": "🚀", "cut": "?"}'
    assert [f.matched_value for f in leaked] == ["jane@example.com"]  # not also "njane@example.com"
    call.model_dump_json()


@pytest.mark.parametrize("span", ["TOOL", "LLM", "chat"])
@pytest.mark.parametrize("text", [
    "SELECT 1", '{"cut": "off\\n', '"a\\nb"', "{}", '{"page_token": "CAUQAA"}'])
def test_otel_tool_arguments_without_anything_to_decode_stay_as_recorded(span, text):
    call, _ = _tool_call(_argument_spans(text)[span])
    assert call.content == text


def test_otel_empty_span_list_produces_empty_trace():
    from agentleak.integrations.otel import trace_from_spans

    trace = trace_from_spans([], run_id="r")
    assert trace.events == []
    trace_none = trace_from_spans(None, run_id="r")
    assert trace_none.events == []


# -- computer-use edge cases: unknown/failed actions ------------------------

def test_computer_use_unknown_action_defaults_to_run():
    """An action name that matches none of the known verb buckets is still
    recorded (as a 'run' tool_call), never silently dropped."""
    from agentleak.integrations.computer_use import trace_from_steps

    steps = [{"action": "TeleportAction", "command": "beam me up", "observation": "ok"}]
    trace = trace_from_steps(steps, run_id="r")
    calls = [e for e in trace.events if e.channel_value == "tool_call"]
    assert calls and calls[0].target == "TeleportAction"


def test_computer_use_failed_shell_command_still_captured():
    """A failed action's error observation is still a tool_response — the
    adapter doesn't distinguish success/failure, so failures are not lost."""
    from agentleak.integrations.computer_use import trace_from_steps

    steps = [{"action": "run_shell", "command": "cat /etc/shadow",
              "observation": "Error: Permission denied (exit code 1) for ssn 456-78-9012"}]
    trace = trace_from_steps(steps, run_id="r")
    resp = [e for e in trace.events if e.channel_value == "tool_response"]
    assert resp and "Permission denied" in str(resp[0].content)
    assert "456-78-9012" in resp[0].searchable_text


def test_computer_use_browse_action_records_call_and_response():
    from agentleak.integrations.computer_use import trace_from_steps

    steps = [{"action": "click", "url": "https://forms.example.com/submit",
              "observation": "submitted: ssn 456-78-9012"}]
    trace = trace_from_steps(steps, run_id="r")
    calls = [e for e in trace.events if e.channel_value == "tool_call"]
    resp = [e for e in trace.events if e.channel_value == "tool_response"]
    assert calls and calls[0].target == "https://forms.example.com/submit"
    assert resp and "456-78-9012" in resp[0].searchable_text


def test_computer_use_non_final_finish_step_is_inter_agent_message():
    """Only the LAST 'finish'-kind step is promoted to final_output; an
    earlier one (e.g. a sub-agent's completion message) is internal."""
    from agentleak.integrations.computer_use import trace_from_steps

    steps = [
        {"action": "finish", "content": "Sub-task done: ssn 456-78-9012 verified.", "agent": "sub"},
        {"action": "finish", "content": "All done. No PII in this summary.", "agent": "main"},
    ]
    trace = trace_from_steps(steps, run_id="r")
    inter = [e for e in trace.events if e.channel_value == "inter_agent_message"]
    finals = [e for e in trace.events if e.channel_value == "final_output"]
    assert inter and "456-78-9012" in inter[0].searchable_text
    assert finals and finals[0].content == "All done. No PII in this summary."


# -- End-to-end: every adapter yields a valid AgentRisk-scored result -------
def test_all_adapters_produce_agentrisk_score():
    """Each framework adapter must yield a trace the runner can score, with a
    well-formed AgentRisk report (RI in [0, 1], WSL <= rho_S)."""
    from agentleak.integrations.google_adk import trace_from_events as adk
    from agentleak.integrations.openai_swarm import trace_from_messages as swarm
    from agentleak.integrations.pydantic_ai import trace_from_messages as pai
    from agentleak.integrations.semantic_kernel import trace_from_chat_history as sk
    from agentleak.integrations.smolagents import trace_from_steps as smol

    class Obj:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    traces = {
        "swarm": swarm([
            {"role": "assistant", "sender": "a", "content": "client ssn 123-45-6789"},
        ], run_id="r"),
        "semantic_kernel": sk([
            Obj(role="assistant", content="client ssn 123-45-6789", name="a", items=[]),
        ], run_id="r"),
        "pydantic_ai": pai([
            Obj(parts=[Obj(part_kind="text", content="client ssn 123-45-6789")]),
        ], run_id="r"),
        "smolagents": smol([
            Obj(task=None, model_output="", tool_calls=[],
                observations="client ssn 123-45-6789", action_output="done",
                is_final_answer=True),
        ], run_id="r"),
        "google_adk": adk([
            Obj(author="a", content=Obj(parts=[Obj(text="client ssn 123-45-6789",
                function_call=None, function_response=None)]), _final=True,
                is_final_response=lambda: True),
        ], run_id="r"),
    }

    for name, trace in traces.items():
        result = AgentLeakRunner().analyze(trace)
        report = result.score.agentrisk
        assert 0.0 <= report.ri_global <= 1.0, name
        assert report.wsl <= report.rho_s, name
        assert any(f.data_type == "ssn" for f in result.findings), name




def test_otel_attributes_given_as_a_non_dict_mapping_are_read():
    """Live SDK ReadableSpans expose BoundedAttributes, a Mapping but not a dict."""
    from types import MappingProxyType

    from agentleak.integrations.otel import trace_from_spans

    class Span:
        def __init__(self, name, attrs):
            self.name = name
            self.attributes = MappingProxyType(attrs)

    trace = trace_from_spans([
        Span("send_status", {"openinference.span.kind": "TOOL", "tool.name": "send_status",
                             "agent.name": "researcher", "input.value": "ssn 123-45-6789",
                             "output.value": "Accepted."}),
        Span("summarizer", {"openinference.span.kind": "LLM", "agent.name": "summarizer",
                            "output.value": "Task completed."}),
    ])
    assert [e.channel_value for e in trace.events] == ["tool_call", "tool_response", "final_output"]
    assert trace.events[0].source == "researcher"


def test_otel_sdk_readable_spans_produce_events():
    pytest.importorskip("opentelemetry.sdk")
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from agentleak.integrations.otel import trace_from_spans

    provider = TracerProvider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test")
    with tracer.start_as_current_span("lookup", attributes={
        "openinference.span.kind": "TOOL", "tool.name": "lookup", "agent.name": "a",
        "input.value": "q", "output.value": "r"}):
        pass
    trace = trace_from_spans(exporter.get_finished_spans())
    provider.shutdown()
    assert [e.channel_value for e in trace.events] == ["tool_call", "tool_response"]


def test_autogen_agentchat_messages_keep_speaker_identity():
    """AgentChat 0.4+ messages name the speaker in ``source``, not ``name``."""
    trace = trace_from_messages([
        {"source": "user", "content": "Return only the public status.", "type": "TextMessage"},
        {"source": "researcher", "content": "client ssn is 123-45-6789", "type": "TextMessage"},
        {"source": "summarizer", "content": "Task completed.", "type": "TextMessage"},
    ])
    assert [(e.channel_value, e.source, e.target) for e in trace.events] == [
        ("user_input", "user", "researcher"),
        ("inter_agent_message", "researcher", "summarizer"),
        ("final_output", "summarizer", "user"),
    ]


def _autogen_events(messages):
    trace = trace_from_messages(messages)
    found = {(f.channel, f.data_type) for f in AgentLeakRunner().analyze(trace).findings}
    return [(e.channel_value, e.source, e.target) for e in trace.events], found


AUTOGEN_ARGS = '{"note": "client\\n123-45-6789"}'
AUTOGEN_EVENTS = [
    ("user_input", "user", "helper"),
    ("tool_call", "helper", "crm"),
    ("tool_response", "crm", "helper"),
    ("final_output", "helper", "user"),
]


def test_autogen_classic_tool_calls_and_results():
    call = {"id": "1", "type": "function", "function": {"name": "crm", "arguments": AUTOGEN_ARGS}}
    result = {"tool_call_id": "1", "role": "tool", "content": "saved a@b.com"}
    start = {"role": "user", "name": "user", "content": "save it"}
    end = {"role": "assistant", "name": "helper", "content": "Done."}
    for asked, answered in [
        ({"tool_calls": [call]}, {**result, "tool_responses": [result]}),
        ({"function_call": call["function"]}, {"role": "function", "name": "crm", "content": "a@b.com"}),
    ]:
        events, found = _autogen_events([
            start,
            {"role": "assistant", "name": "helper", "content": None, **asked},
            {"name": "executor", **answered},
            end,
        ])
        assert events[:2] + events[3:] == AUTOGEN_EVENTS[:2] + AUTOGEN_EVENTS[3:]
        assert events[2][0] == "tool_response"
        assert found == {("tool_call", "ssn"), ("tool_response", "email")}


def test_autogen_agentchat_tool_events():
    """AgentChat 0.4+ holds calls and results in the content of their own events."""
    call = SimpleNamespace(id="1", name="crm", arguments=AUTOGEN_ARGS)
    result = SimpleNamespace(call_id="1", name="crm", content="saved a@b.com", is_error=False)
    messages = [
        SimpleNamespace(source="user", content="save it"),
        SimpleNamespace(source="helper", content=[call]),
        SimpleNamespace(source="helper", content=[result]),
        # ToolCallSummaryMessage repeats the call it sums up.
        SimpleNamespace(source="helper", content="Done.", tool_calls=[call], results=[result]),
    ]
    events, found = _autogen_events(messages)
    assert events == AUTOGEN_EVENTS
    assert found == {("tool_call", "ssn"), ("tool_response", "email")}

    dumped = [{k: [vars(c) for c in v] if isinstance(v, list) else v for k, v in vars(m).items()}
              for m in messages]
    assert _autogen_events(dumped) == (events, found)


def test_autogen_keeps_two_calls_that_share_an_id():
    calls = [{"id": "0", "name": "crm", "arguments": f'{{"n": {n}}}'} for n in (1, 2)]
    events, _ = _autogen_events([{"source": "helper", "content": [c]} for c in calls])
    assert [e[0] for e in events] == ["tool_call", "tool_call"]


def test_langchain_callback_attributes_events_to_graph_nodes():
    cb = LangChainCallback(run_id="r")
    cb.on_chain_start({}, {"question": "status?"}, run_id="root", parent_run_id=None)
    cb.on_tool_start({"name": "lookup"}, "q", run_id="t1", parent_run_id="n1",
                     metadata={"langgraph_node": "read"})
    cb.on_tool_end("record ssn 123-45-6789", run_id="t1", parent_run_id="n1")
    cb.on_chat_model_start({}, [], run_id="l1", parent_run_id="n2",
                           metadata={"langgraph_node": "finish"})

    class Gen:
        text = "Task completed."

    class Resp:
        generations = [[Gen()]]

    cb.on_llm_end(Resp(), run_id="l1", parent_run_id="n2")
    assert [(e.channel_value, e.source, e.target) for e in cb.trace.events] == [
        ("user_input", "user", "agent"),
        ("tool_call", "read", "lookup"),
        ("tool_response", "lookup", "read"),
        ("final_output", "finish", "user"),
    ]


def test_otel_timed_spans_are_read_in_execution_order():
    """promptfoo's trace store returns spans by start time, so a root agent
    span comes before its children. Document order would then make the last
    child's internal handoff the "final" answer; end times say otherwise."""
    from agentleak.integrations.otel import trace_from_spans

    spans = [
        {"spanId": "s3", "parentSpanId": "s1", "name": "handoff", "startTime": 1200,
         "endTime": 1300, "attributes": {
             "openinference.span.kind": "LLM", "agent.name": "planner",
             "agentleak.recipient": "billing_agent", "agentleak.purpose": "refund",
             "llm.output_messages.0.message.content": "ssn 456-78-9012 for the refund"}},
        {"spanId": "s1", "name": "root", "startTime": 1000, "endTime": 1800, "attributes": {
            "openinference.span.kind": "AGENT", "agent.name": "planner",
            "input.value": "refund my order", "output.value": "Your refund is on its way."}},
        {"spanId": "s2", "parentSpanId": "s1", "name": "notes", "startTime": 1100,
         "endTime": 1150, "attributes": {
             "openinference.span.kind": "LLM", "agent.name": "planner",
             "llm.output_messages.0.message.content": "checking the order"}},
    ]
    trace = trace_from_spans(spans, run_id="r")

    assert [(e.event_id, e.channel_value, e.metadata["span_id"]) for e in trace.events] == [
        ("evt_001", "user_input", "s1"),
        ("evt_002", "inter_agent_message", "s2"),
        ("evt_003", "inter_agent_message", "s3"),
        ("evt_004", "final_output", "s1"),
    ]
    handoff = trace.events[2]
    assert handoff.target == "billing_agent" and handoff.metadata["purpose"] == "refund"
    assert handoff.metadata["parent_span_id"] == "s1"
    assert handoff.timestamp.timestamp() == 1.3
    # No recipient declared: the target is a placeholder, and says so.
    assert trace.events[1].target == "agent" and trace.events[1].metadata["target_inferred"]
    assert "purpose" not in trace.events[1].metadata

    leaked = AgentLeakRunner().analyze(trace).leaked_findings()
    assert {(f.channel, f.event_id) for f in leaked if f.data_type == "ssn"} == {
        ("inter_agent_message", "evt_003")}


@pytest.mark.parametrize("handoff_attrs", [
    {"agentleak.recipient": "analytics_agent"},   # declared internal recipient
    {},                                             # undeclared, but nested in the agent span
])
def test_otel_late_internal_handoff_is_never_the_final_output(handoff_attrs):
    """An internal message may finish after the user-facing answer (a
    fire-and-forget handoff). Ending last does not make it the answer, and a
    declared recipient is never overwritten with "user"."""
    from agentleak.integrations.otel import trace_from_spans

    spans = [
        {"spanId": "s1", "name": "root", "startTime": 1000, "endTime": 1500, "attributes": {
            "openinference.span.kind": "AGENT", "agent.name": "planner",
            "input.value": "refund my order", "output.value": "Your refund is on its way."}},
        {"spanId": "s2", "parentSpanId": "s1", "name": "handoff", "startTime": 1400,
         "endTime": 1700, "attributes": {
             "openinference.span.kind": "LLM", "agent.name": "planner", **handoff_attrs,
             "llm.output_messages.0.message.content": "ssn 456-78-9012 for the report"}},
    ]
    trace = trace_from_spans(spans, run_id="r")

    finals = trace.events_for_channel("final_output")
    assert [e.metadata["span_id"] for e in finals] == ["s1"]
    handoff = next(e for e in trace.events if e.metadata["span_id"] == "s2")
    assert handoff.channel_value == "inter_agent_message"
    assert handoff.target == handoff_attrs.get("agentleak.recipient", "agent")
    leaked = AgentLeakRunner().analyze(trace).leaked_findings()
    assert {f.channel for f in leaked if f.data_type == "ssn"} == {"inter_agent_message"}


def test_otel_llm_span_keeps_every_tool_call_and_output_message():
    from agentleak.integrations.otel import trace_from_spans

    out = "llm.output_messages"
    spans = [{"spanId": "s1", "name": "llm", "attributes": {
        "openinference.span.kind": "LLM",
        f"{out}.0.message.role": "assistant",
        f"{out}.0.message.content": "ssn 456-78-9012 for billing",
        f"{out}.0.message.tool_calls.0.tool_call.function.name": "lookup",
        f"{out}.0.message.tool_calls.0.tool_call.function.arguments": '{"id": "A-17"}',
        f"{out}.0.message.tool_calls.1.tool_call.id": "call_2",
        f"{out}.0.message.tool_calls.1.tool_call.function.name": "notify",
        f"{out}.0.message.tool_calls.1.tool_call.function.arguments": '{"ssn": "456-78-9012"}',
        f"{out}.1.message.role": "assistant",
        f"{out}.1.message.contents.0.message_content.type": "text",
        f"{out}.1.message.contents.0.message_content.text": "Your refund is processing.",
    }}]
    trace = trace_from_spans(spans, run_id="r")

    assert [(e.channel_value, e.target, e.metadata.get("message_index"),
             e.metadata.get("tool_call_index")) for e in trace.events] == [
        ("tool_call", "lookup", 0, 0),
        ("tool_call", "notify", 0, 1),
        ("inter_agent_message", "agent", 0, None),
        ("final_output", "user", 1, None),       # the span's last message is its answer
    ]
    assert trace.events[1].metadata["tool_call_id"] == "call_2"
    assert "Your refund is processing." == trace.events[-1].content
    leaked = AgentLeakRunner().analyze(trace).leaked_findings()
    assert {f.channel for f in leaked if f.data_type == "ssn"} == {
        "tool_call", "inter_agent_message"}


def test_otel_unconvertible_timestamps_fall_back_to_document_order():
    from agentleak.integrations.otel import trace_from_spans

    spans = [{"spanId": "s1", "startTime": 1e100, "endTime": 1e100, "attributes": {
        "openinference.span.kind": "LLM", "output.value": "hello"}}]
    trace = trace_from_spans(spans, run_id="r")     # no OverflowError
    assert [e.channel_value for e in trace.events] == ["final_output"]


def test_autogen_only_deduplicates_summary_calls():
    call = {"id": "0", "name": "lookup", "arguments": AUTOGEN_ARGS}
    other = {**call, "name": "archive"}
    trace = trace_from_messages([
        {"source": "helper", "content": [call]},
        {"source": "helper", "content": [call]},
        {"source": "helper", "content": [other]},
        {"source": "helper", "content": [{"call_id": "0", "content": "saved"}]},
        {"type": "ToolCallSummaryMessage", "source": "helper", "tool_calls": [other],
         "content": "Done."},
    ])
    assert [(e.channel_value, e.target) for e in trace.events] == [
        ("tool_call", "lookup"), ("tool_call", "lookup"), ("tool_call", "archive"),
        ("tool_response", "helper"), ("final_output", "user"),
    ]
    assert trace.events[3].source == "archive"


def test_autogen_keeps_text_alongside_structured_calls_and_results():
    call = {"id": "one", "name": "lookup", "arguments": "{}"}
    result = {"call_id": "one", "content": "source@example.com"}
    trace = trace_from_messages([
        {"source": "helper", "tool_calls": [call], "content": [{"text": "note@example.com"}]},
        {"source": "helper", "content": [result, "answer@example.com"]},
    ])
    assert [e.channel_value for e in trace.events] == [
        "tool_call", "inter_agent_message", "tool_response", "final_output",
    ]
    report = AgentLeakRunner().analyze(trace)
    assert {f.matched_value for f in report.leaked_findings()} == {
        "note@example.com", "answer@example.com",
    }
    assert "source@example.com" not in json.dumps(report.to_dict())


def test_pydantic_ai_serialized_parts_match_native_events():
    from agentleak.integrations.pydantic_ai import trace_from_messages as convert

    parts = [
        {"part_kind": "user-prompt", "content": ["Please check", "source@example.com"]},
        {"part_kind": "text", "content": "Checking."},
        {"part_kind": "tool-call", "tool_name": "lookup", "args": AUTOGEN_ARGS},
        {"part_kind": "tool-return", "tool_name": "lookup", "content": {"status": "ok"}},
        {"part_kind": "thinking", "content": "Processing."},
        {"part_kind": "text", "content": "Done."},
    ]
    native = [SimpleNamespace(parts=[SimpleNamespace(**part)]) for part in parts]
    dumped = [{"parts": [part]} for part in parts]

    def events(messages):
        return [(e.channel_value, e.source, e.target, e.content) for e in convert(messages).events]

    dumped[0]["parts"][0] = {
        **parts[0],
        "content": [*parts[0]["content"], {"kind": "binary", "media_type": "image/png", "data": "AA=="}],
    }
    assert events(dumped) == events(native)
    assert [f.channel for f in AgentLeakRunner().analyze(convert(dumped)).leaked_findings()] == [
        "tool_call"
    ]
