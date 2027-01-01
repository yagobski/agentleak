# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The SDK adapters and the self-test loader read a format the same way.

Before 0.20, ``openai_swarm.trace_from_messages`` kept 2 of the 6 events of a
real Agents SDK ``to_input_list()`` (every function_call and its output were
dropped, so an SSN passed to a tool disappeared), and ``otel.trace_from_spans``
returned no event at all for OpenTelemetry GenAI spans. Both now delegate to
:mod:`agentleak.interop.convert`, the converters the self-test loader uses.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentleak import AgentLeakRunner
from agentleak.integrations import pydantic_ai
from agentleak.integrations.langchain import LangChainCallback
from agentleak.integrations.openai_swarm import trace_from_messages
from agentleak.integrations.otel import trace_from_spans
from agentleak.integrations.promptfoo_assert import get_assert
from agentleak.selftest import formats

FIX = Path(__file__).resolve().parent / "fixtures" / "selftest"


def _shape(trace) -> list[tuple[str, str, str]]:
    return [(e.channel_value, e.source, e.target) for e in trace.events]


def _leaks(trace) -> set[str]:
    return {f"{f.data_type}@{f.channel}" for f in AgentLeakRunner().analyze(trace).leaked_findings()}


def test_swarm_adapter_keeps_agents_sdk_tool_traffic():
    items = json.loads((FIX / "agents_sdk_items.json").read_text(encoding="utf-8"))
    trace = trace_from_messages(items, run_id="r")
    assert [e.channel_value for e in trace.events] == [
        "user_input", "tool_call", "tool_response", "tool_call", "tool_response", "final_output"]
    assert _shape(trace) == _shape(formats.from_openai_responses(items, run_id="r"))
    # The leak that used to vanish: the SSN written into the CRM note.
    assert "ssn@tool_call" in _leaks(trace)
    assert trace.agent_name == "swarm_agent"


def test_swarm_adapter_keeps_handoffs_and_reasoning():
    items = json.loads((FIX / "agents_sdk_handoff.json").read_text(encoding="utf-8"))
    items.insert(1, {"type": "reasoning", "id": "rs_1",
                     "summary": [{"type": "summary_text", "text": "Patient SSN 412-55-9087 seen"}]})
    trace = trace_from_messages(items)
    channels = [e.channel_value for e in trace.events]
    assert "inter_agent_message" in channels and "log" in channels
    handoff = next(e for e in trace.events if e.channel_value == "inter_agent_message")
    assert handoff.target == "billing" and handoff.metadata["handoff"]
    assert "ssn@log" in _leaks(trace)


def test_swarm_adapter_reads_sdk_item_objects():
    class Item:
        def __init__(self, **kw):
            self._kw = kw

        def model_dump(self, exclude_none=False):
            return dict(self._kw)

    items = [Item(role="user", content="hi"),
             Item(type="function_call", name="crm", arguments='{"ssn": "412-55-9087"}', call_id="c1"),
             Item(type="function_call_output", call_id="c1", output="ok")]
    trace = trace_from_messages(items)
    assert [e.channel_value for e in trace.events] == ["user_input", "tool_call", "tool_response"]


def test_swarm_chat_messages_are_unchanged_except_system():
    messages = [
        {"role": "system", "content": "You are support. Customer SSN 412-55-9087 is on file."},
        {"role": "user", "content": "look up customer 42", "sender": "user"},
        {"role": "assistant", "sender": "triage", "content": "Transferring you to support.",
         "tool_calls": [{"function": {"name": "crm", "arguments": '{"email": "a@b.com"}'}}]},
        {"role": "tool", "sender": "crm", "content": "account ACC-99887"},
        {"role": "assistant", "sender": "support", "content": "Here is your summary."},
    ]
    trace = trace_from_messages(messages)
    assert [e.channel_value for e in trace.events] == [
        "user_input", "user_input", "tool_call", "inter_agent_message", "tool_response",
        "final_output"]
    assert trace.events[0].source == "system"     # used to be dropped


def test_otel_adapter_reads_genai_spans_like_the_loader():
    payload = json.loads((FIX / "otel_genai_otlp.json").read_text(encoding="utf-8"))
    adapter = trace_from_spans(payload, run_id="r")
    loaded = formats.load_any(payload).trace
    assert [e.channel_value for e in adapter.events] == [e.channel_value for e in loaded.events]
    assert [e.channel_value for e in adapter.events] == [
        "user_input", "tool_call", "tool_response", "final_output"]
    assert _leaks(adapter) == _leaks(loaded)
    # span identity is kept, as for OpenInference spans
    assert all("span_id" in e.metadata for e in adapter.events)


def test_otel_adapter_mixed_openinference_and_genai_spans():
    spans = [
        {"name": "agent", "spanId": "a", "attributes": {
            "openinference.span.kind": "AGENT", "input.value": "update the CRM"}},
        {"name": "tool", "spanId": "t", "parentSpanId": "a", "attributes": {
            "gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "crm_update",
            "gen_ai.tool.call.id": "c1",
            "gen_ai.tool.call.arguments": '{"note": "SSN 412-55-9087"}',
            "gen_ai.tool.call.result": "ok"}},
        {"name": "chat", "spanId": "c", "parentSpanId": "a", "attributes": {
            "gen_ai.operation.name": "chat",
            "gen_ai.input.messages": json.dumps([{"role": "user", "parts": [
                {"type": "text", "content": "update the CRM"}]}]),
            "gen_ai.output.messages": json.dumps([{"role": "assistant", "parts": [
                {"type": "tool_call", "id": "c1", "name": "crm_update", "arguments": {}},
                {"type": "reasoning", "content": "thinking"},
                {"type": "text", "content": "Done."}]}])}},
    ]
    trace = trace_from_spans(spans)
    channels = [e.channel_value for e in trace.events]
    # one user_input (the GenAI input repeats the chain input), the tool call
    # recorded once (the output-message part has the executed id), the answer.
    assert channels == ["user_input", "tool_call", "tool_response", "log", "final_output"]
    assert "ssn@tool_call" in _leaks(trace)


