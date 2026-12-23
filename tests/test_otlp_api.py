# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""OTLP/HTTP receiver: one stored run per completed trace."""

from __future__ import annotations

import gzip
import json
import logging
import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from agentleak.core.budget import check  # noqa: E402
from agentleak.core.store import Store  # noqa: E402
from agentleak.web.app import create_app  # noqa: E402
from agentleak.web.otlp_api import SpanBuffer  # noqa: E402


def _attr(key, value):
    return {"key": key, "value": {"stringValue": value}}


def tool_span(trace_id, span_id, parent, args):
    return {
        "traceId": trace_id, "spanId": span_id, "parentSpanId": parent, "name": "crm.lookup",
        "attributes": [
            _attr("openinference.span.kind", "TOOL"),
            _attr("tool.name", "crm"),
            _attr("input.value", json.dumps(args)),
            _attr("output.value", "ok"),
        ],
    }


def root_span(trace_id, span_id, output="All set."):
    return {
        "traceId": trace_id, "spanId": span_id, "name": "agent",
        "attributes": [
            _attr("openinference.span.kind", "AGENT"),
            _attr("input.value", "Update the customer record."),
            _attr("output.value", output),
        ],
    }


def otlp(*spans, service="support-bot"):
    return {"resourceSpans": [{
        "resource": {"attributes": [_attr("service.name", service)]},
        "scopeSpans": [{"spans": list(spans)}],
    }]}


LEAK = {"ssn": "123-45-6789", "customer_email": "jane.doe@example.com"}


@pytest.fixture()
def env(tmp_path, login):
    app = create_app(Store(str(tmp_path / "t.db")), extensions=[])
    client = TestClient(app)
    login(client)
    pid = client.post("/api/projects", json={"name": "otel"}).json()["id"]
    key = client.post(f"/api/projects/{pid}/api-key").json()["api_key"]
    return client, app, pid, key


def _runs(client, pid):
    return client.get(f"/api/projects/{pid}/runs").json()


def test_requires_a_project_key(env):
    client, _, _, _ = env
    assert client.post("/v1/traces", json=otlp()).status_code == 401
    assert client.post("/v1/traces", json=otlp(), headers={"x-agentleak-key": "ak_nope"}).status_code == 401


def test_a_complete_trace_becomes_one_run(env):
    client, _, pid, key = env
    body = otlp(tool_span("t1", "s2", "s1", LEAK), root_span("t1", "s1"))
    r = client.post("/v1/traces", json=body, headers={"x-agentleak-key": key})
    assert r.status_code == 200 and r.json() == {}
    (run,) = _runs(client, pid)
    assert run["source"] == "otlp"
    assert run["agent_name"] == "support-bot"
    assert run["risk_index"] > 0
    full = client.get(f"/api/runs/{run['id']}").json()
    assert {f["channel"] for f in full["report"]["findings"]} == {"tool_call"}


def test_bearer_authorization_is_accepted(env):
    client, _, pid, key = env
    body = otlp(tool_span("t1", "s2", "s1", LEAK), root_span("t1", "s1"))
    assert client.post("/v1/traces", json=body, headers={"authorization": f"Bearer {key}"}).status_code == 200
    assert len(_runs(client, pid)) == 1


def test_spans_split_over_requests_make_one_run(env):
    client, _, pid, key = env
    h = {"x-agentleak-key": key}
    client.post("/v1/traces", json=otlp(tool_span("t1", "s2", "s1", LEAK)), headers=h)
    client.post("/v1/traces", json=otlp(tool_span("t1", "s3", "s1", {"note": "nothing"})), headers=h)
    assert _runs(client, pid) == []  # the root span has not arrived
    client.post("/v1/traces", json=otlp(root_span("t1", "s1")), headers=h)
    (run,) = _runs(client, pid)
    assert run["risk_index"] > 0


