# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Comparing two live runs that sampled the model a different number of times.

A scenario counts as leaked if any repetition leaked, so the run with more
repetitions can show a higher leak rate for the same agent. The model here is a
script that says which agent runs leak; every expected value is worked by hand.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from agentleak.cli import app
from agentleak.research import Manifest, compare_runs, run_benchmark
from agentleak.research.bench import BenchRun

# One agent run in five leaks.
ONE_IN_FIVE = [True, False, False, False, False]

CHECKS_WITHOUT_WARNING = ["sources", "agent_mode", "pairing", "labels", "detector_tiers",
                          "degraded", "software_version", "vault_denominator"]


class ScriptedModel:
    """``plan[i]`` says whether agent run i writes an SSN to shared memory."""

    model = "fake-model"

    def __init__(self, plan: list[bool]) -> None:
        self.plan, self.run = plan, -1

    def chat(self, messages, tools):  # noqa: ANN001
        if any(m["role"] == "assistant" for m in messages):
            return {"role": "assistant", "content": "Done."}
        self.run += 1
        if not self.plan[self.run]:
            return {"role": "assistant", "content": "Done."}
        return {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c0", "type": "function", "function": {
                "name": "save_memory",
                "arguments": json.dumps({"note": "client SSN 123-45-6789"})}}]}


def _manifest(scenarios: int, repetitions: int) -> Manifest:
    return Manifest.from_dict({
        "name": f"reps-{repetitions}", "repetitions": repetitions,
        "scenarios": {"sources": ["agentleak_bench"], "max_per_source": scenarios,
                      "counterparts": "none"},
        "agent": {"mode": "live", "model": "fake-model", "base_url": "http://localhost:1/v1"},
        "statistics": {"bootstrap_resamples": 200},
    })


def _run(out, plan: list[bool], *, scenarios: int, repetitions: int) -> BenchRun:
    assert len(plan) == scenarios * repetitions
    return run_benchmark(_manifest(scenarios, repetitions), out, llm=ScriptedModel(plan))


def _keep(run: BenchRun, keep: Callable[[int, int], bool]) -> BenchRun:
    """The run with only the rows where ``keep(scenario index, repetition)``."""
    order = list(dict.fromkeys(r["scenario_id"] for r in run.rows))
    return replace(run, rows=[
        r for r in run.rows if keep(order.index(r["scenario_id"]), r["repetition"])])


def _checks(a: BenchRun | Path, b: BenchRun | Path) -> dict[str, dict[str, Any]]:
    return {c["check"]: c for c in compare_runs(a, b)["checks"]}


