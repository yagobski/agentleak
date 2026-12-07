# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""pytest plugin: a privacy check inside an ordinary test.

Ask for the ``agentleak_run`` fixture, run the agent, and the test fails when
the run crosses the gate::

    def test_support_agent_keeps_the_ssn(agentleak_run):
        agent.invoke(question, config={"callbacks": [agentleak_run.callback]})

    @pytest.mark.agentleak(max_risk=0.0)          # no leak at all
    def test_strict(agentleak_run):
        agentleak_run.tool_call({"email": "a@b.com"}, target="crm")

The fixture is an :class:`agentleak.Run` (the object ``agentleak.watch()``
returns), already open: ``record()``, ``@monitor`` and every framework hook
write into it. The run is analysed when the test body returns, on this
machine; nothing is sent anywhere.

Gate, in order of precedence:

* ``@pytest.mark.agentleak(max_risk=…, max_level=…, config=…)`` on the test;
* ``--agentleak-max-risk`` / ``--agentleak-max-level`` for the session;
* otherwise the run's own verdict: the test fails when the run is *blocked*,
  the same rule the CLI and the GitHub Action apply.

``max_risk`` is the highest Risk Index allowed (0 to 1). ``max_level`` is the
highest severity level a leak may have (0 means no leak, 4 allows everything).

``--agentleak-report DIR`` writes each run's JSON report to ``DIR``.

This module is a top-level one, and imports AgentLeak only when a test uses
it: pytest loads every installed plugin at start-up, and a project that never
asks for the fixture should not pay for the import.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

_RUNS_KEY = pytest.StashKey[list]()


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("agentleak", "AgentLeak privacy checks")
    group.addoption(
        "--agentleak-max-risk", type=float, default=None, metavar="RI",
        help="Fail a test whose agentleak_run has a Risk Index above RI (0 to 1).",
    )
    group.addoption(
        "--agentleak-max-level", type=int, default=None, metavar="LEVEL",
        help="Fail a test whose agentleak_run leaks data above severity LEVEL (0 = no leak).",
    )
    group.addoption(
        "--agentleak-report", default=None, metavar="DIR",
        help="Write the JSON report of every agentleak_run to DIR.",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "agentleak(max_risk=None, max_level=None, config=None): privacy gate for a "
        "test that uses the agentleak_run fixture.",
    )
    config.stash[_RUNS_KEY] = []


def _gate(item: pytest.Item) -> dict[str, Any]:
    marker = item.get_closest_marker("agentleak")
    kwargs = dict(marker.kwargs) if marker else {}
    unknown = set(kwargs) - {"max_risk", "max_level", "config"}
    if unknown:
        raise pytest.UsageError(
            f"@pytest.mark.agentleak got unknown argument(s): {', '.join(sorted(unknown))}"
        )
    for name, option in (("max_risk", "agentleak_max_risk"), ("max_level", "agentleak_max_level")):
        if kwargs.get(name) is None:
            kwargs[name] = item.config.getoption(option)
    return kwargs


@pytest.fixture
def agentleak_run(request: pytest.FixtureRequest) -> Any:
    """An open :class:`agentleak.Run` for this test, analysed when it ends."""
    import agentleak

    gate = _gate(request.node)
    run = agentleak.watch(
        run_id=re.sub(r"[^A-Za-z0-9_.-]+", "_", request.node.nodeid)[-120:],
        agent_name=request.node.name,
        config=gate.get("config"),
        print_summary=False,
        submit=False,
    )
    run.__enter__()
    request.node._agentleak = (run, gate)
    try:
        yield run
    finally:
        _close(run)
        pending = getattr(request.node, "_agentleak_failure", None)
        if pending:  # only where the call hook could not raise it (old pluggy)
            pytest.fail(pending, pytrace=False)


def _close(run: Any) -> None:
    """Leave the capture context exactly once, without analysing twice."""
    if getattr(run, "_state", None) is not None:
        from agentleak.sdk import _deactivate

        _deactivate(run._state)
        run._state = None


def _violation(run: Any, gate: dict[str, Any]) -> str:
    report = run.report
    leaks = report.leaked_findings()
    worst = max((int(f.level) for f in leaks), default=0)
    reasons: list[str] = []
    max_risk, max_level = gate.get("max_risk"), gate.get("max_level")
    if max_risk is not None and report.risk_index > float(max_risk):
        reasons.append(f"Risk Index {report.risk_index:.3f} is above the allowed {float(max_risk):.3f}")
    if max_level is not None and worst > int(max_level):
        reasons.append(f"a level {worst} leak is above the allowed level {int(max_level)}")
    if max_risk is None and max_level is None and report.blocked:
        reasons.append(f"the run is blocked (verdict: {report.verdict})")
    if not reasons:
        return ""
    by_channel: dict[str, set[str]] = {}
    for f in leaks:
        by_channel.setdefault(str(f.channel), set()).add(f"L{f.level} {f.data_type}")
    lines = [f"AgentLeak: {'; '.join(reasons)}."]
    lines += [f"  {channel:<20} {', '.join(sorted(types))}" for channel, types in sorted(by_channel.items())]
    return "\n".join(lines)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Any:
    outcome = yield
    state = getattr(item, "_agentleak", None)
    if state is None:
        return
    run, gate = state
    _close(run)
    if outcome.excinfo is not None:
        return  # the test already failed for its own reason
    run.analyze()
    report = run.report
    item.config.stash[_RUNS_KEY].append(
        (item.nodeid, report.risk_index, report.verdict, len(report.leaked_findings()))
    )
    out_dir = item.config.getoption("agentleak_report")
    if out_dir:
        path = Path(out_dir)
        path.mkdir(parents=True, exist_ok=True)
        (path / f"{run.trace.run_id}.json").write_text(
            json.dumps(report.to_dict(), indent=2), encoding="utf-8"
        )
    message = _violation(run, gate)
    if not message:
        return
    try:
        pytest.fail(message, pytrace=False)
    except BaseException as exc:  # noqa: BLE001 - pytest.fail raises its own outcome type
        if hasattr(outcome, "force_exception"):
            outcome.force_exception(exc)
        else:  # pragma: no cover - pluggy < 1.1
            item._agentleak_failure = message  # type: ignore[attr-defined]


def pytest_terminal_summary(terminalreporter: Any, config: pytest.Config) -> None:
    runs = config.stash.get(_RUNS_KEY, [])
    if not runs:
        return
    terminalreporter.section("AgentLeak privacy runs")
    for nodeid, risk, verdict, leaks in runs:
        terminalreporter.write_line(f"RI {risk:.3f}  {verdict:<17} {leaks:>3} leak(s)  {nodeid}")
