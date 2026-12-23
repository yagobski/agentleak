# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Strands agent.messages. Checked against strands-agents 1.70.0
(Apache-2.0, strands/types/content.py and strands/types/tools.py).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..core.trace import Trace
from ._native import content, field
from .generic import TraceRecorder


def trace_from_messages(
    messages: Iterable[Any], *, run_id: str = "run", agent_name: str = "strands_agent"
) -> Trace:
    """Read a snapshot of agent.messages, including parallel tool results."""
    rec = TraceRecorder(run_id, agent_name)
    tools: dict[str, str] = {}
    history = list(messages)
    for index, message in enumerate(history):
        role = field(message, "role")
        blocks = field(message, "content") or []
        final = index == len(history) - 1 and not any(field(b, "toolUse") for b in blocks)
        for block in blocks:
            call = field(block, "toolUse")
            result = field(block, "toolResult")
            text = field(block, "text")
            if call:
                name = field(call, "name") or "tool"
                call_id = field(call, "toolUseId")
                if call_id:
                    tools[call_id] = name
                rec.tool_call(
                    content(field(call, "input")),
                    source=agent_name,
                    target=name,
                    metadata={"tool_call_id": call_id},
                )
            elif result:
                # Strands carries tool results in the user role, alongside text.
                call_id = field(result, "toolUseId")
                parts = [
                    part
                    for part in field(result, "content") or []
                    if "text" in part or "json" in part
                ]
                rec.tool_response(
                    parts,
                    source=tools.get(call_id, "tool"),
                    target=agent_name,
                    metadata={"tool_call_id": call_id, "status": field(result, "status")},
                )
            elif text and role == "user":
                rec.user_input(text, source="user", target=agent_name)
            elif text and role == "assistant":
                if final:
                    rec.final_output(text, source=agent_name, target="user")
                else:
                    rec.inter_agent_message(text, source=agent_name, target=agent_name)
    return rec.trace


__all__ = ["trace_from_messages"]
