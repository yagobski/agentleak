# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""agentleak.instrument(): OpenTelemetry spans land in the open run."""

from __future__ import annotations

import asyncio
import json

import pytest

pytest.importorskip("opentelemetry.sdk.trace")
from opentelemetry.sdk.trace import TracerProvider  # noqa: E402

import agentleak  # noqa: E402
from agentleak.instrumentation import RunSpanProcessor, span_to_dict  # noqa: E402

LEAK = {"ssn": "123-45-6789", "customer_email": "jane.doe@example.com"}


@pytest.fixture()
def tracer():
    provider = TracerProvider()
    assert agentleak.instrument(provider, auto=False) == []
    return provider.get_tracer("test")


def _agent(tracer, tool_args, answer="All set."):
    with tracer.start_as_current_span("agent") as root:
        root.set_attribute("openinference.span.kind", "AGENT")
        root.set_attribute("input.value", "Update the record.")
        with tracer.start_as_current_span("crm") as tool:
            tool.set_attribute("openinference.span.kind", "TOOL")
            tool.set_attribute("tool.name", "crm")
            tool.set_attribute("input.value", json.dumps(tool_args))
            tool.set_attribute("output.value", "ok")
        root.set_attribute("output.value", answer)


def test_spans_inside_a_run_are_analysed(tracer):
    with agentleak.watch(print_summary=False) as run:
        _agent(tracer, LEAK)
    assert run.report.risk_index > 0
    assert {f.channel for f in run.report.leaked_findings()} == {"tool_call"}
    channels = [e.channel_value for e in run.trace.events]
    assert channels[0] == "user_input" and channels[-1] == "final_output"
    assert "_otel_spans" not in run.__dict__


def test_spans_outside_a_run_are_ignored(tracer):
    _agent(tracer, LEAK)
    with agentleak.watch(print_summary=False) as run:
        run.final_output("nothing happened")
    assert run.report.risk_index == 0 and len(run.trace.events) == 1


def test_concurrent_runs_get_their_own_spans(tracer):
    async def one(leak):
        with agentleak.watch(print_summary=False) as run:
            await asyncio.sleep(0.01)
            _agent(tracer, LEAK if leak else {"ticket": "T-1"})
            await asyncio.sleep(0.01)
        return run.report.risk_index

    async def main():
        return await asyncio.gather(one(True), one(False))

    leaky, clean = asyncio.run(main())
    assert leaky > 0 and clean == 0


def test_instrument_is_idempotent():
    provider = TracerProvider()
    agentleak.instrument(provider, auto=False)
    agentleak.instrument(provider, auto=False)
    tracer = provider.get_tracer("t")
    with agentleak.watch(print_summary=False) as run:
        _agent(tracer, LEAK)
    assert sum(1 for e in run.trace.events if e.channel_value == "tool_call") == 1


def test_span_to_dict_shape(tracer):
    captured = []

    class Keep(RunSpanProcessor):
        def on_end(self, span):
            captured.append(span_to_dict(span))

    provider = TracerProvider()
    provider.add_span_processor(Keep())
    t = provider.get_tracer("t")
    with t.start_as_current_span("root"):
        with t.start_as_current_span("child") as child:
            child.set_attribute("k", "v")
    child_d, root_d = captured
    assert child_d["parentSpanId"] == root_d["spanId"] and root_d["parentSpanId"] == ""
    assert len(root_d["traceId"]) == 32 and len(root_d["spanId"]) == 16
    assert child_d["attributes"] == {"k": "v"}
    assert child_d["startTime"] <= child_d["endTime"]


def test_a_processor_error_never_reaches_the_agent(tracer, monkeypatch):
    import agentleak.instrumentation as mod

    monkeypatch.setattr(mod, "span_to_dict", lambda span: 1 / 0)
    with agentleak.watch(print_summary=False) as run:
        _agent(tracer, LEAK)  # must not raise
    assert run.report is not None
