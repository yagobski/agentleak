# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Read LangSmith runs locally. No SDK, credentials or implicit child lookups."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from ..core.agentrisk import BASELINE_CHANNELS
from ..core.trace import CHANNELS, MAX_CONTENT_DEPTH, Trace, _depth
from ..interop.base import InteropError, observation, safe_id
from ._native import arguments, content, field
from .generic import TraceRecorder

_TOOLS = ("tool", "retriever")


def is_langsmith(data: Any) -> bool:
    """Recognize run records before testing for AgentLeak's own 'events' array."""
    if isinstance(data, dict) and "run_type" not in data:
        data = data.get("runs", data.get("items"))
    if isinstance(data, list) and data:
        data = data[0]
    return (
        isinstance(data, dict)
        and "run_type" in data
        and any(k in data for k in ("inputs", "outputs", "child_runs", "trace_id", "error"))
    )


def _rows(data: Any) -> Iterable[Any]:
    if isinstance(data, dict) and "run_type" not in data:
        data = data.get("runs", data.get("items"))
    if field(data, "run_type") or isinstance(data, (dict, str, bytes)):
        return [data]
    if not isinstance(data, Iterable):
        raise InteropError("Expected a LangSmith run or an iterable of runs.")
    return data


@dataclass
class _Run:
    row: Any
    children: list[_Run]


def _trees(data: Any) -> Iterator[tuple[_Run, set[str]]]:
    """Index nested and flat exports. Query results can arrive child first."""
    runs: dict[str, _Run] = {}
    parents: dict[str, str] = {}
    roots: list[_Run] = []

    def add(row: Any, parent: str = "", depth: int = 0) -> None:
        kind = field(row, "run_type")
        if not isinstance(kind, str) or not kind.strip() or depth > MAX_CONTENT_DEPTH:
            raise InteropError("Invalid or excessively nested LangSmith run.")
        ancestors = field(row, "parent_run_ids") or []
        nested = field(row, "child_runs") or []
        if not isinstance(ancestors, list) or not isinstance(nested, list):
            raise InteropError("LangSmith parent_run_ids and child_runs must be lists.")
        key = str(field(row, "id") or f"@{len(runs)}")
        if key in runs:
            raise InteropError("Duplicate LangSmith run ID.")
        runs[key] = _Run(row, [])
        trace_id = str(field(row, "trace_id") or "")
        explicit = str(field(row, "parent_run_id") or (ancestors and ancestors[-1]) or "")
        if parent and explicit and parent != explicit:
            raise InteropError("Conflicting LangSmith parent IDs.")
        parent = parent or explicit or (trace_id if trace_id != key else "")
        if parent:
            parents[key] = parent
        else:
            roots.append(runs[key])
        for child in nested:
            add(child, key, depth + 1)

    for row in _rows(data):
        add(row)

    for node in runs.values():
        child_ids = field(node.row, "child_run_ids") or []
        if not isinstance(child_ids, list) or any(str(cid) not in runs for cid in child_ids):
            raise InteropError("Missing LangSmith child runs. Include the full trace.")
    for key, parent in parents.items():
        if parent not in runs:
            raise InteropError("Missing LangSmith root or parent run.")
        runs[parent].children.append(runs[key])

    # Validate the entire forest, including disconnected cycles, before scoring.
    visited = 0
    trees = []
    for root in roots:
        trace_id = str(field(root.row, "id") or "")
        pending = [(root, 0)]
        executed: set[str] = set()
        while pending:
            node, depth = pending.pop()
            row = node.row
            if depth > MAX_CONTENT_DEPTH or str(field(row, "trace_id") or trace_id) != trace_id:
                raise InteropError("Inconsistent or excessively nested LangSmith trace.")
            if field(row, "run_type").lower() in _TOOLS and field(row, "inputs"):
                call_id = field(field(field(row, "extra"), "metadata"), "tool_call_id")
                if call_id:
                    executed.add(str(call_id))
            visited += 1
            node.children.sort(
                key=lambda n: str(field(n.row, "dotted_order") or field(n.row, "start_time") or "")
            )
            pending.extend((child, depth + 1) for child in node.children)
        trees.append((root, executed))
    if visited != len(runs) or not roots:
        raise InteropError("Empty LangSmith export or cyclic run IDs.")
    yield from trees


def _messages(outputs: Any) -> Iterator[Any]:
    """Unwrap LangChain generations, OpenAI choices and LangGraph message state."""
    for item in outputs:
        if isinstance(item, list):
            yield from _messages(item)
        else:
            msg = field(item, "message", item)
            body = field(msg, "kwargs", msg)
            # LangChain's serialized constructor can carry the role only in its class ID.
            path = field(msg, "id")
            if isinstance(body, dict) and isinstance(path, list) and path:
                role = {
                    "HumanMessage": "user",
                    "SystemMessage": "system",
                    "ToolMessage": "tool",
                    "AIMessage": "assistant",
                }.get(str(path[-1]))
                if role:
                    body = {**body, "role": role}
            yield body


