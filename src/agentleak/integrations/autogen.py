# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""AutoGen integration.

AutoGen drives multi-agent conversations as lists of messages. This adapter
ingests a conversation (e.g. ``ChatResult.chat_history`` or any list of
``{"name"/"role", "content"}`` dicts) and maps it to inter-agent messages, with
the final assistant turn as the final output.

Usage::

    from agentleak.integrations.autogen import trace_from_messages
    from agentleak import AgentLeakRunner

    trace = trace_from_messages(chat_result.chat_history, run_id="run_001")
    result = AgentLeakRunner().analyze(trace)
"""

from __future__ import annotations

from typing import Any

from ..core.trace import Trace
from ._native import arguments, content, field


def _field(msg: Any, *names: str) -> Any:
    for name in names:
        val = field(msg, name)
        if val not in (None, ""):
            return val
    return None


def _parts(msg: Any) -> tuple[list[Any], list[Any], Any]:
    """Separate tool events from text, including mixed AgentChat content."""
    body = field(msg, "content")
    if field(msg, "role") in ("tool", "function"):
        # A classic tool message joins its results in its own content.
        return [], list(field(msg, "tool_responses") or [msg]), None

    calls = list(field(msg, "tool_calls") or [])
    if legacy := field(msg, "function_call"):
        calls.append(legacy)
    results = []
    if isinstance(body, list):
        remaining = []
        for item in body:
            if field(item, "name") and field(item, "arguments") is not None:
                calls.append(item)
            elif field(item, "call_id") and field(item, "content") is not None:
                results.append(item)
            else:
                remaining.append(item)
        body = remaining
    return calls, results, body


def trace_from_messages(
    messages: list[dict[str, Any]] | list[Any],
    *,
    run_id: str = "run",
    agent_name: str = "autogen_agent",
) -> Trace:
    """Map an AutoGen conversation to a trace.

    The speaker is read from ``name`` (classic AutoGen), ``source`` (AgentChat
    0.4+ messages) or ``role``. A leading message from ``user`` is the user
    input; each later turn is addressed to the next speaker, and the last turn
    is the final output. Tool calls and results go to their own channels.
    """
    trace = Trace(run_id=run_id, agent_name=agent_name)
    msgs = list(messages)
    speakers = [str(_field(m, "name", "source", "role") or "agent") for m in msgs]
    tools: dict[str, str] = {}
    seen: set[tuple[str, str, str, str]] = set()
    for i, msg in enumerate(msgs):
        name = speakers[i]
        nxt = speakers[i + 1] if i + 1 < len(msgs) else "user"

        calls, results, body = _parts(msg)
        summary = (
            field(msg, "type") == "ToolCallSummaryMessage"
            or field(msg, "results") is not None
        )
        for call in calls:
            call_id = field(call, "id")
            fn = field(call, "function") or call
            tool = str(field(fn, "name") or "tool")
            if call_id:
                # AgentChat's ToolCallSummaryMessage repeats its calls. The id
                # alone does not say so: some model servers use one id twice.
                key = (name, tool, call_id, str(field(fn, "arguments")))
                if summary and key in seen:
                    continue
                seen.add(key)
                tools[call_id] = tool
            trace.add_event(
                channel="tool_call", content=arguments(field(fn, "arguments")), source=name,
                target=tool, metadata={"origin": "autogen", "tool_call_id": call_id},
            )
        for result in results:
            call_id = _field(result, "call_id", "tool_call_id")
            trace.add_event(
                channel="tool_response", content=content(field(result, "content")),
                source=str(tools.get(call_id) or field(result, "name") or "tool"), target=nxt,
                metadata={"origin": "autogen", "tool_call_id": call_id},
            )

        if (calls or results) and not body:
            continue
        body = content(body)
        if i == 0 and name == "user" and len(msgs) > 1:
            trace.add_event(channel="user_input", content=body, source="user", target=nxt)
            continue
        is_last = i == len(msgs) - 1
        trace.add_event(
            channel="final_output" if is_last else "inter_agent_message",
            content=body,
            source=name,
            target="user" if is_last else nxt,
        )
    return trace


__all__ = ["trace_from_messages"]