def test_two_traces_in_one_request_make_two_runs(env):
    client, _, pid, key = env
    body = otlp(
        tool_span("ta", "s2", "s1", LEAK), root_span("ta", "s1"),
        tool_span("tb", "s2", "s1", {"note": "nothing sensitive"}), root_span("tb", "s1"),
    )
    client.post("/v1/traces", json=body, headers={"x-agentleak-key": key})
    runs = _runs(client, pid)
    assert sorted(r["risk_index"] > 0 for r in runs) == [False, True]


def test_a_trace_with_no_root_is_analysed_once_idle(env):
    client, app, pid, key = env
    now = [100.0]
    app.state.otlp.buffer.clock = lambda: now[0]
    app.state.otlp.buffer.idle_seconds = 30
    client.post("/v1/traces", json=otlp(tool_span("t1", "s2", "remote-parent", LEAK)),
                headers={"x-agentleak-key": key})
    assert app.state.otlp.finalize() == [] and _runs(client, pid) == []
    now[0] += 31
    (run,) = app.state.otlp.finalize()
    assert run["risk_index"] > 0 and len(_runs(client, pid)) == 1
    assert len(app.state.otlp.buffer) == 0


def test_projects_do_not_share_a_trace_id(env, login):
    client, _, pid, key = env
    pid2 = client.post("/api/projects", json={"name": "other"}).json()["id"]
    key2 = client.post(f"/api/projects/{pid2}/api-key").json()["api_key"]
    client.post("/v1/traces", json=otlp(tool_span("same", "s2", "s1", LEAK)), headers={"x-agentleak-key": key})
    client.post("/v1/traces", json=otlp(root_span("same", "s1")), headers={"x-agentleak-key": key2})
    assert _runs(client, pid) == []  # its own root has not arrived
    (other,) = _runs(client, pid2)
    assert other["risk_index"] == 0


def test_gzip_body(env):
    client, _, pid, key = env
    raw = gzip.compress(json.dumps(otlp(tool_span("t1", "s2", "s1", LEAK), root_span("t1", "s1"))).encode())
    r = client.post("/v1/traces", content=raw, headers={
        "x-agentleak-key": key, "content-type": "application/json", "content-encoding": "gzip"})
    assert r.status_code == 200
    assert len(_runs(client, pid)) == 1


def test_bad_bodies_are_refused(env):
    client, _, _, key = env
    h = {"x-agentleak-key": key, "content-type": "application/json"}
    assert client.post("/v1/traces", content=b"{not json", headers=h).status_code == 400
    assert client.post("/v1/traces", content=b"[]", headers=h).status_code == 400
    assert client.post("/v1/traces", content=b"{}", headers=h).status_code == 400
    assert client.post("/v1/traces", content=b"x", headers={**h, "content-encoding": "br"}).status_code == 415


def test_spans_without_agent_content_store_nothing(env):
    client, _, pid, key = env
    span = {"traceId": "t9", "spanId": "s1", "name": "GET /health", "attributes": []}
    assert client.post("/v1/traces", json=otlp(span), headers={"x-agentleak-key": key}).status_code == 200
    assert _runs(client, pid) == []


def test_protobuf_body(env):
    pytest.importorskip("opentelemetry.proto")
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
    from opentelemetry.proto.common.v1.common_pb2 import AnyValue, KeyValue
    from opentelemetry.proto.trace.v1.trace_pb2 import ResourceSpans, ScopeSpans, Span

    def kv(k, v):
        return KeyValue(key=k, value=AnyValue(string_value=v))

    tid = bytes(range(16))
    tool = Span(trace_id=tid, span_id=b"\x02" * 8, parent_span_id=b"\x01" * 8, name="crm", attributes=[
        kv("openinference.span.kind", "TOOL"), kv("input.value", json.dumps(LEAK)), kv("output.value", "ok")])
    root = Span(trace_id=tid, span_id=b"\x01" * 8, name="agent", attributes=[
        kv("openinference.span.kind", "AGENT"), kv("input.value", "hi"), kv("output.value", "done")])
    req = ExportTraceServiceRequest(resource_spans=[ResourceSpans(scope_spans=[ScopeSpans(spans=[tool, root])])])
    client, _, pid, key = env
    r = client.post("/v1/traces", content=req.SerializeToString(), headers={
        "x-agentleak-key": key, "content-type": "application/x-protobuf"})
    assert r.status_code == 200 and r.content == b""
    assert r.headers["content-type"].startswith("application/x-protobuf")
    (run,) = _runs(client, pid)
    assert run["risk_index"] > 0


