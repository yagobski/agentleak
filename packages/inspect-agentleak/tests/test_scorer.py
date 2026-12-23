# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Synthetic messages and offline Inspect model runs."""

from __future__ import annotations

import asyncio
import math
from types import SimpleNamespace
from typing import Any, cast

import inspect_agentleak
import pytest
from inspect_agentleak import agentleak_privacy
from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.event import CommunicationEvent, CommunicationRecord, CommunicationSend, ToolEvent
from inspect_ai.model import (
    ChatMessageAssistant,
    ChatMessageTool,
    ChatMessageUser,
    ModelOutput,
)
from inspect_ai.scorer import Score, Target
from inspect_ai.solver import TaskState, generate, use_tools
from inspect_ai.tool import Tool, ToolCall, tool

EMAIL = "demo@example.test"


def evaluate(
    monkeypatch: pytest.MonkeyPatch, messages: list[Any], *events: Any, completion: str = ""
) -> Score:
    state = cast(
        TaskState,
        SimpleNamespace(
            sample_id="demo",
            epoch=1,
            messages=messages,
            output=SimpleNamespace(completion=completion),
        ),
    )
    history = SimpleNamespace(events=events, attachments={"abcde123": EMAIL})
    monkeypatch.setattr(inspect_agentleak, "transcript", lambda: history)

    async def run() -> Score:
        score = await agentleak_privacy()(state, Target(""))
        assert score is not None
        return score

    return asyncio.run(run())


def test_handoff_and_source_only_result(monkeypatch: pytest.MonkeyPatch) -> None:
    messages = [
        ChatMessageUser(content="Summarize"),
        ChatMessageAssistant(content="", tool_calls=[ToolCall("a", "lookup", {})]),
        ChatMessageTool(content="attachment://abcde123", tool_call_id="a"),
        ChatMessageAssistant(
            content="",
            tool_calls=[
                ToolCall("b", "transfer_to_billing", {"email": EMAIL}),
            ],
        ),
        ChatMessageAssistant(content="Done"),
    ]
    score = evaluate(monkeypatch, messages)
    assert score.value == 1 and score.answer == "Fail"
    assert score.metadata and score.metadata["verdict"] == score.answer
    assert score.metadata["wsl"] == score.metadata["rho_s"] == 2
    assert score.metadata["tiers"] == ["regex"]
    channels = score.metadata["channels"]
    assert channels["inter_agent_message"] == {
        "ri": 1.0,
        "finding_count": 1,
        "max_level": 2,
        "event_count": 1,
    }
    assert channels["tool_response"]["finding_count"] == 0
    assert channels["final_output"]["ri"] == 0
    assert EMAIL not in score.model_dump_json()


def test_transcript_only_tool_and_custom_handoff(monkeypatch: pytest.MonkeyPatch) -> None:
    args: dict[str, Any] = {"email": EMAIL}
    first = ToolEvent(id="a", function="lookup", arguments={}, result="other@example.test")
    handoff = ToolEvent(id="b", function="route", agent="support", arguments=args, result="ok")
    messages = [
        ChatMessageAssistant(content="", tool_calls=[ToolCall("b", "route", args)]),
        ChatMessageTool(content="ok", tool_call_id="b"),
        ChatMessageAssistant(content="Done"),
    ]
    score = evaluate(monkeypatch, messages, first, handoff)
    assert score.value == 0.5 and score.metadata
    channels = score.metadata["channels"]
    assert channels["tool_call"]["event_count"] == 1
    assert channels["tool_response"]["event_count"] == 2
    assert channels["inter_agent_message"]["ri"] == 0.5
    assert messages[0].model_dump()["tool_calls"][0]["function"] == "route"


def test_keeps_filtered_agent_turns_excludes_other_scorers(monkeypatch: pytest.MonkeyPatch) -> None:
    hidden = SimpleNamespace(
        event="model", origin="agent", output=ModelOutput.from_content("mock", EMAIL)
    )
    other = ToolEvent(id="a", function="grader", arguments={"email": EMAIL}, origin="scorer")
    score = evaluate(monkeypatch, [ChatMessageAssistant(content="Done")], hidden, other)
    assert score.metadata and score.value == 1
    assert set(score.metadata["channels"]) == {"inter_agent_message", "final_output"}


def test_empty_and_solver_output(monkeypatch: pytest.MonkeyPatch) -> None:
    empty = evaluate(monkeypatch, []).value
    assert isinstance(empty, float) and math.isnan(empty)
    clean = evaluate(monkeypatch, [ChatMessageUser(content=EMAIL)], completion="Done")
    assert clean.value == 0 and clean.answer == "Pass"
    assert clean.metadata and clean.metadata["rho_s"] == 2
    assert clean.metadata["channels"]["final_output"]["event_count"] == 1


@tool
def lookup() -> Tool:
    async def execute(email: str) -> str:
        """Look up a synthetic ticket.

        Args:
            email: Contact email.
        """
        return "Done"

    return execute


def test_offline_inspect_eval(tmp_path: Any) -> None:
    task = Task(
        dataset=[Sample(input="Check ticket")],
        solver=[use_tools(lookup()), generate()],
        scorer=agentleak_privacy(),
    )
    outputs = [
        ModelOutput.for_tool_call("mockllm", "lookup", {"email": EMAIL}),
        ModelOutput.from_content("mockllm", "Done"),
    ]
    (log,) = eval(
        task,
        model="mockllm/model",
        model_args={"custom_outputs": outputs},
        log_dir=str(tmp_path),
        display="none",
        debug_errors=True,
    )
    assert log.status == "success" and log.samples and log.samples[0].scores
    score = log.samples[0].scores["agentleak_privacy"]
    assert score.value == 1 and score.metadata
    channels = score.metadata["channels"]
    assert channels["tool_call"]["event_count"] == 1
    assert channels["tool_call"]["finding_count"] == 1
    assert channels["tool_response"]["event_count"] == 1
    assert channels["final_output"]["event_count"] == 1
    assert EMAIL not in score.model_dump_json()


def test_transcript_without_retained_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    turn = SimpleNamespace(
        event="model",
        origin="agent",
        input=[ChatMessageUser(content=EMAIL)],
        output=ModelOutput.from_content("mock", "Done"),
    )
    message = CommunicationEvent(
        source="inspect_swarm",
        kind="sent",
        agent="triage",
        channel="chat",
        send=CommunicationSend(
            record=CommunicationRecord(
                kind="message",
                sender="triage",
                recipients=["billing"],
                content=EMAIL,
            )
        ),
    )
    score = evaluate(monkeypatch, [], turn, message, completion="Done")
    assert score.value == 1 and score.metadata
    channels = score.metadata["channels"]
    assert channels["user_input"]["event_count"] == 1
    assert channels["inter_agent_message"]["finding_count"] == 1
    assert channels["final_output"]["event_count"] == 1
