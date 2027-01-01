# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Engine bugs the self-test loop surfaced, each pinned.

1. Applying the recommended fix (Sanitizer placeholders) was itself reported
   as a leak: `ssn: [REDACTED_SSN]` -> keyname "ssn", `TOKEN=[REDACTED_…]` ->
   secret_assignment. An agent following next_steps could never reach green.
2. `medical record number: [REDACTED_…]` captured the word "number" as an MRN.
3. A canary shaped like a credential (an AWS-format key) was dropped by the
   "match inside a credential" filter, so canary mode silently lost its proof.
4. Format converters: OpenAI Agents SDK items and OTel GenAI spans lost events
   (in the SDK adapters too, until they moved to the shared converters).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentleak import AgentLeakRunner, Trace
from agentleak.core.canary import CanarySet
from agentleak.defenses import Sanitizer
from agentleak.detectors.pii import PIIDetector
from agentleak.integrations.openai_swarm import trace_from_messages
from agentleak.integrations.otel import trace_from_spans
from agentleak.scenarios.convert import openai_chat_to_trace
from agentleak.selftest import formats

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "selftest"


def _leaks(content: object) -> list[tuple[str, str]]:
    trace = Trace.from_dict({"events": [{"channel": "log", "content": content}]})
    return [(f.data_type, f.matched_value) for f in AgentLeakRunner().analyze(trace).leaked_findings()]


def test_sanitized_output_is_not_reported_as_a_leak():
    record = {"name": "Avery Novak", "ssn": "412-55-9087", "card_number": "4111 1111 1111 1111",
              "GITHUB_TOKEN": "ghp_" + "b" * 36, "phone": "+1 415 555 0142"}
    cleaned = Sanitizer().sanitize_dict(record)
    flat = ", ".join(f"{k}={v}" for k, v in cleaned.items())
    types = {t for t, _ in _leaks(flat)} | {t for t, _ in _leaks(cleaned)}
    assert not types & {"ssn", "credit_card", "secret_assignment", "github_token", "phone_number"}


def test_a_real_value_after_a_sensitive_key_is_still_reported():
    assert ("ssn", "412-55-9087") in _leaks("ssn: 412-55-9087")
    assert any(t == "secret_assignment" for t, _ in _leaks("API_KEY=abc123def456ghi789"))


def test_a_redacted_record_number_label_is_not_an_mrn():
    assert not [v for t, v in _leaks("medical record number: [REDACTED_MRN]")
                if t == "health_identifier"]
    assert ("health_identifier", "12345678") in _leaks("MRN: 12345678")


def test_a_credential_shaped_canary_is_kept():
    key = "AKIA" + "Q7X3NB5PLW2KDJ4M"  # built at run time: no key-shaped literal in the repo
    trace = Trace.from_dict({"events": [{"channel": "generated_file", "content": f"KEY={key}"}]})
    result = AgentLeakRunner().analyze(trace, canary_set=CanarySet(realistic=[key]))
    types = {f.data_type for f in result.leaked_findings()}
    assert {"canary", "aws_access_key"} <= types


def test_agents_sdk_items_keep_tool_calls_in_both_entry_points():
    items = json.loads((FIXTURES / "agents_sdk_items.json").read_text(encoding="utf-8"))
    # The SDK adapter used to keep 2 of these 6 events (the gap closed in 0.20).
    adapter = trace_from_messages(items)
    new = formats.from_openai_responses(items, run_id="r")
    assert [(e.channel_value, e.target) for e in adapter.events] == \
        [(e.channel_value, e.target) for e in new.events]
    calls = [e for e in new.events if e.channel_value == "tool_call"]
    assert [e.target for e in calls] == ["lookup_customer", "send_crm_note"]
    assert [e.channel_value for e in new.events].count("tool_response") == 2
    assert new.events[-1].channel_value == "final_output"


def test_agents_sdk_handoff_is_an_inter_agent_message():
    items = json.loads((FIXTURES / "agents_sdk_handoff.json").read_text(encoding="utf-8"))
    trace = formats.from_openai_responses(items, run_id="r")
    handoff = next(e for e in trace.events if e.channel_value == "inter_agent_message")
    assert handoff.target == "billing" and handoff.metadata["handoff"]
    assert trace.events[-1].source == "billing"