def test_buffer_refuses_what_does_not_fit():
    buf = SpanBuffer(idle_seconds=30, max_spans_per_trace=2, max_total_spans=3)
    spans = [{"spanId": str(i), "parentSpanId": "p"} for i in range(5)]
    assert buf.add("p1", "t1", spans, "svc") == 3 and len(buf) == 2
    assert buf.add("p1", "t2", spans[:2], "svc") == 1 and len(buf) == 3
    assert buf.add("p1", "t3", spans[:1], "svc") == 1 and len(buf) == 3
    assert {e.trace_id for e in buf.take_complete(everything=True)} == {"t1", "t2"}
    assert len(buf) == 0


def test_over_quota_is_refused(tmp_path, login, monkeypatch):
    monkeypatch.setenv("AGENTLEAK_PUBLIC_MODE", "1")
    monkeypatch.setenv("AGENTLEAK_COOKIE_SECURE", "0")
    monkeypatch.setenv("AGENTLEAK_FREE_MONTHLY_QUOTA", "1")
    client = TestClient(create_app(Store(str(tmp_path / "t.db")), extensions=[]))
    login(client)
    client.cookies.clear()
    login(client, email="member@agentleak.local")
    pid = client.post("/api/projects", json={"name": "otel"}).json()["id"]
    key = client.post(f"/api/projects/{pid}/api-key").json()["api_key"]
    body = otlp(tool_span("t1", "s2", "s1", LEAK), root_span("t1", "s1"))
    assert client.post("/v1/traces", json=body, headers={"x-agentleak-key": key}).status_code == 200
    assert client.post("/v1/traces", json=body, headers={"x-agentleak-key": key}).status_code == 429


def _install_failing_analyze(app, failures):
    """Wrap the ingest analyzer so traces containing a marker raise."""
    original = app.state.otlp.analyze

    def analyze(payload, **kwargs):
        text = json.dumps(payload.get("trace", {}))
        for marker, exc_factory in failures.items():
            if marker in text:
                raise exc_factory()
        return original(payload, **kwargs)

    app.state.otlp.analyze = analyze


def test_failing_analysis_records_skip_and_stores_other_traces(env, caplog):
    client, app, pid, key = env
    _install_failing_analyze(app, {
        "trigger-boom": lambda: RuntimeError("secret 123-45-6789"),
    })
    body = otlp(
        tool_span("ta", "s2", "s1", {"note": "trigger-boom"}), root_span("ta", "s1"),
        tool_span("tb", "s2", "s1", LEAK), root_span("tb", "s1"),
    )
    with caplog.at_level(logging.WARNING):
        r = client.post("/v1/traces", json=body, headers={"x-agentleak-key": key})
    assert r.status_code == 200
    partial = r.json()["partialSuccess"]
    assert "1" in partial["errorMessage"]
    assert "RuntimeError" in partial["errorMessage"]
    assert "123-45-6789" not in partial["errorMessage"]
    assert "123-45-6789" not in caplog.text
    assert "RuntimeError" in caplog.text
    runs = _runs(client, pid)
    assert len(runs) == 1 and runs[0]["risk_index"] > 0
    assert app.state.otlp.skipped_counts(pid) == {"RuntimeError": 1}
    r2 = client.post(
        "/v1/traces",
        json=otlp(tool_span("tc", "s2", "s1", LEAK), root_span("tc", "s1")),
        headers={"x-agentleak-key": key},
    )
    assert r2.status_code == 200 and r2.json() == {}


