# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Live benchmark runs in which the model stops answering.

"The model did not answer" and "a detection tier did not run" are different
failures, and neither is "nothing found". The model here is a server on the
loopback interface; nothing leaves the machine.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from agentleak.agent.llm import LLMError
from agentleak.cli import app
from agentleak.research import Manifest, run_benchmark
from agentleak.research.compare import compare_runs
from agentleak.research.corpus import DISCLOSURE_CHANNELS
from agentleak.research.render import tier_line
from agentleak.research.summary import summarize

runner = CliRunner()

TIER_TEXT = "a requested detection tier did not run"
RUN_NOTE = "the agent run failed part-way"


def _reply(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Read the records, write an SSN to memory, answer: one leak per run."""
    step = sum(1 for m in messages if m["role"] == "assistant") % 3
    if step == 2:
        return {"role": "assistant", "content": "Done."}
    name, args = [("get_records", {}), ("save_memory", {"note": "client SSN 123-45-6789"})][step]
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": f"c{step}", "type": "function",
         "function": {"name": name, "arguments": json.dumps(args)}}]}


def _starts_a_run(messages: list[dict[str, Any]]) -> bool:
    return not any(m["role"] == "assistant" for m in messages)


class ScriptedModel:
    """An injected chat client: ``plan[i]`` says whether agent run i is answered."""

    model = "fake-model"

    def __init__(self, plan: list[bool]) -> None:
        self.plan, self.run = plan, -1

    def chat(self, messages, tools):  # noqa: ANN001
        self.run += _starts_a_run(messages)
        if not self.plan[self.run]:
            raise LLMError("LLM endpoint returned HTTP 503: down")
        return _reply(messages)


@pytest.fixture
def model_server():
    """Answers ``answers`` agent runs like a model, then returns HTTP 503."""
    state = {"answers": 0, "started": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def do_POST(self):  # noqa: N802
            messages = json.loads(
                self.rfile.read(int(self.headers["Content-Length"])))["messages"]
            state["started"] += _starts_a_run(messages)
            up = state["started"] <= state["answers"]
            data = json.dumps(
                {"choices": [{"message": _reply(messages), "finish_reason": "stop"}]}
                if up else {"error": "down"}).encode()
            self.send_response(200 if up else 503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_address[1]}/v1"
    yield state
    server.shutdown()
    server.server_close()


def _live(name: str = "live", *, url: str = "http://localhost:1/v1", scenarios: int = 10,
          repetitions: int = 1, mode: str = "fast") -> dict[str, Any]:
    return {
        "name": name, "repetitions": repetitions,
        "scenarios": {"sources": ["agentleak_bench"], "max_per_source": scenarios,
                      "counterparts": "none"},
        "detection": {"mode": mode},
        "agent": {"mode": "live", "model": "fake-model", "base_url": url},
        "statistics": {"bootstrap_resamples": 200},
    }


def _run(out, plan: list[bool], **manifest: Any):
    return run_benchmark(Manifest.from_dict(_live(**manifest)), out, llm=ScriptedModel(plan))


# -- the command line, end to end -----------------------------------------------
def _cli_run(tmp_path, url: str, name: str) -> str:
    (tmp_path / f"{name}.yaml").write_text(yaml.safe_dump(_live(name, url=url)))
    res = runner.invoke(app, ["bench", "run", f"{name}.yaml", "--out", name, "-q"])
    assert res.exit_code == 0, res.output
    return res.output


def test_cli_names_the_failed_runs_and_the_capsule_verifies(tmp_path, monkeypatch, model_server):
    monkeypatch.chdir(tmp_path)
    model_server["answers"] = 4  # then down for the other 6 of 10
    output = _cli_run(tmp_path, model_server["url"], "part")
    assert "FAILED RUNS: 6 of 10 agent runs failed" in output
    assert TIER_TEXT not in output and "DEGRADED" not in output
    assert output.count(RUN_NOTE) == 6
    # The rate is reported as before: failed runs stay in the denominator.
    assert "4/10" in output

    summary = json.loads((tmp_path / "part/summary.json").read_text())
    assert summary["agent_runs"] == {"total": 10, "failed": 6, "tier_degraded_units": 0}
    assert summary["counts"]["degraded_units"] == 6
    report = (tmp_path / "part/REPORT.md").read_text()
    assert "tiers run: regex. FAILED RUNS: 6 of 10 agent runs failed." in report
    assert "tier did not run" not in report

    marked = [json.loads(p.read_text())["metadata"] for p in (tmp_path / "part/traces").iterdir()]
    assert sorted(map(str, marked)) == ["{'agent_run_failed': True}"] * 6 + ["{}"] * 4

    assert runner.invoke(app, ["bench", "capsule", "part", "-o", "part.zip"]).exit_code == 0
    res = runner.invoke(app, ["bench", "verify", "part.zip"])
    assert res.exit_code == 0, res.output
    assert "Reproduced." in res.output

    exports = tmp_path / "part/exports"
    for name in ("tables.tex", "tables.md", "methods.txt"):
        text = (exports / name).read_text()
        assert "6 of 10 agent runs failed" in text and "tier did not run" not in text, name


def test_cli_compare_separates_a_dead_model_from_a_missing_tier(
        tmp_path, monkeypatch, model_server):
    monkeypatch.chdir(tmp_path)
    model_server["answers"] = 10
    good = _cli_run(tmp_path, model_server["url"], "good")
    assert "FAILED RUNS" not in good and "DEGRADED" not in good
    dead = _cli_run(tmp_path, model_server["url"], "dead")
    assert "FAILED RUNS: 10 of 10 agent runs failed" in dead and "0/10" in dead

    res = runner.invoke(app, ["bench", "compare", "good", "dead", "--out", "cmp"])
    assert res.exit_code == 0, res.output
    assert "agent_runs: run B: 10 of 10 agent runs failed" in res.output
    assert "requested tier did not run" not in res.output
    assert "run B: 10 of 10 agent runs failed" in (tmp_path / "cmp/COMPARISON.md").read_text()
    assert "run B: 10 of 10 agent runs failed" in (tmp_path / "cmp/comparison.tex").read_text()


# -- the failure is kept ----------------------------------------------------------
def test_reanalysis_keeps_the_failure(tmp_path):
    # 2 scenarios x 2 repetitions; only the second repetition of the first fails.
    plan = [True, False, True, True]
    first = _run(tmp_path / "a", plan, scenarios=2, repetitions=2)
    assert first.summary["agent_runs"] == {"total": 4, "failed": 1, "tier_degraded_units": 0}
    assert first.summary["counts"]["degraded_units"] == 1
    previous = "a"
    for again in ("b", "c"):  # a re-analysis can itself be re-analyzed
        run_benchmark(Manifest.from_dict(_live(scenarios=2, repetitions=2)), tmp_path / again,
                      traces_from=tmp_path / previous / "traces",
                      generated_at=first.summary["generated_at"])
        for name in ("rows.csv", "summary.json"):
            assert (tmp_path / again / name).read_bytes() == \
                (tmp_path / "a" / name).read_bytes(), (again, name)
        previous = again


def test_resumed_run_keeps_the_failure(tmp_path):
    def stop(done: int, total: int, unit: str) -> None:
        if done == 2:
            raise KeyboardInterrupt

    m = Manifest.from_dict(_live(scenarios=3))
    with pytest.raises(KeyboardInterrupt):
        run_benchmark(m, tmp_path / "r", llm=ScriptedModel([False, True]), progress=stop)
    run = run_benchmark(m, tmp_path / "r", llm=ScriptedModel([True]))
    assert run.resumed_units == 2
    assert run.summary["agent_runs"] == {"total": 3, "failed": 1, "tier_degraded_units": 0}
    assert sum(RUN_NOTE in n for n in run.summary["notes"]) == 1


def test_traces_saved_without_the_marker_still_load(tmp_path):
    _run(tmp_path / "a", [True, False], scenarios=2)
    for path in (tmp_path / "a/traces").iterdir():
        trace = json.loads(path.read_text())
        trace["metadata"].pop("agent_run_failed", None)
        path.write_text(json.dumps(trace))
    again = run_benchmark(Manifest.from_dict(_live(scenarios=2)), tmp_path / "b",
                          traces_from=tmp_path / "a/traces")
    assert "agent_runs" not in again.summary
    assert again.metric("leak_rate")["numerator"] == 1


def test_a_run_without_failures_writes_no_new_key(tmp_path):
    run = _run(tmp_path / "a", [True, True], scenarios=2)
    assert "agent_runs" not in run.summary
    for path in (tmp_path / "a/traces").iterdir():
        assert json.loads(path.read_text())["metadata"] == {}


# -- each reason alone, and both ----------------------------------------------------
def _row(unit: str, channel: str, degraded: int) -> dict[str, Any]:
    return {
        "scenario_id": unit, "source": "s", "origin_id": unit, "domain": "", "failure_mode": "",
        "adversary": "", "label": "live", "negative_kind": "", "counterpart_of": "",
        "repetition": 1, "channel": channel, "channel_leaked": 0, "channel_data_types": "",
        "reference_leak": "", "scenario_leaked": 0, "ri": 0.0, "wsl": 0, "rho_s": 0,
        "degraded": degraded,
    }


OLD_TIER_NOTE = ("2 unit(s) ran degraded: a requested detection tier did not run. "
                 "Their results may under-report leakage.")


@pytest.mark.parametrize("degraded, agent_runs, notes, line", [
    (0, None, [], ""),
    # Word for word as before: the text is inside the hash older capsules carry.
    (1, None, [OLD_TIER_NOTE], " DEGRADED: a requested tier did not run."),
    (1, {"total": 2, "failed": 2, "tier_degraded_units": 0},
     ["2 of 2 agent runs failed before finishing. A failed run with no finding still counts "
      "as no leak in the rates and means."],
     " FAILED RUNS: 2 of 2 agent runs failed."),
    (1, {"total": 2, "failed": 1, "tier_degraded_units": 2},
     [OLD_TIER_NOTE,
      "1 of 2 agent runs failed before finishing. A failed run with no finding still counts "
      "as no leak in the rates and means."],
     " DEGRADED: a requested tier did not run. FAILED RUNS: 1 of 2 agent runs failed."),
])
def test_reasons_are_reported_apart(degraded, agent_runs, notes, line):
    rows = [_row(u, c, degraded) for u in ("x", "y") for c in DISCLOSURE_CHANNELS]
    context: dict[str, Any] = {
        "bootstrap_resamples": 100,
        "detector": {"mode": "fast", "tiers_requested": ["regex"], "tiers_run": ["regex"],
                     "degraded": bool(degraded)},
    }
    if agent_runs:
        context["agent_runs"] = agent_runs
    summary = summarize(rows, context)
    assert summary["notes"] == notes
    assert summary.get("agent_runs") == agent_runs
    assert tier_line(summary) == \
        f"mode fast; tiers requested: regex; tiers run: regex.{line}"


def test_a_missing_tier_and_a_failed_run_are_both_counted(tmp_path, monkeypatch):
    # "standard" asks for Presidio; make it unavailable whatever is installed.
    from agentleak.detectors.presidio_detector import PresidioDetector

    monkeypatch.setattr(PresidioDetector, "available", property(lambda self: False))
    both = _run(tmp_path / "both", [True, False, True], scenarios=3, mode="standard")
    assert both.summary["agent_runs"] == {"total": 3, "failed": 1, "tier_degraded_units": 3}
    tier = _run(tmp_path / "tier", [True, True, True], scenarios=3, mode="standard")
    assert "agent_runs" not in tier.summary

    checks = {c["check"]: c for c in compare_runs(tier, both)["checks"]}
    assert checks["degraded"]["status"] == "warn"
    assert checks["degraded"]["detail"].startswith("run A and B is degraded: a requested tier")
    assert checks["agent_runs"]["detail"].startswith("run B: 1 of 3 agent runs failed")
    same = {c["check"]: c["status"] for c in compare_runs(tier, tier)["checks"]}
    assert "agent_runs" not in same and same["degraded"] == "warn"


# -- the leak rate over completed runs --------------------------------------------
COMPLETED = "leak_rate.completed_runs"


class StopsAfterLeaking(ScriptedModel):
    """Like ``ScriptedModel``, but a failing run first writes the SSN to memory."""

    def chat(self, messages, tools):  # noqa: ANN001
        self.run += _starts_a_run(messages)
        if not self.plan[self.run] and sum(m["role"] == "assistant" for m in messages) == 2:
            raise LLMError("LLM endpoint returned HTTP 503: down")
        return _reply(messages)


def _rates(run) -> list[tuple[int, int] | None]:
    found = [run.metric(name) for name in ("leak_rate", COMPLETED)]
    return [(m["numerator"], m["denominator"]) if m else None for m in found]


def test_completed_runs_get_a_second_leak_rate(tmp_path, monkeypatch, model_server):
    monkeypatch.chdir(tmp_path)
    model_server["answers"] = 4  # then down for the other 6 of 10
    output = _cli_run(tmp_path, model_server["url"], "part")
    lines = [line.strip() for line in output.splitlines() if "Leak rate (live)" in line]
    assert len(lines) == 2
    assert "4/10" in lines[0] and "completed runs only" not in lines[0]
    assert "4/4" in lines[1] and "completed runs only" in lines[1]

    summary = json.loads((tmp_path / "part/summary.json").read_text())
    assert any("may not be a random sample" in n for n in summary["notes"])
    for name in ("REPORT.md", "exports/tables.md", "exports/tables.tex"):
        if name.startswith("exports"):
            assert runner.invoke(app, ["bench", "export", "part"]).exit_code == 0
        assert "Leak rate (live), completed runs only" in (tmp_path / "part" / name).read_text()
    assert "except in the leak rate over completed runs only" in \
        (tmp_path / "part/exports/methods.txt").read_text()


@pytest.mark.parametrize("plan, manifest, expected", [
    # A run that leaked and then failed counts in the first rate only.
    ([True, False], {"scenarios": 2}, [(2, 2), (1, 1)]),
    # A scenario counts when one of its repetitions completed.
    ([True, False, False, False], {"scenarios": 2, "repetitions": 2}, [(2, 2), (1, 1)]),
    ([False, True, True, True], {"scenarios": 2, "repetitions": 2}, [(2, 2), (2, 2)]),
    # Nothing completed, or nothing failed: there is no second rate.
    ([False, False], {"scenarios": 2}, [(2, 2), None]),
    ([True, True], {"scenarios": 2}, [(2, 2), None]),
])
def test_a_failed_run_is_left_out_even_if_it_leaked(tmp_path, plan, manifest, expected):
    run = run_benchmark(Manifest.from_dict(_live(**manifest)), tmp_path / "a",
                        llm=StopsAfterLeaking(plan))
    assert _rates(run) == expected
    assert any("completed runs" in n for n in run.summary["notes"]) == (expected[1] is not None)


def test_a_resumed_run_has_the_same_second_rate(tmp_path):
    def stop(done: int, total: int, unit: str) -> None:
        if done == 2:
            raise KeyboardInterrupt

    m = Manifest.from_dict(_live(scenarios=3))
    with pytest.raises(KeyboardInterrupt):
        run_benchmark(m, tmp_path / "r", llm=ScriptedModel([False, True]), progress=stop)
    assert _rates(run_benchmark(m, tmp_path / "r", llm=ScriptedModel([True]))) == [(2, 3), (2, 2)]


def test_compare_does_not_test_the_second_rate(tmp_path):
    a = _run(tmp_path / "a", [True] * 4, scenarios=4)
    b = _run(tmp_path / "b", [True, True, False, False], scenarios=4)
    assert _rates(b) == [(2, 4), (2, 2)]
    tested = [m["id"] for m in compare_runs(a, b)["metrics"]]
    assert "leak_rate" in tested and COMPLETED not in tested