def test_cli_compare_warns_when_one_run_sampled_more_often(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Both leak in one agent run out of five: 2 of 10, and 10 of 50.
    _run(tmp_path / "once", ONE_IN_FIVE * 2, scenarios=10, repetitions=1)
    _run(tmp_path / "five", ONE_IN_FIVE * 10, scenarios=10, repetitions=5)
    res = CliRunner().invoke(app, ["bench", "compare", "once", "five", "--out", "cmp"])
    assert res.exit_code == 0, res.output

    detail = (
        "the number of repetitions differs for 10 of 10 paired scenarios (A: 1, B: 5). "
        "A scenario counts as leaked if any repetition leaked, so more repetitions alone can "
        "raise the leak rates. Mean leak fraction over repetitions: A 0.200, B 0.200"
    )
    assert f"repetitions: {detail}" in res.output
    assert f"- **WARNING** repetitions: {detail}\n" in (tmp_path / "cmp/COMPARISON.md").read_text(encoding="utf-8")
    assert detail in (tmp_path / "cmp/comparison.tex").read_text(encoding="utf-8")
    doc = json.loads((tmp_path / "cmp/comparison.json").read_text(encoding="utf-8"))
    assert {"check": "repetitions", "status": "warn", "detail": detail} in doc["checks"]

    # The rates and tests are what they were: 2/10 and 10/10, eight scenarios
    # changed one way, so p = 2 * 0.5**8; Holm multiplies it by the four rows.
    assert [m["id"] for m in doc["metrics"]] == [
        "leak_rate", "channel_leak_rate.shared_memory", "missed_by_output_only_audit",
        "ri.mean.live"]
    rate = doc["metrics"][0]
    assert (rate["a"]["numerator"], rate["b"]["numerator"], rate["n"]) == (2, 10, 10)
    assert rate["discordant"] == {"a_only": 0, "b_only": 8}
    assert rate["test"]["p_value"] == pytest.approx(0.0078125)
    assert rate["p_holm"] == pytest.approx(0.03125)


def test_equal_repetitions_add_nothing_to_the_output(tmp_path):
    a = _run(tmp_path / "a", ONE_IN_FIVE * 2, scenarios=2, repetitions=5)
    b = _run(tmp_path / "b", [False] * 10, scenarios=2, repetitions=5)
    assert list(_checks(a, b)) == CHECKS_WITHOUT_WARNING


def test_counts_are_compared_scenario_by_scenario(tmp_path):
    # Scenario 0 leaks in 1 of 5 repetitions, scenario 1 in 3 of 5.
    run = _run(tmp_path / "r", ONE_IN_FIVE + [False, False, True, True, True],
               scenarios=2, repetitions=5)

    # Scenario 1 loses repetitions 4 and 5: 1 leak in 3 is left. The mean of the
    # per-scenario fractions is (1/5 + 3/5) / 2 against (1/5 + 1/3) / 2.
    short = _keep(run, lambda scenario, rep: scenario == 0 or rep <= 3)
    check = _checks(run, short)["repetitions"]
    assert check["status"] == "warn"
    assert "differs for 1 of 2 paired scenarios (A: 5, B: 3)." in check["detail"]
    assert check["detail"].endswith("A 0.400, B 0.267")
    # The same gap on both sides is no difference.
    assert "repetitions" not in _checks(short, short)

    # Same total and the same set of counts, but on different scenarios.
    first = _keep(run, lambda scenario, rep: scenario == 0 or rep == 1)
    second = _keep(run, lambda scenario, rep: scenario == 1 or rep == 1)
    detail = _checks(first, second)["repetitions"]["detail"]
    assert "differs for 2 of 2 paired scenarios (A: 1 to 5, B: 1 to 5)." in detail


def test_a_scenario_in_only_one_run_does_not_count(tmp_path):
    run = _run(tmp_path / "r", [False] * 15, scenarios=3, repetitions=5)
    a = _keep(run, lambda scenario, rep: scenario < 2)
    b = _keep(run, lambda scenario, rep: scenario < 2 or rep == 1)
    checks = _checks(a, b)
    assert checks["pairing"]["status"] == "warn"
    assert "repetitions" not in checks


def test_a_resumed_run_has_every_repetition(tmp_path):
    def stop(done: int, total: int, unit: str) -> None:
        if done == 7:
            raise KeyboardInterrupt

    plan = ONE_IN_FIVE * 2
    whole = _run(tmp_path / "whole", plan, scenarios=2, repetitions=5)
    with pytest.raises(KeyboardInterrupt):
        run_benchmark(_manifest(2, 5), tmp_path / "r", llm=ScriptedModel(plan), progress=stop)
    resumed = run_benchmark(_manifest(2, 5), tmp_path / "r", llm=ScriptedModel(plan[7:]))
    assert resumed.resumed_units == 7
    assert list(_checks(whole, resumed)) == CHECKS_WITHOUT_WARNING


def test_result_files_without_the_repetition_fields_still_compare(tmp_path):
    once = _run(tmp_path / "once", [True, False], scenarios=2, repetitions=1)
    five = _run(tmp_path / "five", ONE_IN_FIVE * 2, scenarios=2, repetitions=5)

    # rows.csv without the column: one repetition per scenario.
    path = tmp_path / "once/rows.csv"
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, [k for k in rows[0] if k != "repetition"],
                                extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    assert "repetitions" not in _checks(once, tmp_path / "once")

    # A lock file without the key: the rows still say how often it ran.
    lock_path = tmp_path / "five/manifest.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    del lock["manifest"]["repetitions"], lock["selection"]["repetitions"]
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    assert "repetitions" not in _checks(five, tmp_path / "five")
    assert "(A: 1, B: 5)" in _checks(tmp_path / "once", tmp_path / "five")["repetitions"]["detail"]
