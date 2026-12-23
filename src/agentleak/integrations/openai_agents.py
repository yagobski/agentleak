# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""OpenAI Agents SDK tracing, checked against openai-agents 0.29.0 (MIT),
agents/tracing/{processor_interface,span_data}.py and run_internal/turn_resolution.py.

Install one tracing_processor() with agents.tracing.add_trace_processor.
Only SDK traces started inside agentleak.watch() or capture() are collected.
"""

from __future__ import annotations

from threading import Lock
from typing import Any

from ..core.trace import Channel, Event, Trace
from ..interop.convert import text_of
from ..sdk import active_capture
from ._native import arguments, content, field
from .generic import TraceRecorder


class _Run(TraceRecorder):
    """State local to one SDK trace, even when agents run concurrently."""

    def __init__(self, trace: Trace) -> None:
        self.trace = trace
        self.agents: dict[str, str] = {}
        self.handoffs: dict[str, Event] = {}
        self.first_model = True
        self.answer: Event | None = None

    def end_span(self, span: Any) -> None:
        data = span.span_data
        actor = self.agents.get(span.parent_id, self.trace.agent_name)
        meta = {"span_id": span.span_id}
        if data.type == "function":
            self.answer = None
            if data.input is not None:
                self.tool_call(arguments(data.input), source=actor, target=data.name, metadata=meta)
            if data.output is not None:
                self.tool_response(
                    content(data.output), source=data.name, target=actor, metadata=meta
                )
        elif data.type == "handoff" and data.to_agent:
            self.answer = None
            sender = data.from_agent or actor
            self.inter_agent_message(
                {"from_agent": sender, "to_agent": data.to_agent},
                source=sender,
                target=data.to_agent,
                metadata=meta,
            )
            self.handoffs[data.to_agent] = self.trace.events[-1]
        elif data.type in ("response", "generation"):
            self._model_input(actor, data.input)
            self.answer = None
            if data.type == "response":
                text = field(data.response, "output_text")
                if text:
                    self._output(actor, text, meta)
            else:
                for message in data.output or []:
                    text = field(message, "content") or field(message, "output_text")
                    if not text:
                        # Streamed Chat Completions store a serialized Response
                        # (agents/models/_trace.py), not a chat message.
                        text = text_of(
                            [
                                item
                                for item in field(message, "output") or []
                                if field(item, "type") == "message"
                            ]
                        )
                    if text:
                        self._output(actor, text, meta)

    def _model_input(self, actor: str, value: Any) -> None:
        # A HandoffSpanData has names only. The next agent's actual input
        # reflects any handoff input filter. Never assume all history was sent.
        handoff = self.handoffs.pop(actor, None)
        if handoff is not None:
            forwarded = (
                value
                if isinstance(value, str)
                else [
                    item
                    for item in value or []
                    if field(item, "role") not in ("system", "developer")
                ]
            )
            if forwarded:
                handoff.content = content(forwarded)
        elif self.first_model:
            if isinstance(value, str):
                self.user_input(value, source="user", target=actor)
            else:
                for item in value or []:
                    if field(item, "role") == "user":
                        self.user_input(
                            content(field(item, "content")), source="user", target=actor
                        )
        self.first_model = False

    def _output(self, actor: str, text: Any, meta: dict[str, str]) -> None:
        self.inter_agent_message(content(text), source=actor, target=actor, metadata=meta)
        self.answer = self.trace.events[-1]

    def finish(self) -> None:
        if self.answer:
            self.answer.channel = Channel.FINAL_OUTPUT
            self.answer.target = "user"


def tracing_processor() -> Any:
    """Create a real TracingProcessor without altering the global SDK configuration."""
    try:
        from agents.tracing import TracingProcessor
    except ImportError as exc:
        raise RuntimeError("OpenAI Agents tracing requires pip install openai-agents") from exc

    class AgentLeakProcessor(TracingProcessor):
        def __init__(self) -> None:
            self._lock = Lock()
            self._runs: dict[str, _Run] = {}

        def on_trace_start(self, trace: Any) -> None:
            capture = active_capture()
            if capture is not None:
                with self._lock:
                    self._runs[trace.trace_id] = _Run(capture.trace)

        def on_span_start(self, span: Any) -> None:
            with self._lock:
                run = self._runs.get(span.trace_id)
                if run is None:
                    return
                if span.span_data.type == "agent":
                    run.agents[span.span_id] = span.span_data.name
                elif span.span_data.type == "turn":
                    run.agents[span.span_id] = span.span_data.agent_name
                elif span.parent_id in run.agents:
                    run.agents[span.span_id] = run.agents[span.parent_id]

        def on_span_end(self, span: Any) -> None:
            with self._lock:
                run = self._runs.get(span.trace_id)
                if run:
                    run.end_span(span)

        def on_trace_end(self, trace: Any) -> None:
            with self._lock:
                run = self._runs.pop(trace.trace_id, None)
                if run:
                    run.finish()

        def shutdown(self) -> None:
            with self._lock:
                self._runs.clear()

        def force_flush(self) -> None:
            """Events are recorded synchronously."""

    return AgentLeakProcessor()


__all__ = ["tracing_processor"]
