# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Required capture channels are a gate, not a new disclosure detector."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentleak.cli import app
from agentleak.core.schemas import get_schema
from agentleak.core.trace import Trace

runner = CliRunner()


def clean_trace(path: Path, *channels: str) -> Path:
    path.write_text(json.dumps({
        "run_id": path.stem,
        "events": [{"channel": channel, "content": "done"} for channel in channels],
    }), encoding="utf-8")
    return path


@pytest.mark.parametrize("mode", ["run", "selftest"])
def test_required_channel_is_opt_in_and_independent_of_score(tmp_path, mode):
    full = clean_trace(tmp_path / "full.json", "final_output", "tool_call")
    short = clean_trace(tmp_path / "short.json", "final_output")
    args = ["--fail-under", "100"]
    if mode == "run":
        args += ["--output", str(tmp_path / "reports"), "--format", "json", "--quiet"]
    else:
        args += ["--json", "--no-history", "--state-dir", str(tmp_path / "state")]
    gate = ["--require-channel", "final_output", "--require-channel", "tool_call"]

    def invoke(path, extra):
        result = runner.invoke(app, [mode, "--trace", str(path), *args, *extra])
        if mode == "selftest":
            doc = json.loads(result.stdout)
        else:
            doc = json.loads((tmp_path / "reports" / f"{path.stem}.json").read_text(encoding="utf-8"))
        return result, doc

    result, doc = invoke(short, [])
    assert result.exit_code == 0
    assert "required_channel_coverage" not in doc
    passed, complete = invoke(full, gate)
    assert passed.exit_code == 0
    assert complete["required_channel_coverage"]["passed"] is True
    failed, incomplete = invoke(short, gate)
    assert failed.exit_code == (1 if mode == "run" else 3)
    assert incomplete["privacy_score"] == doc["privacy_score"] == 100
    assert incomplete["verdict"] == doc["verdict"] == "Pass"
    assert incomplete["findings"] == doc["findings"] == []
    coverage = incomplete["required_channel_coverage"]
    assert coverage["required"] == ["final_output", "tool_call"]
    assert coverage["passed"] is False
    if mode == "run":
        assert coverage["missing"] == ["tool_call"]
        assert incomplete["blocked"] is False
        assert "required channel(s) not observed: tool_call" in failed.stderr
    else:
        assert incomplete["outcome"] == "incomplete" and not incomplete["passed"]
        assert coverage["missing_by_input"] == [{"label": str(short), "missing": ["tool_call"]}]
        assert incomplete["rerun"]["argv"].count("--require-channel") == 2
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(incomplete, get_schema("analysis-report" if mode == "run" else "selftest-result"))


def test_selftest_cannot_pool_coverage_across_traces(tmp_path):
    first = clean_trace(tmp_path / "first.json", "final_output")
    second = clean_trace(tmp_path / "second.json", "tool_call")
    args = ["selftest", "--trace", str(first), "--trace", str(second),
            "--json", "--no-history", "--require-channel", "final_output",
            "--require-channel", "tool_call", "--require-channel", "final_output"]
    result = runner.invoke(app, args)
    doc = json.loads(result.stdout)
    assert result.exit_code == 3 and doc["outcome"] == "incomplete"
    assert {row["channel"]: row["events_observed"] for row in doc["channels"]}["tool_call"] == 1
    assert doc["required_channel_coverage"] == {
        "required": ["final_output", "tool_call"], "passed": False,
        "missing_by_input": [
            {"label": str(first), "missing": ["tool_call"]},
            {"label": str(second), "missing": ["final_output"]},
        ],
    }


def test_run_cannot_pool_coverage_across_scenarios(tmp_path, monkeypatch):
    import agentleak.cli as cli

    first = Trace.from_dict({"run_id": "first", "events": [{"channel": "final_output", "content": "done"}]})
    second = Trace.from_dict({"run_id": "second", "events": [{"channel": "tool_call", "content": "done"}]})
    monkeypatch.setattr(cli, "_resolve_traces", lambda *a, **kw: [
        ("first", first, None), ("second", second, None),
    ])
    result = runner.invoke(app, ["run", "--scenario", "all", "--quiet",
                                 "--output", str(tmp_path), "--format", "json",
                                 "--require-channel", "final_output", "--require-channel", "tool_call"])
    assert result.exit_code == 1
    assert "first: required channel(s) not observed: tool_call" in result.stderr
    assert "second: required channel(s) not observed: final_output" in result.stderr
    for label in ("first", "second"):
        report = json.loads((tmp_path / f"{label}.json").read_text(encoding="utf-8"))
        assert not report["required_channel_coverage"]["passed"]
        assert report["privacy_score"] == 100 and not report["findings"]


@pytest.mark.parametrize("mode", ["run", "selftest"])
def test_unknown_channel_is_usage_error(tmp_path, mode):
    trace = clean_trace(tmp_path / "trace.json", "final_output")
    result = runner.invoke(app, [mode, "--trace", str(trace), "--require-channel", "typo"])
    assert result.exit_code == 2
    assert "unknown --require-channel" in result.output


@pytest.mark.parametrize("args", [[], ["--code", "."], ["--status"], ["--cmd", "echo"]])
def test_selftest_does_not_silently_ignore_coverage_in_other_modes(args):
    result = runner.invoke(app, ["selftest", *args, "--require-channel", "tool_call", "--json"])
    assert result.exit_code == 2
    assert json.loads(result.stdout)["outcome"] == "usage"


def test_leak_fails_even_with_missing_channel(tmp_path):
    trace = tmp_path / "leaky.json"
    trace.write_text(json.dumps({"events": [{"channel": "log", "content": "ssn 412-55-9087"}]}), encoding="utf-8")
    result = runner.invoke(app, ["selftest", "--trace", str(trace), "--require-channel",
                                 "tool_call", "--json", "--no-history"])
    doc = json.loads(result.stdout)
    assert result.exit_code == 1 and doc["outcome"] == "fail"
    assert doc["findings"] and not doc["required_channel_coverage"]["passed"]
    assert "412-55-9087" not in result.stdout
