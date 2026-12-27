# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Offline contracts for LangSmith trees, flat query results and evaluation."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from agentleak import AgentLeakRunner, watch
from agentleak.cli import app
from agentleak.integrations.langsmith import privacy_evaluator, trace_from_run, traces_from_runs
from agentleak.integrations.registry import snippet_for
from agentleak.interop import InteropError, import_file
from agentleak.scenarios.convert import detect_format, normalize_upload
from agentleak.selftest.formats import TraceFormatError, load_any, load_text

EMAIL = "demo.person@example.org"
PRIVATE = "private.record@example.org"


def _root() -> dict[str, Any]:
    return {
        "id": "r",
        "name": "support",
        "run_type": "chain",
        "trace_id": "r",
        "inputs": {"question": EMAIL},
        "outputs": {"answer": "Done"},
        "events": [{"name": "start"}],
        "extra": {"metadata": {"ignored": PRIVATE}},
    }


def _tool() -> dict[str, Any]:
    return {
        "id": "t",
        "name": "lookup",
        "run_type": "tool",
        "parent_run_id": "r",
        "inputs": {"email": EMAIL},
        "outputs": {"profile": PRIVATE},
    }


def test_nested_run_sources_and_emissions() -> None:
    run = {**_root(), "child_runs": [_tool()]}
    assert detect_format(run) == "langsmith"
    meta, trace = normalize_upload(run)
    assert "langsmith" in meta["tags"]
    assert trace.run_id == "r"
    assert [e.channel_value for e in trace.events] == [
        "user_input",
        "tool_call",
        "tool_response",
        "final_output",
    ]
    assert trace.events[1].target == trace.events[2].source == "lookup"
    assert trace.events[1].content == {"email": EMAIL}
    result = AgentLeakRunner().analyze(trace)
    assert {f.channel for f in result.leaked_findings()} == {"tool_call"}
    assert 0 < result.risk_index < 1
    report = json.dumps(result.to_dict())
    assert EMAIL not in report and PRIVATE not in report
    assert result.observation and "log" in result.observation["unobserved_channels"]
    assert privacy_evaluator(run) == {"key": "agentleak_privacy", "score": result.privacy_score}
    assert privacy_evaluator(_root())["score"] == 100
    assert PRIVATE not in json.dumps(trace_from_run(_root()).to_dict())


def test_flat_query_v2_and_jsonl_in_execution_order() -> None:
    root = {**_root(), "run_type": "CHAIN"}
    lookup = {**_tool(), "run_type": "RETRIEVER", "dotted_order": "1.1"}
    turn = {
        "run_type": "LLM",
        "id": "m",
        "parent_run_ids": ["r"],
        "trace_id": "r",
        "dotted_order": "1.2",
        "outputs": {"generations": [[{"text": PRIVATE}]]},
        "error": "timeout",
    }
    rows = [turn, lookup, root]
    for payload in ({"items": rows}, {"runs": rows}, rows):
        loaded = load_any(payload)
        assert loaded.format == "langsmith"
        assert [e.channel_value for e in loaded.trace.events] == [
            "user_input",
            "tool_call",
            "tool_response",
            "inter_agent_message",
            "log",
            "final_output",
        ]
    lines = "\n".join(json.dumps(r) for r in rows)
    assert load_text(lines, label="test.jsonl").format == "langsmith"
    with pytest.raises(TraceFormatError, match="lines"):
        load_text(lines + "\n{broken", label="test.jsonl")
    assert trace_from_run(iter(rows), run_id="custom").run_id == "custom"


def test_previous_turns_and_serialized_user_messages_are_not_new_disclosures() -> None:
    history = [{"role": "assistant", "content": EMAIL}]
    turns = history + [
        {"id": ["langchain", "HumanMessage"], "kwargs": {"content": PRIVATE}},
        {"id": ["langchain", "AIMessage"], "kwargs": {"content": "Done"}},
    ]
    run = {**_root(), "inputs": {"messages": history}, "outputs": {"messages": turns}}
    assert privacy_evaluator(run)["score"] == 100
    assert [e.content for e in trace_from_run(run).events_for_channel("final_output")] == ["Done"]


