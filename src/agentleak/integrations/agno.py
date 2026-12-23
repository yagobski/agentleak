# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Agno Agent.run() output. Checked against agno 3.3.5 (Apache-2.0),
agno/run/agent.py and agno/models/{message,response}.py.
"""

from __future__ import annotations

from typing import Any

from ..core.trace import Trace
from ._native import arguments, content, field
from .generic import TraceRecorder


def trace_from_run(
    output: Any, *, run_id: str | None = None, agent_name: str | None = None
) -> Trace:
    """Read a RunOutput or its dict. Prefer ToolExecution over duplicate chat items."""
    agent = agent_name or field(output, "agent_name") or "agno_agent"
    rec = TraceRecorder(run_id or field(output, "run_id") or "run", agent)
    messages = [m for m in field(output, "messages") or [] if not field(m, "from_history")]
    prompt = field(field(output, "input"), "input_content")
    if prompt is not None:
        rec.user_input(content(prompt), source="user", target=agent)
    else:
        for msg in messages:
            if field(msg, "role") == "user":
                rec.user_input(content(field(msg, "content")), source="user", target=agent)

    tools = field(output, "tools")
    for tool in tools or []:
        name = field(tool, "tool_name") or "tool"
        meta = {"tool_call_id": field(tool, "tool_call_id")}
        rec.tool_call(arguments(field(tool, "tool_args")), source=agent, target=name, metadata=meta)
        result = field(tool, "result")
        if result is not None:
            rec.tool_response(content(result), source=name, target=agent, metadata=meta)

    if not tools:
        _message_tools(rec, messages)

    answer = field(output, "content")
    if answer is None and messages and field(messages[-1], "role") == "assistant":
        answer = field(messages[-1], "content")
    if answer is not None:
        rec.final_output(content(answer), source=agent, target="user")
    return rec.trace


def _message_tools(rec: TraceRecorder, messages: list[Any]) -> None:
    """Some saved runs contain only model messages."""
    agent = rec.trace.agent_name
    names: dict[str, str] = {}
    for msg in messages:
        if field(msg, "role") == "assistant":
            for call in field(msg, "tool_calls") or []:
                fn = field(call, "function")
                if not fn:
                    continue
                name = field(fn, "name") or "tool"
                call_id = field(call, "call_id") or field(call, "id")
                if call_id:
                    names[call_id] = name
                rec.tool_call(
                    arguments(field(fn, "arguments")),
                    source=agent,
                    target=name,
                    metadata={"tool_call_id": call_id},
                )
        elif field(msg, "role") == "tool":
            call_id = field(msg, "tool_call_id")
            name = field(msg, "tool_name") or names.get(call_id, "tool")
            rec.tool_response(
                content(field(msg, "content")),
                source=name,
                target=agent,
                metadata={"tool_call_id": call_id},
            )


__all__ = ["trace_from_run"]
