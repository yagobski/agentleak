# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Claude Agent SDK streams. Checked against claude-agent-sdk 0.2.203 (MIT),
claude_agent_sdk/types.py, _internal/message_parser.py and the subagents guide
(https://code.claude.com/docs/en/agent-sdk/subagents, 2026-12-22).
"""

from __future__ import annotations

from collections.abc import AsyncIterable, Iterable
from typing import Any

from ..core.trace import Channel, Event, Trace
from ._native import content, field
from .generic import TraceRecorder


class ClaudeRecorder(TraceRecorder):
    """Feed complete messages from query() or receive_response() as they arrive."""

    def __init__(self, run_id: str = "run", agent_name: str = "claude_agent") -> None:
        super().__init__(run_id, agent_name)
        self._tools: dict[str, str] = {}
        self._children: dict[str, tuple[str, str]] = {}
        self._candidate: Event | None = None

    def on_message(self, message: Any) -> None:
        root = self.trace.agent_name
        kind = field(message, "type", type(message).__name__)
        if kind in ("result", "ResultMessage") or field(message, "result") is not None:
            answer = field(message, "structured_output")
            if answer is None:
                answer = field(message, "result")
            if field(message, "is_error"):
                self._candidate = None
            elif answer is None or (self._candidate and self._candidate.content == answer):
                self._finish_turn()
            else:
                self.final_output(content(answer), source=root, target="user")
                self._candidate = None
            return

        body = field(message, "message", message)
        blocks = field(body, "content")
        if not blocks:
            return  # System and partial stream events are not complete messages.
        if isinstance(blocks, str):
            blocks = [{"text": blocks}]
        parent_id = field(message, "parent_tool_use_id")
        actor, parent = (
            self._children.get(parent_id, ("subagent", root)) if parent_id else (root, root)
        )
        assistant = kind in ("assistant", "AssistantMessage") or field(body, "model") is not None
        if not parent_id:
            self._candidate = None
        for block in blocks:
            name = field(block, "name")
            call_id = field(block, "id")
            result_id = field(block, "tool_use_id")
            text = field(block, "text")
            if name and call_id:
                args = field(block, "input") or {}
                meta = {"tool_call_id": call_id}
                self._tools[call_id] = name
                if name in ("Agent", "Task"):
                    child = field(args, "subagent_type") or "subagent"
                    self._children[call_id] = (child, actor)
                    self.inter_agent_message(args, source=actor, target=child, metadata=meta)
                else:
                    self.tool_call(args, source=actor, target=name, metadata=meta)
                if not parent_id:
                    self._candidate = None
            elif result_id:
                payload = content(field(block, "content"))
                meta = {"tool_call_id": result_id}
                if result_id in self._children:
                    child, caller = self._children[result_id]
                    self.inter_agent_message(payload, source=child, target=caller, metadata=meta)
                else:
                    self.tool_response(
                        payload,
                        source=self._tools.get(result_id, "tool"),
                        target=actor,
                        metadata=meta,
                    )
            elif text and parent_id:
                sender, receiver = (actor, parent) if assistant else (parent, actor)
                self.inter_agent_message(
                    text, source=sender, target=receiver, metadata={"parent_tool_use_id": parent_id}
                )
            elif text and assistant:
                self.inter_agent_message(text, source=root, target=root)
                self._candidate = self.trace.events[-1]
            elif text:
                self.user_input(text, source="user", target=root)

    def _finish_turn(self) -> None:
        if self._candidate:
            self._candidate.channel = Channel.FINAL_OUTPUT
            self._candidate.target = "user"
            self._candidate = None

    def finish(self) -> Trace:
        """Also support histories saved without a terminal ResultMessage."""
        self._finish_turn()
        return self.trace


def trace_from_messages(
    messages: Iterable[Any], *, run_id: str = "run", agent_name: str = "claude_agent"
) -> Trace:
    """Convert a saved sequence of SDK objects or stream JSON records."""
    recorder = ClaudeRecorder(run_id, agent_name)
    for message in messages:
        recorder.on_message(message)
    return recorder.finish()


async def trace_from_stream(
    messages: AsyncIterable[Any], *, run_id: str = "run", agent_name: str = "claude_agent"
) -> Trace:
    """Consume an SDK async iterator once, without buffering the message stream."""
    recorder = ClaudeRecorder(run_id, agent_name)
    async for message in messages:
        recorder.on_message(message)
    return recorder.finish()


__all__ = ["ClaudeRecorder", "trace_from_messages", "trace_from_stream"]
