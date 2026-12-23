# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT

from __future__ import annotations

import json
from types import SimpleNamespace as Obj

from agentleak import AgentLeakRunner
from agentleak.integrations.a2a import trace_from_events


def test_a2a_task_history_status_and_card():
    card = Obj(
        name="Billing",
        version="v1",
        provider=Obj(organization="Demo"),
        signatures=[Obj(signature="omitted", protected="omitted")],
        url="omitted",
    )
    request = Obj(message_id="m1", role="user", parts=[Obj(root=Obj(text="a@example.com"))])
    reply = Obj(message_id="m2", role="agent", parts=[Obj(root=Obj(data={"reply": "done"}))])
    task = Obj(
        id="t",
        history=[request, reply],
        status=Obj(message=reply),
        artifacts=[
            Obj(
                artifact_id="f",
                name="note",
                parts=[
                    Obj(root=Obj(file=Obj(uri="https://example.org/b@example.com", name="file")))
                ],
            )
        ],
    )
    trace = trace_from_events([task], agent_card=card, agent_name="support", peer_name="billing")
    assert [(e.channel_value, e.source, e.target) for e in trace.events] == [
        ("inter_agent_message", "support", "billing"),
        ("inter_agent_message", "billing", "support"),
        ("generated_file", "billing", "support"),
    ]
    assert trace.metadata["signed_agent_card"] == {
        "name": "Billing",
        "version": "v1",
        "organization": "Demo",
        "verified": False,
    }
    assert trace.events[0].metadata["signed_agent_card"] == trace.metadata["signed_agent_card"]
    assert "omitted" not in json.dumps(trace.to_dict())
    report = AgentLeakRunner().analyze(trace)
    assert {f.channel for f in report.leaked_findings()} == {
        "inter_agent_message",
        "generated_file",
    }
    assert "a@example.com" not in json.dumps(report.to_dict())


def test_stream_envelopes_and_standalone_artifacts():
    trace = trace_from_events(
        [
            {"message": {"messageId": "a", "role": "ROLE_USER", "parts": [{"text": "go"}]}},
            {"task": {"history": [{"messageId": "a", "parts": [{"text": "go"}]}]}},
            {
                "statusUpdate": {
                    "status": {"message": {"role": "ROLE_AGENT", "parts": [{"data": {"count": 0}}]}}
                }
            },
            {"artifactUpdate": {"artifact": {"artifactId": "f", "parts": [{"raw": b"abc"}]}}},
            {"artifactId": "f", "parts": [{"text": "next chunk"}]},
        ],
        agent_card={"name": "unsigned"},
    )
    assert not trace.metadata
    assert [e.channel_value for e in trace.events] == ["inter_agent_message"] * 2 + [
        "generated_file"
    ] * 2
    assert trace.events[0].source == "client_agent"
    assert trace.events[1].content == [{"data": {"count": 0}}]
    assert trace.events[2].content == {"parts": [{"raw": "YWJj"}]}
    assert "next chunk" in trace.events[3].searchable_text


def test_protobuf_presence_and_structured_parts():
    # The OTLP extra already brings protobuf. No A2A SDK needed.
    import pytest

    struct = pytest.importorskip("google.protobuf.struct_pb2")
    item = struct.Struct()
    item.update({"message": {"role": "ROLE_AGENT", "parts": [{"data": {"note": "ok"}}]}})
    trace = trace_from_events([item])
    assert trace.events[0].content == [{"data": {"note": "ok"}}]


def test_only_declared_key_ids_are_retained():
    import base64

    header = json.dumps({"kid": "demo", "jku": "https://example.org/ignored"}).encode()
    encoded = base64.urlsafe_b64encode(header).decode().rstrip("=")
    card = {"name": "peer", "signatures": [{"protected": encoded}, {"protected": "invalid"}]}
    trace = trace_from_events([], agent_card=card)
    assert trace.metadata["signed_agent_card"]["key_ids"] == ["demo"]
    assert "ignored" not in json.dumps(trace.metadata)
    assert encoded not in json.dumps(trace.metadata)


def test_artifact_append_is_scoped_to_task():
    def update(task, text, append=False):
        return {
            "artifactUpdate": {
                "taskId": task,
                "artifact": {"artifactId": "f", "parts": [{"text": text}]},
                "append": append,
            }
        }

    trace = trace_from_events(
        [update("one", "person@"), update("two", "other"), update("one", "example.org", True)]
    )
    assert len(trace.events) == 2
    assert "person@example.org" in trace.events[0].searchable_text
    assert trace.events[1].content == {"parts": [{"text": "other"}]}
    assert [f.channel for f in AgentLeakRunner().analyze(trace).leaked_findings()] == [
        "generated_file"
    ]
