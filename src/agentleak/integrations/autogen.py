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
        val = msg.get(name) if isinstance(msg, dict) else getattr(msg, name, None)
        if val not in (None, ""):
            return val
    return None


def _tool_calls(msg: Any) -> list[Any]:
    """Classic ``tool_calls`` (``function_call`` in older versions), or the
    ``FunctionCall`` items of an AgentChat event."""
    body = _field(msg, "content")
    items = body if isinstance(body, list) else []
    legacy = _field(msg, "function_call")
    return [
        *(_field(msg, "tool_calls") or []),
        *([legacy] if legacy else []),
        *(c for c in items if field(c, "name") and field(c, "arguments") is not None),
    ]


def _tool_results(msg: Any) -> list[Any]:
    """Classic tool messages, or the ``FunctionExecutionResult`` items of an AgentChat event."""
    if field(msg, "role") in ("tool", "function"):
        # A classic message with several results joins them in its own content.
        return list(_field(msg, "tool_responses") or [msg])
    body = _field(msg, "content")
    return [r for r in body if field(r, "call_id")] if isinstance(body, list) else []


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
    seen: set[tuple[str, str]] = set()
    for i, msg in enumerate(msgs):
        name = speakers[i]
        nxt = speakers[i + 1] if i + 1 < len(msgs) else "user"

        calls, results = _tool_calls(msg), _tool_results(msg)
        for call in calls:
            call_id = field(call, "id")
            fn = field(call, "function") or call
            tool = str(field(fn, "name") or "tool")
            if call_id:
                # AgentChat's ToolCallSummaryMessage repeats its calls. The id
                # alone does not say so: some model servers use one id twice.
                key = (call_id, str(field(fn, "arguments")))
                if key in seen:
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

        body = _field(msg, "content")
        if results or (calls and (not body or isinstance(body, list))):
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