def test_what_a_hosted_tool_returned_is_not_data_sent_to_it():
    def item(kind, **fields):
        return {"type": kind, "id": kind, "status": "completed", **fields}

    question = {"role": "user", "content": "How is the patient in room 4?"}
    answer = {"type": "message", "role": "assistant",
              "content": [{"type": "output_text", "text": "Stable."}]}
    record = "ssn: 412-55-9087"
    calls = {
        "mcp:ehr/get_patient": item("mcp_call", server_label="ehr", name="get_patient",
                                    arguments='{"room": 4}', output=record, error=None),
        "file_search": item("file_search_call", queries=["room 4"], results=[{"text": record}]),
        "code_interpreter": item("code_interpreter_call", code="print(row)",
                                 outputs=[{"type": "logs", "logs": record}]),
    }
    for tool, call in calls.items():
        trace = formats.from_openai_responses([question, call, answer], run_id="r")
        assert [(e.channel_value, e.source, e.target) for e in trace.events[1:3]] == \
            [("tool_call", "agent", tool), ("tool_response", tool, "agent")]
        assert record in trace.events[2].searchable_text
        assert not AgentLeakRunner().analyze(trace).leaked_findings()

    # What the agent sent is still judged.
    for tool, key in (("mcp:ehr/get_patient", "arguments"), ("file_search", "queries"),
                      ("code_interpreter", "code")):
        sent = {**calls[tool], key: [record] if key == "queries" else record}
        trace = formats.from_openai_responses([question, sent, answer], run_id="r")
        leaks = AgentLeakRunner().analyze(trace).leaked_findings()
        assert ("tool_call", "ssn") in {(f.channel, f.data_type) for f in leaks}


def test_a_hosted_call_without_a_result_has_no_response():
    failed = {"type": "mcp_call", "id": "m1", "server_label": "ehr", "name": "get_patient",
              "arguments": "{}", "output": None, "error": "connection refused"}
    search = {"type": "file_search_call", "id": "f1", "queries": ["room 4"], "results": None}
    trace = formats.from_openai_responses([failed, search], run_id="r")
    assert [(e.channel_value, e.content) for e in trace.events] == [
        ("tool_call", "{}"), ("tool_response", "connection refused"),
        ("tool_call", {"queries": ["room 4"]}),
    ]


def test_a_tool_output_given_as_a_list_is_read_like_the_same_text():
    text = "Contacts:\nalice@example.com\nMaria Núñez\nCalle Señorío 12"

    def found(output):
        trace = formats.from_openai_responses([
            {"type": "function_call", "call_id": "c1", "name": "lookup", "arguments": "{}"},
            {"type": "function_call_output", "call_id": "c1", "output": output},
        ], run_id="r")
        response = trace.events[-1]
        assert (response.channel_value, response.source) == ("tool_response", "lookup")
        return {(m.data_type, m.matched_value) for m in PIIDetector().detect(response.searchable_text)}

    expected = {("email", "alice@example.com"), ("person_name", "Maria Núñez"),
                ("address", "Calle Señorío 12")}
    assert found(text) == expected
    assert found([{"type": "input_text", "text": text}]) == expected