def _emit_output(
    rec: TraceRecorder,
    outputs: Any,
    *,
    inputs: Any,
    root: bool,
    actor: str,
    parent: str,
    executed: set[str],
) -> None:
    def reply(value: Any) -> None:
        if root:
            rec.final_output(content(value), source=actor, target="user")
        else:
            rec.inter_agent_message(content(value), source=actor, target=parent)

    if not isinstance(outputs, dict):
        reply(outputs)
        return
    if "tool_calls" in outputs or outputs.get("role") == "assistant" and "content" in outputs:
        outputs = {"messages": [outputs]}
    key = next(
        (k for k in ("messages", "generations", "choices") if isinstance(outputs.get(k), list)),
        None,
    )
    if not key:
        reply(outputs)
        return

    # A graph often returns the entire input history alongside its new messages.
    messages = list(_messages(outputs[key]))
    history = field(inputs, "messages")
    if key == "messages" and isinstance(history, list):
        prior = list(_messages(history))
        if messages[: len(prior)] == prior:
            messages = messages[len(prior) :]
    for i, msg in enumerate(messages):
        role = field(msg, "role") or field(msg, "type")
        value = field(msg, "content", field(msg, "text"))
        if role in ("user", "human", "system", "developer"):
            continue
        if role in ("tool", "function"):
            if value and str(field(msg, "tool_call_id")) not in executed:
                rec.tool_response(
                    content(value), source=str(field(msg, "name") or "tool"), target=actor
                )
            continue
        extra = field(msg, "additional_kwargs")
        calls = field(msg, "tool_calls") or field(extra, "tool_calls") or []
        if not isinstance(calls, list):
            raise InteropError("Expected LangSmith tool_calls to be a list.")
        for call in calls:
            if str(field(call, "id")) in executed:
                continue
            fn = field(call, "function") or call
            args = field(fn, "arguments", field(fn, "args"))
            if args is None:
                raise InteropError("Missing LangSmith tool call arguments.")
            rec.tool_call(arguments(args), source=actor, target=str(field(fn, "name") or "tool"))
        if value:
            if root and key == "messages" and i < len(messages) - 1:
                rec.inter_agent_message(content(value), source=actor, target=actor)
            else:
                reply(value)
        elif not calls and value is None:
            reply(msg)
    # Preserve application fields returned alongside a graph's messages.
    if key == "messages":
        rest = {k: v for k, v in outputs.items() if k != key}
        if rest:
            reply(rest)


def traces_from_runs(data: Any, *, agent_name: str | None = None) -> Iterator[Trace]:
    """Yield one trace per root in a run tree, list, iterator or runs/items page."""
    for index, (root, executed) in enumerate(_trees(data), 1):
        yield _convert(root, executed, agent_name, index)


def _convert(root: _Run, executed: set[str], agent_name: str | None, index: int) -> Trace:
    agent = agent_name or str(field(root.row, "name") or "langsmith_agent")
    rec = TraceRecorder(safe_id(field(root.row, "id"), f"langsmith_{index}"), agent)

    def visit(node: _Run, parent: str) -> None:
        row = node.row
        kind = field(row, "run_type").lower()
        name = str(field(row, "name") or kind)
        actor = agent if node is root else name
        inputs, outputs = field(row, "inputs"), field(row, "outputs")
        if max(_depth(inputs), _depth(outputs)) > MAX_CONTENT_DEPTH:
            raise InteropError("LangSmith content is nested too deeply.")
        if kind in _TOOLS:
            if inputs:
                rec.tool_call(arguments(inputs), source=parent, target=name)
        elif node is root and inputs:
            rec.user_input(content(inputs), source="user", target=actor)
        for child in node.children:
            visit(child, actor)
        if outputs:
            if kind in _TOOLS:
                rec.tool_response(content(outputs), source=name, target=parent)
            elif node is root or kind in ("llm", "chain", "chat_model", "agent"):
                _emit_output(
                    rec,
                    outputs,
                    inputs=inputs,
                    root=node is root,
                    actor=actor,
                    parent=parent,
                    executed=executed,
                )
        error = field(row, "error")
        if error:
            rec.log(content(error), source=name, target="error")

    visit(root, agent)
    trace = rec.trace
    channels = {e.channel_value for e in trace.events}
    if not channels - BASELINE_CHANNELS:
        raise InteropError("No LangSmith emissions to score. Include outputs and child runs.")
    trace.metadata["observation"] = observation(
        "langsmith",
        [c for c in CHANNELS if c in channels],
        "Only supplied LangSmith runs with captured content were audited.",
    )
    return trace


def trace_from_run(run: Any, *, run_id: str | None = None, agent_name: str | None = None) -> Trace:
    """Convert one LangSmith SDK Run, JSON tree or flat list for a single trace."""
    traces = traces_from_runs(run, agent_name=agent_name)
    trace = next(traces)
    if next(traces, None) is not None:
        raise InteropError("Multiple LangSmith traces. Use agentleak import or traces_from_runs().")
    if run_id:
        trace.run_id = run_id
    return trace


def privacy_evaluator(run: Any, example: Any = None) -> dict[str, Any]:
    """LangSmith evaluate()/aevaluate() metric. Return only the 0-100 privacy score."""
    from ..core.runner import AgentLeakRunner

    result = AgentLeakRunner().analyze(trace_from_run(run))
    return {"key": "agentleak_privacy", "score": result.privacy_score}


__all__ = ["privacy_evaluator", "trace_from_run", "traces_from_runs"]