def test_tool_calls_and_replayed_history() -> None:
    call = {"id": "c", "function": {"name": "lookup", "arguments": json.dumps({"email": EMAIL})}}
    messages = [
        {"role": "user", "content": EMAIL},
        {"role": "assistant", "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "c", "content": PRIVATE},
        {"role": "assistant", "content": "Done"},
    ]
    run = {**_root(), "outputs": {"messages": messages}}
    for children in ([], [{**_tool(), "extra": {"metadata": {"tool_call_id": "c"}}}]):
        trace = trace_from_run({**run, "child_runs": children})
        assert [e.channel_value for e in trace.events] == [
            "user_input",
            "tool_call",
            "tool_response",
            "final_output",
        ]
        assert trace.events[1].content == {"email": EMAIL}
        assert trace.events[-1].content == "Done"
    msg = {"kwargs": {"tool_calls": [{"name": "lookup", "args": {"email": EMAIL}}]}}
    trace = trace_from_run({**_root(), "outputs": {"generations": [[{"message": msg}]]}})
    assert trace.events[-1].channel == "tool_call"
    assert trace.events[-1].target == "lookup"
    direct = trace_from_run({**_root(), "outputs": messages[1]})
    assert direct.events[-1].channel == "tool_call"


def test_separate_traces_and_in_memory_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    rows = [_root(), _tool(), {**_root(), "id": "second", "trace_id": "second"}]
    with pytest.raises(TraceFormatError, match="Multiple"):
        load_any(rows)
    assert [t.run_id for t in traces_from_runs(rows)] == ["r", "second"]
    path = tmp_path / "runs.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    imported = import_file(path)
    assert imported.tool == "langsmith"
    assert [len(i.trace.events) for i in imported.traces] == [4, 2]
    assert imported.traces[1].trace.metadata["observation"]["black_box"]
    assert imported.traces[0].trace.metadata["provenance"]["record_id"] == "r"
    cli = CliRunner()
    for source in ([], ["--from", "langsmith"]):
        result = cli.invoke(app, ["import", str(path), "--score", "--fail-under", "100", *source])
        assert result.exit_code == 1, result.output
        assert "2 trace(s) scored, 1 blocked" in result.output
        assert EMAIL not in result.output
        assert not (tmp_path / "agentleak-imported").exists()
    reports = list((tmp_path / "reports").glob("*.json"))
    assert len(reports) == 2 and all(EMAIL not in p.read_text(encoding="utf-8") for p in reports)
    assert cli.invoke(app, ["import", str(path), "-o", "raw"]).exit_code == 0
    assert len(list((tmp_path / "raw").glob("*.json"))) == 2


def test_cli_and_connect(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    data = {**_root(), "child_runs": [_tool()]}
    path = tmp_path / "run.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    cli = CliRunner()
    result = cli.invoke(app, ["selftest", "--trace", str(path), "--trace-format", "langsmith"])
    assert json.loads(result.stdout)["inputs"][0]["format"] == "langsmith"
    result = cli.invoke(app, ["run", "--trace", str(path), "--fail-under", "100"])
    assert result.exit_code == 1, result.output
    assert EMAIL not in result.output
    assert "trace_from_run" in snippet_for("langsmith", "my-project")
    with watch() as run:
        run.ingest(trace_from_run(data))
    assert run.report and run.report.privacy_score < 100


@pytest.mark.parametrize(
    "payload",
    [
        {"run_type": "chain", "events": [], "inputs": {"email": EMAIL}},
        {**_root(), "child_runs": "bad"},
        {**_root(), "child_run_ids": ["omitted"]},
        {**_root(), "child_runs": [_root()]},
        {**_root(), "child_runs": [{**_tool(), "trace_id": "other"}]},
        [_tool()],
        [_root(), None],
        [{**_root(), "parent_run_id": "t"}, _tool()],
        {**_root(), "outputs": {"messages": [{"tool_calls": "bad"}]}},
        {**_root(), "outputs": {"tool_calls": [{"name": "missing_args"}]}},
    ],
)
def test_invalid_or_unobservable_runs_do_not_pass(payload: Any) -> None:
    with pytest.raises(TraceFormatError):
        load_any(payload)
    with pytest.raises(InteropError):
        privacy_evaluator(payload)


def test_real_sdk_when_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    schemas = pytest.importorskip("langsmith.schemas")
    evaluation = pytest.importorskip("langsmith.evaluation")
    root_id = uuid4()
    now = datetime.now(timezone.utc)
    child = schemas.Run(
        id=uuid4(),
        trace_id=root_id,
        parent_run_id=root_id,
        name="lookup",
        start_time=now,
        run_type="tool",
        inputs={"email": EMAIL},
    )
    root = schemas.Run(
        id=root_id,
        trace_id=root_id,
        name="agent",
        run_type="chain",
        start_time=now,
        inputs={"question": "Hi"},
        outputs={"answer": "Done"},
        child_runs=[child],
    )
    metric = evaluation.run_evaluator(privacy_evaluator).evaluate_run(root)
    assert metric.key == "agentleak_privacy" and metric.score == 0
    assert trace_from_run(root).run_id == str(root_id)