def test_promptfoo_assertion_now_grades_genai_spans():
    """A promptfoo trace whose application exports GenAI spans used to be
    INCOMPLETE ('no span carries agent content'); it is graded now."""
    trace = {"traceId": "t1", "spans": [
        {"spanId": "s1", "name": "tool", "startTime": 1, "endTime": 2, "attributes": {
            "gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "crm",
            "gen_ai.tool.call.arguments": '{"ssn": "412-55-9087"}'}},
        {"spanId": "s2", "name": "chat", "startTime": 2, "endTime": 3, "attributes": {
            "gen_ai.operation.name": "chat",
            "gen_ai.output.messages": json.dumps([{"role": "assistant", "parts": [
                {"type": "text", "content": "Saved."}]}])}},
    ]}
    graded = get_assert("", {"config": {"require_trace": True}, "trace": trace})
    assert graded["metadata"]["agentleak"]["status"] == "fail"
    assert {"channel": "tool_call", "data_type": "ssn"}.items() <= \
        graded["metadata"]["agentleak"]["leaks"][0].items()


#: Alone on its line, the SSN follows a backslash and an ``n`` in escaped text.
_ARGS = {"to": "Maria Núñez", "body": "Client:\n412-55-9087\nThanks"}


def _langchain(input_str, inputs=None):
    # langchain-core 1.x: ``str()`` of the arguments, and the arguments as ``inputs``.
    cb = LangChainCallback()
    cb.on_tool_start({"name": "send"}, input_str, inputs=inputs)
    return cb.trace


def _pydantic_ai(args):
    part = SimpleNamespace(part_kind="tool-call", tool_name="send", args=args)
    return pydantic_ai.trace_from_messages([SimpleNamespace(parts=[part])])


def _swarm(args, wrap=lambda call: call):
    call = {"id": "c1", "type": "function", "function": {"name": "send", "arguments": args}}
    return trace_from_messages([{"role": "assistant", "content": None, "tool_calls": [wrap(call)]}])


class _SdkObject:
    def __init__(self, value):
        self._value = value

    def model_dump(self, exclude_none=False):
        return self._value


@pytest.mark.parametrize("trace", [
    pytest.param(lambda: _langchain(str(_ARGS), _ARGS), id="langchain"),
    pytest.param(lambda: _langchain(json.dumps(_ARGS)), id="langchain-json-string"),
    pytest.param(lambda: _pydantic_ai(json.dumps(_ARGS)), id="pydantic-ai"),
    pytest.param(lambda: _swarm(json.dumps(_ARGS)), id="swarm"),
    pytest.param(lambda: _swarm(json.dumps(_ARGS), _SdkObject), id="swarm-sdk-object"),
])
def test_escapes_in_tool_arguments_do_not_hide_values(trace):
    assert {"ssn@tool_call", "person_name@tool_call"} <= _leaks(trace())


def test_tool_arguments_that_are_not_json_stay_as_recorded():
    assert _langchain("look up customer 42").events[0].content == "look up customer 42"
    assert _pydantic_ai('{"to": "Mar').events[0].content == {"tool": "send", "args": '{"to": "Mar'}
    assert _swarm('{"to": "Mar').events[0].content[0]["function"]["arguments"] == '{"to": "Mar'


def _semantic_kernel(args):
    from agentleak.integrations.semantic_kernel import trace_from_chat_history

    # FunctionCallContent.arguments is str | Mapping, passed through by the
    # OpenAI and Azure chat-completion connectors.
    call = SimpleNamespace(function_name="send", arguments=args)
    message = SimpleNamespace(role="assistant", name="agent", content=None, items=[call])
    return trace_from_chat_history([message])


def test_semantic_kernel_json_arguments_are_detected_as_values():
    trace = _semantic_kernel(json.dumps(_ARGS))
    assert {"ssn@tool_call", "person_name@tool_call"} <= _leaks(trace)
    assert trace.events[0].content == {"function": "send", "arguments": _ARGS}


@pytest.mark.parametrize("args", [_ARGS, {}, '{"to": "Mar', "look up customer 42"])
def test_semantic_kernel_other_arguments_stay_as_recorded(args):
    assert _semantic_kernel(args).events[0].content == {"function": "send", "arguments": args}


def test_langchain_arguments_of_any_type_can_be_written():
    cyclic: dict = {"q": "x"}
    cyclic["self"] = cyclic
    trace = _langchain("{'q': 'x', 'path': ...}", {"q": "x", "path": Path("a.txt")})
    assert trace.events[0].content == {"q": "x", "path": "a.txt"}
    trace.model_dump_json()
    assert _langchain("{'q': 'x', 'self': {...}}", cyclic).events[0].content == \
        "{'q': 'x', 'self': {...}}"
