# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Bridge live Inspect AI state to the AgentLeak Inspect log converter."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from inspect_ai.event import Event
from inspect_ai.solver import TaskState

from agentleak import Trace
from agentleak.interop.inspect_ai import trace_from_messages


def sample_trace(
    state: TaskState, events: Iterable[Event], attachments: dict[str, str]
) -> tuple[Trace, int]:
    """Supplement chat history with model outputs and tools filtered out by solvers."""
    messages = [m.model_dump(mode="json") for m in state.messages]
    # A solver can clear state.messages after producing its answer. Recover
    # the first model input once, without replaying history on every turn.
    relevant = [e for e in events if e.event in ("model", "tool", "communication")]
    if not messages:
        for turn in relevant:
            if turn.event == "model" and turn.origin in (None, "agent"):
                messages = [m.model_dump(mode="json") for m in turn.input]
                break
    message_ids = {m["id"] for m in messages if m.get("id")}
    calls = {
        call["id"]: call for m in messages for call in m.get("tool_calls") or [] if call.get("id")
    }
    results = {m.get("tool_call_id") for m in messages if m.get("role") == "tool"}
    extra: list[dict[str, Any]] = []
    for event in relevant:
        if event.event == "model" and event.origin in (None, "agent"):
            if not event.output.choices:
                continue
            message = event.output.message.model_dump(mode="json")
            if message.get("id") in message_ids or (not message.get("id") and message in messages):
                continue
            # A model event and a tool execution can both describe the same call.
            unseen = [c for c in message.get("tool_calls") or [] if c["id"] not in calls]
            calls.update((c["id"], c) for c in unseen)
            extra.append({**message, "tool_calls": unseen})
        elif event.event == "tool" and event.origin in (None, "agent", "tool"):
            if event.id not in calls:
                call = {"id": event.id, "function": event.function, "arguments": event.arguments}
                calls[event.id] = call
                extra.append({"role": "assistant", "tool_calls": [call]})
            if event.agent:
                # Custom handoff tool names need the converter's transfer convention.
                calls[event.id]["function"] = f"transfer_to_{event.agent}"
            if event.id not in results:
                fields = event.model_dump(mode="json", include={"result", "error"})
                body = fields.get("result")
                extra.append(
                    {
                        "role": "tool",
                        "function": event.function,
                        "tool_call_id": event.id,
                        "content": body if isinstance(body, (list, str)) else str(body),
                        "error": fields.get("error"),
                    }
                )
                results.add(event.id)

    # Keep the agent's visible answer last. Solvers may also set output directly.
    if messages and messages[-1]["role"] == "assistant" and not messages[-1].get("tool_calls"):
        messages[-1:-1] = extra
    else:
        messages.extend(extra)
    completion = state.output.completion
    last = state.messages[-1] if state.messages else None
    if completion and not (last and last.role == "assistant" and last.text == completion):
        if (
            not messages
            or messages[-1].get("content") != completion
            or messages[-1]["role"] != "assistant"
        ):
            messages.append({"role": "assistant", "content": completion})

    trace, skipped = trace_from_messages(
        messages, run_id=f"inspect_{state.sample_id}_{state.epoch}", attachments=attachments
    )
    # Inspect's explicit communication records have no ChatMessage equivalent.
    for event in relevant:
        if event.event != "communication" or not event.send or event.send.rejected:
            continue
        record = event.send.record
        if record.content is not None:
            trace.add_event(
                "inter_agent_message" if record.kind == "message" else "shared_memory",
                record.content,
                source=record.sender,
                target=",".join(record.recipients) or event.channel or "unknown",
            )
    return trace, skipped