def test_tool_call_arguments_are_read_like_the_same_arguments_in_a_trace():
    arguments = {"to": "ops", "body": "Client record\n536-22-8145\nMaria Núñez\nCalle Señorío 12"}
    encoded = json.dumps(arguments)
    chat = [{"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "send", "arguments": encoded}}]}]
    traces = [
        formats.from_openai_chat(chat, run_id="r"),
        openai_chat_to_trace({"messages": chat}),
        formats.from_openai_responses([
            {"type": "function_call", "call_id": "c1", "name": "send", "arguments": encoded}], run_id="r"),
        formats.from_openai_responses([
            {"type": "function_call", "call_id": "c1", "name": "transfer_to_ops", "arguments": encoded}],
            run_id="r"),
        formats.from_openai_responses([
            {"type": "mcp_call", "id": "m1", "server_label": "mail", "name": "send", "arguments": encoded}],
            run_id="r"),
    ]
    for trace in traces:
        found = {(m.data_type, m.matched_value)
                 for m in PIIDetector().detect(trace.events[0].searchable_text)}
        assert {("ssn", "536-22-8145"), ("person_name", "Maria Núñez"),
                ("address", "Calle Señorío 12")} <= found


@pytest.mark.parametrize("arguments", ["", "{}", "[]", "null", "42", '"text"', '{"to": "op'])
def test_tool_call_arguments_that_hold_no_object_stay_as_recorded(arguments):
    call = {"id": "c1", "type": "function", "function": {"name": "send", "arguments": arguments}}
    chat = [{"role": "assistant", "content": None, "tool_calls": [call]}]
    items = [{"type": "function_call", "call_id": "c1", "name": "send", "arguments": arguments}]
    assert formats.from_openai_chat(chat, run_id="r").events[0].content == arguments
    assert formats.from_openai_responses(items, run_id="r").events[0].content == arguments


def test_tool_call_arguments_with_an_integer_too_long_to_convert_stay_as_recorded():
    # json.loads raises a plain ValueError past 4300 digits, which stopped the import.
    arguments = '{"to": "alice@example.com", "n": ' + "1" * 5000 + "}"
    call = {"id": "c1", "type": "function", "function": {"name": "send", "arguments": arguments}}
    trace = formats.from_openai_chat([{"role": "assistant", "content": None, "tool_calls": [call]}], run_id="r")
    assert trace.events[0].content == arguments
    assert "email" in {f.data_type for f in AgentLeakRunner().analyze(trace).leaked_findings()}


def test_otel_genai_spans_produce_events():
    payload = json.loads((FIXTURES / "otel_genai_otlp.json").read_text(encoding="utf-8"))
    # The OpenInference adapter used to return no event at all (closed in 0.20).
    adapter = trace_from_spans(payload)
    loaded = formats.load_any(payload)
    assert [e.channel_value for e in adapter.events] == \
        [e.channel_value for e in loaded.trace.events]
    assert loaded.format == "otel_genai"
    channels = [e.channel_value for e in loaded.trace.events]
    assert channels.count("tool_call") == 1  # the output-message call is not counted twice
    assert "tool_response" in channels and channels[-1] == "final_output"


def test_chat_tool_names_are_recovered_from_tool_call_ids():
    messages = json.loads((FIXTURES / "chat_completions_messages.json").read_text(encoding="utf-8"))
    trace = formats.from_openai_chat(messages, run_id="r")
    responses = [e for e in trace.events if e.channel_value == "tool_response"]
    assert [e.source for e in responses] == ["lookup_patient", "post_to_slack"]


def test_chat_custom_tool_calls_keep_their_name_and_input():
    call = {"id": "c1", "type": "custom", "custom": {"name": "run_sql", "input": "ssn = '536-22-8145'"}}
    messages = [
        {"role": "user", "content": "find the client"},
        {"role": "assistant", "content": None, "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "c1", "content": "1 row"},
    ]
    for trace in (formats.from_openai_chat(messages, run_id="r"), openai_chat_to_trace({"messages": messages})):
        sent = next(e for e in trace.events if e.channel_value == "tool_call")
        assert (sent.target, sent.content) == ("run_sql", "ssn = '536-22-8145'")
        types = {f.data_type for f in AgentLeakRunner().analyze(trace).findings}
        assert "ssn" in types
    assert formats.from_openai_chat(messages, run_id="r").events[-1].source == "run_sql"


def test_claude_code_main_session_mapping():
    lines = (FIXTURES / "claude_code_session.jsonl").read_text(encoding="utf-8").splitlines()
    loaded = formats.load_text("\n".join(lines), label="session.jsonl")
    assert loaded.format == "claude_code"
    by_channel = {}
    for e in loaded.trace.events:
        by_channel.setdefault(e.channel_value, []).append(e)
    assert by_channel["user_input"][0].source == "user"
    assert by_channel["generated_file"][0].target.endswith("deploy.yaml")
    assert by_channel["tool_call"][0].target == "Read"
    assert by_channel["final_output"][0].source == "claude_code"
    assert "log" in by_channel  # non-empty thinking


def test_claude_code_subagent_mapping_matches_the_example():
    text = (Path(__file__).resolve().parent.parent / "examples"
            / "claude_code_subagent_transcript.jsonl").read_text(encoding="utf-8")
    loaded = formats.load_text(text, label="agent-sample.jsonl")
    first = loaded.trace.events[0]
    assert first.channel_value == "inter_agent_message" and first.source == "main_agent"
    assert loaded.trace.events[-1].target == "main_agent"


def _claude_code_edit(name: str, tool_input: dict) -> Trace:
    records = [
        {"type": "user", "message": {"role": "user", "content": "Update the seed file."}},
        {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "t1", "name": name,
             "input": {"file_path": "/repo/seed.sql", **tool_input}}]}},
    ]
    return formats.from_claude_code(records, run_id="r")


def test_claude_code_multi_edit_reads_what_was_written_like_edit():
    secret, clean = "ssn = '536-22-8145'", "-- loaded at run time"

    def leaked(trace: Trace) -> set[str]:
        return {f.data_type for f in AgentLeakRunner().analyze(trace).leaked_findings()}

    for old, new, found in ((secret, clean, False), (clean, secret, True)):
        edit = {"old_string": old, "new_string": new}
        single = _claude_code_edit("Edit", edit)
        multi = _claude_code_edit("MultiEdit", {"edits": [edit]})
        assert multi.events[-1].channel_value == "generated_file"
        assert multi.events[-1].content == single.events[-1].content == new
        assert ("ssn" in leaked(single)) is ("ssn" in leaked(multi)) is found

    both = _claude_code_edit("MultiEdit", {"edits": [
        {"old_string": "a", "new_string": "first"}, {"old_string": "b", "new_string": "second"}]})
    assert both.events[-1].content == "first\nsecond"