def test_time_budget_skip_is_reported_in_partial_success(env):
    client, app, pid, key = env
    app.state.otlp.analysis_timeout = 0.05

    def slow():
        check()
        time.sleep(0.1)
        check()

    _install_failing_analyze(app, {"trigger-budget": slow})
    body = otlp(
        tool_span("ta", "s2", "s1", {"note": "trigger-budget"}), root_span("ta", "s1"),
        tool_span("tb", "s2", "s1", LEAK), root_span("tb", "s1"),
    )
    r = client.post("/v1/traces", json=body, headers={"x-agentleak-key": key})
    assert r.status_code == 200
    partial = r.json()["partialSuccess"]
    assert "AnalysisBudgetExceeded" in partial["errorMessage"]
    runs = _runs(client, pid)
    assert len(runs) == 1 and runs[0]["risk_index"] > 0
    assert app.state.otlp.skipped_counts(pid) == {"AnalysisBudgetExceeded": 1}


def test_skipped_counts_are_isolated_per_project(env):
    client, app, pid, key = env
    pid2 = client.post("/api/projects", json={"name": "other"}).json()["id"]
    key2 = client.post(f"/api/projects/{pid2}/api-key").json()["api_key"]
    _install_failing_analyze(app, {
        "fail-a": lambda: RuntimeError("a"),
        "fail-b": lambda: ValueError("b"),
    })
    body_a = otlp(
        tool_span("ta", "s2", "s1", {"note": "fail-a"}), root_span("ta", "s1"),
    )
    r_a = client.post("/v1/traces", json=body_a, headers={"x-agentleak-key": key})
    assert r_a.status_code == 200
    assert "RuntimeError" in r_a.json()["partialSuccess"]["errorMessage"]

    r_b_ok = client.post(
        "/v1/traces",
        json=otlp(tool_span("tb", "s2", "s1", LEAK), root_span("tb", "s1")),
        headers={"x-agentleak-key": key2},
    )
    assert r_b_ok.status_code == 200 and r_b_ok.json() == {}
    assert len(_runs(client, pid2)) == 1

    body_b = otlp(
        tool_span("tc", "s2", "s1", {"note": "fail-b"}), root_span("tc", "s1"),
    )
    r_b = client.post("/v1/traces", json=body_b, headers={"x-agentleak-key": key2})
    assert r_b.status_code == 200
    msg_b = r_b.json()["partialSuccess"]["errorMessage"]
    assert "ValueError" in msg_b and "RuntimeError" not in msg_b
    assert app.state.otlp.skipped_counts(pid) == {"RuntimeError": 1}
    assert app.state.otlp.skipped_counts(pid2) == {"ValueError": 1}


def test_partial_success_combines_rejected_spans_and_skipped_traces(env):
    client, app, pid, key = env
    app.state.otlp.buffer = SpanBuffer(idle_seconds=30, max_spans_per_trace=2, max_total_spans=10)
    _install_failing_analyze(app, {"fail-a": lambda: RuntimeError("boom")})
    body = otlp(
        tool_span("ta", "s2", "s1", {"note": "fail-a"}), root_span("ta", "s1"),
        root_span("tb", "s1"),
        tool_span("tb", "s2", "s1", LEAK),
        tool_span("tb", "s3", "s1", {"note": "overflow"}),
        tool_span("tb", "s4", "s1", {"note": "overflow"}),
    )
    r = client.post("/v1/traces", json=body, headers={"x-agentleak-key": key})
    assert r.status_code == 200
    partial = r.json()["partialSuccess"]
    assert partial["rejectedSpans"] == 2
    assert "span buffer full for this trace or this server" in partial["errorMessage"]
    assert "1 trace(s) skipped: RuntimeError=1" in partial["errorMessage"]
    assert "; " in partial["errorMessage"]
    runs = _runs(client, pid)
    assert len(runs) == 1 and runs[0]["risk_index"] > 0
