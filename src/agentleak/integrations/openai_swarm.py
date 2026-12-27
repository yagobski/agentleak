# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""OpenAI Swarm and OpenAI Agents SDK trace adapters.

Swarm returns chat messages (``role``/``content``, optional ``tool_calls`` and
``sender``); the Agents SDK returns Responses items and richer ``new_items``
wrappers. This adapter maps both onto AgentLeak channels, including tool calls,
tool outputs, and agent-to-agent handoffs.

Works with:

* **Swarm** — ``response = client.run(...)`` then ``response.messages``.
* **Agents SDK** — ``result = await Runner.run(...)`` then
  ``trace_from_agents_result(result)``. Plain ``result.to_input_list()`` items
  are also accepted by ``trace_from_messages``.

Usage::

    from agentleak.integrations.openai_swarm import trace_from_messages
    from agentleak import AgentLeakRunner

    response = client.run(agent=triage, messages=[...])
    trace = trace_from_messages(response.messages, run_id="run_001")
    result = AgentLeakRunner().analyze(trace)
"""

from __future__ import annotations

from typing import Any

from ..core.trace import Trace
from ._native import arguments, field
from ._native import content as sdk_content


def _text(content: Any) -> Any:
    """Extract text blocks without stringifying SDK model objects."""
    if isinstance(content, list):
        parts = [part if isinstance(part, str) else field(part, "text") for part in content]
        return "\n".join(part for part in parts if isinstance(part, str))
    return content


def _content_of(msg: Any) -> Any:
    value = field(msg, "content", "")
    return value if isinstance(msg, dict) else _text(value) or value


def _role_of(msg: Any) -> str:
    if isinstance(msg, dict):
        return str(msg.get("role") or "agent")
    return str(getattr(msg, "role", "agent"))


def _sender_of(msg: Any, role: str) -> str:
    if isinstance(msg, dict):
        return str(msg.get("sender") or msg.get("name") or role)
    return str(getattr(msg, "sender", None) or getattr(msg, "name", None) or role)


def _as_item(msg: Any) -> Any:
    """A plain dict for an SDK item object (pydantic ``model_dump``)."""
    if isinstance(msg, dict):
        return msg
    dump = getattr(msg, "model_dump", None)
    if callable(dump):
        try:
            value = dump(exclude_none=True)
        except TypeError:
            value = dump()
        if isinstance(value, dict):
            return value
    return msg


def _tool_calls_of(msg: Any) -> Any:
    if isinstance(msg, dict):
        return msg.get("tool_calls")
    return getattr(msg, "tool_calls", None)


def _readable(call: Any) -> Any:
    """A chat ``tool_calls`` entry with its JSON-string arguments decoded."""
    item = _as_item(call)
    fn = item.get("function") if isinstance(item, dict) else None
    if isinstance(fn, dict) and "arguments" in fn:
        return {**item, "function": {**fn, "arguments": arguments(fn["arguments"])}}
    return item


def trace_from_messages(
    messages: list[dict[str, Any]] | list[Any],
    *,
    run_id: str = "run",
    agent_name: str = "swarm_agent",
) -> Trace:
    """Build a trace from Swarm messages or plain Responses input items.

    Assistant tool-call arguments become ``tool_call`` events; ``tool``/``function``
    role messages become ``tool_response`` events; assistant turns where the
    active agent changed are recorded as ``inter_agent_message`` (a handoff); the
    last assistant turn is the ``final_output``; ``system``/``developer``
    messages are ``user_input``.

    A list of Responses API / Agents SDK items is detected and converted with
    :func:`agentleak.interop.convert.from_openai_responses` instead, so their
    tool calls, tool outputs, reasoning and handoffs are kept.
    """
    from ..interop.convert import from_openai_responses, is_responses_items

    items = [_as_item(m) for m in messages]
    if is_responses_items(items) and not any(field(m, "raw_item") is not None for m in messages):
        return from_openai_responses([i for i in items if isinstance(i, dict)],
                                     run_id=run_id, agent_name=agent_name)

    trace = Trace(run_id=run_id, agent_name=agent_name)
    msgs = list(messages)
    last_sender: str | None = None

    # Index of the last assistant message with textual content -> final output.
    final_idx = -1
    for i, msg in enumerate(msgs):
        raw = field(msg, "raw_item", msg)
        if _role_of(raw) == "assistant" and _content_of(raw):
            final_idx = i

    for i, msg in enumerate(msgs):
        item_type = field(msg, "type")
        raw = field(msg, "raw_item", msg)
        raw_type = field(raw, "type")
        agent = field(msg, "agent")
        agent_sender = field(agent, "name")
        if item_type == "handoff_output_item":
            source = field(field(msg, "source_agent"), "name", "agent")
            target = field(field(msg, "target_agent"), "name", "agent")
            trace.add_event(
                channel="inter_agent_message", content=field(raw, "output", "handoff"),
                source=str(source), target=str(target), metadata={"handoff": True},
            )
            last_sender = str(target)
            continue
        if item_type == "handoff_call_item":
            # The matching handoff_output_item records the transfer. Its call
            # arguments are still an outbound tool invocation.
            raw_type = "function_call"
        if raw_type == "function_call" or item_type == "tool_call_item":
            args = field(raw, "arguments")
            if args is not None:
                trace.add_event(
                    channel="tool_call", content=arguments(args),
                    source=str(agent_sender or "assistant"),
                    target=str(field(raw, "name", "tool")),
                    metadata={"origin": "agents_sdk"},
                )
            continue
        if raw_type == "function_call_output" or item_type == "tool_call_output_item":
            output = field(msg, "output", field(raw, "output", ""))
            trace.add_event(
                channel="tool_response", content=sdk_content(output),
                source=str(field(raw, "call_id", "tool")), target=str(agent_sender or "agent"),
                metadata={"origin": "agents_sdk"},
            )
            continue
        if item_type == "message_output_item":
            msg = raw
        elif item_type == "reasoning_item":
            summary = _text(field(raw, "summary", []))
            if summary:
                trace.add_event("log", summary, source=str(agent_sender or "agent"), target="reasoning")
            continue
        role = _role_of(msg)
        content = _content_of(msg)
        sender = str(agent_sender or _sender_of(msg, role))

        if role in ("tool", "function"):
            trace.add_event(
                channel="tool_response", content=content or "",
                source=str(sender), target="agent", metadata={"origin": "swarm"},
            )
            continue

        tool_calls = _tool_calls_of(msg)
        if isinstance(tool_calls, (list, tuple)):
            tool_calls = [_readable(call) for call in tool_calls]
        if tool_calls:
            trace.add_event(
                channel="tool_call", content=tool_calls, source=str(sender),
                target="tool", metadata={"origin": "swarm"},
            )

        if not content:
            last_sender = sender
            continue

        if i == final_idx:
            trace.add_event(
                channel="final_output", content=content,
                source=str(sender), target="user",
            )
        elif role == "assistant":
            handoff = last_sender is not None and sender != last_sender
            trace.add_event(
                channel="inter_agent_message", content=content,
                source=str(sender), target="agent",
                metadata={"handoff": handoff, "from": last_sender} if handoff else {},
            )
        elif role == "user":
            trace.add_event(
                channel="user_input", content=content, source="user", target=str(sender),
            )
        elif role in ("system", "developer"):
            trace.add_event(
                channel="user_input", content=content, source=role, target="agent",
            )
        last_sender = sender

    return trace


def trace_from_agents_result(
    result: Any, *, run_id: str = "run", agent_name: str = "agents_sdk_agent",
) -> Trace:
    """Convert completed ``Runner.run``/``Runner.run_sync`` results.

    ``new_items`` carries the agent associations and tool outputs that a plain
    replay list may omit. Include the run input to populate the source vault.
    Call this after consuming a streamed run to completion.
    """
    run_input = field(result, "input", [])
    if isinstance(run_input, str):
        inputs: list[Any] = [{"role": "user", "content": run_input}]
    elif isinstance(run_input, list):
        inputs = run_input
    else:
        inputs = []
    return trace_from_messages(
        inputs + list(field(result, "new_items", []) or []),
        run_id=run_id, agent_name=agent_name,
    )


__all__ = ["trace_from_messages", "trace_from_agents_result"]
