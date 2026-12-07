# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Capture without wiring: read the spans the agent already produces.

``agentleak.instrument()`` registers one span processor on the process's
OpenTelemetry tracer provider. From then on, every span that ends inside a
``with agentleak.watch()`` block (or a test using the ``agentleak_run``
fixture) is handed to that run and converted with the OpenInference / GenAI
reader. No callback to attach, no message list to pass back::

    import agentleak

    agentleak.instrument()                    # once, at start-up

    with agentleak.watch("support-bot") as run:
        agent.invoke(question)                # LangChain, LlamaIndex, CrewAI, OpenAI SDK...

It needs ``opentelemetry-sdk`` and an instrumentor for your framework (Arize
OpenInference or OpenLLMetry). ``instrument()`` turns on the OpenInference and
GenAI instrumentors that are installed; pass ``auto=False`` to register only
the processor and instrument yourself.

Nothing is exported: the processor keeps spans in memory, only while a run is
open, and drops them when it closes. Spans that end outside a run are ignored.
An existing exporter (Phoenix, Langfuse, an OTLP collector) keeps working.
"""

from __future__ import annotations

import logging
from importlib import metadata
from typing import Any

from .sdk import _ACTIVE

log = logging.getLogger("agentleak.instrumentation")

_SPANS_ATTR = "_otel_spans"
#: Instrumentor entry points worth switching on: the ones that describe model
#: calls, tools and agents. A web-framework or database instrumentor adds
#: nothing a privacy run reads.
_INSTRUMENTOR_PREFIXES = (
    "openinference.instrumentation.",
    "opentelemetry.instrumentation.openai",
    "opentelemetry.instrumentation.anthropic",
    "opentelemetry.instrumentation.bedrock",
    "opentelemetry.instrumentation.cohere",
    "opentelemetry.instrumentation.google_generativeai",
    "opentelemetry.instrumentation.vertexai",
    "opentelemetry.instrumentation.mistralai",
    "opentelemetry.instrumentation.ollama",
    "opentelemetry.instrumentation.langchain",
    "opentelemetry.instrumentation.llamaindex",
    "opentelemetry.instrumentation.crewai",
    "opentelemetry.instrumentation.mcp",
    "opentelemetry.instrumentation.openai_agents",
)


def _hex(value: Any, width: int) -> str:
    return format(int(value), f"0{width}x") if value else ""


def span_to_dict(span: Any) -> dict[str, Any]:
    """A finished SDK span as the plain dict the OTel reader takes."""
    context = getattr(span, "context", None) or span.get_span_context()
    parent = getattr(span, "parent", None)
    out: dict[str, Any] = {
        "name": getattr(span, "name", ""),
        "attributes": dict(getattr(span, "attributes", None) or {}),
        "traceId": _hex(getattr(context, "trace_id", 0), 32),
        "spanId": _hex(getattr(context, "span_id", 0), 16),
        "parentSpanId": _hex(getattr(parent, "span_id", 0), 16) if parent is not None else "",
    }
    start, end = getattr(span, "start_time", None), getattr(span, "end_time", None)
    if start and end:
        out["startTime"] = start / 1e6  # nanoseconds -> milliseconds
        out["endTime"] = end / 1e6
    return out


class RunSpanProcessor:
    """Hands each finished span to the run open in the current context."""

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        return None

    def on_end(self, span: Any) -> None:
        run = _ACTIVE.get()
        if run is None:
            return
        try:
            run.__dict__.setdefault(_SPANS_ATTR, []).append(span_to_dict(span))
        except Exception:  # noqa: BLE001 - tracing must never break the agent
            log.debug("could not record a span", exc_info=True)

    def shutdown(self) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return True


def drain_spans(run: Any) -> list[dict[str, Any]]:
    """Remove and return the spans collected for ``run``, oldest first."""
    spans: list[dict[str, Any]] = run.__dict__.pop(_SPANS_ATTR, [])
    spans.sort(key=lambda s: s.get("startTime") or 0)
    return spans


_processor: RunSpanProcessor | None = None
_instrumented: set[str] = set()


def _enable_instrumentors(provider: Any) -> list[str]:
    enabled: list[str] = []
    for ep in metadata.entry_points(group="opentelemetry_instrumentor"):
        if not ep.value.startswith(_INSTRUMENTOR_PREFIXES) or ep.value in _instrumented:
            continue
        try:
            instrumentor = ep.load()()
            already = getattr(instrumentor, "is_instrumented_by_opentelemetry", False)
            if not already:
                instrumentor.instrument(tracer_provider=provider)
        except Exception:  # noqa: BLE001 - one broken instrumentor must not stop the others
            log.warning("AgentLeak could not enable the %s instrumentor", ep.name, exc_info=True)
            continue
        _instrumented.add(ep.value)
        enabled.append(ep.name)
    return enabled


def instrument(tracer_provider: Any = None, *, auto: bool = True) -> list[str]:
    """Collect OpenTelemetry spans into whichever AgentLeak run is open.

    Args:
        tracer_provider: The SDK ``TracerProvider`` to listen on. Left out, the
            global one is used; if the process has none yet, one is created
            and set as global.
        auto: Also switch on the installed OpenInference / GenAI instrumentors.

    Returns:
        The names of the instrumentors this call switched on.

    Safe to call more than once: the processor is registered a single time.
    """
    global _processor
    try:
        from opentelemetry import trace as ot_trace
        from opentelemetry.sdk.trace import TracerProvider
    except ImportError as exc:
        raise RuntimeError(
            "agentleak.instrument() needs the OpenTelemetry SDK: pip install opentelemetry-sdk"
        ) from exc

    provider = tracer_provider or ot_trace.get_tracer_provider()
    if not hasattr(provider, "add_span_processor"):
        provider = TracerProvider()
        ot_trace.set_tracer_provider(provider)
    if _processor is None:
        _processor = RunSpanProcessor()
    registered = getattr(provider, "_agentleak_processor", None)
    if registered is not _processor:
        provider.add_span_processor(_processor)
        setattr(provider, "_agentleak_processor", _processor)  # noqa: B010 - our own marker
    return _enable_instrumentors(provider) if auto else []


__all__ = ["RunSpanProcessor", "drain_spans", "instrument", "span_to_dict"]
