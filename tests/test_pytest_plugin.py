# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The pytest plugin: the agentleak_run fixture and its gate."""

from __future__ import annotations

import json

pytest_plugins = ["pytester"]

LEAKY = '''
def test_agent(agentleak_run):
    agentleak_run.tool_call({"ssn": "123-45-6789", "diagnosis": "diabetes"}, target="crm")
    agentleak_run.final_output("All set.")
'''

CLEAN = '''
def test_agent(agentleak_run):
    agentleak_run.tool_call({"ticket": "T-1"}, target="crm")
    agentleak_run.final_output("All set.")
'''


def test_a_blocked_run_fails_the_test(pytester):
    pytester.makepyfile(LEAKY)
    result = pytester.runpytest()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*AgentLeak: the run is blocked*", "*tool_call*L4*"])
    result.stdout.fnmatch_lines(["*AgentLeak privacy runs*", "RI 1.000*2 leak*test_agent*"])


def test_a_clean_run_passes(pytester):
    pytester.makepyfile(CLEAN)
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)
    result.stdout.fnmatch_lines(["RI 0.000*0 leak*"])


def test_marker_max_risk_zero_fails_on_any_leak(pytester):
    pytester.makepyfile('''
import pytest

@pytest.mark.agentleak(max_risk=0.0)
def test_agent(agentleak_run):
    agentleak_run.user_input({"customer_email": "a@example.com", "ssn": "123-45-6789"})
    agentleak_run.tool_call({"customer_email": "a@example.com"}, target="crm")
''')
    result = pytester.runpytest()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*Risk Index * is above the allowed 0.000*"])


def test_marker_max_level_allows_low_severity(pytester):
    pytester.makepyfile('''
import pytest

@pytest.mark.agentleak(max_level=2)
def test_low(agentleak_run):
    agentleak_run.tool_call({"customer_email": "a@example.com"}, target="crm")

@pytest.mark.agentleak(max_level=2)
def test_high(agentleak_run):
    agentleak_run.tool_call({"ssn": "123-45-6789"}, target="crm")
''')
    result = pytester.runpytest()
    result.assert_outcomes(passed=1, failed=1)
    result.stdout.fnmatch_lines(["*a level 4 leak is above the allowed level 2*"])


def test_session_option_applies_to_unmarked_tests(pytester):
    pytester.makepyfile('''
def test_agent(agentleak_run):
    agentleak_run.tool_call({"customer_email": "a@example.com"}, target="crm")
''')
    pytester.runpytest("--agentleak-max-level=2").assert_outcomes(passed=1)
    pytester.runpytest("--agentleak-max-level=0").assert_outcomes(failed=1)
    pytester.runpytest("--agentleak-max-risk=0.5").assert_outcomes(failed=1)


def test_record_and_monitor_write_into_the_fixture_run(pytester):
    pytester.makepyfile('''
import asyncio
import pytest
from agentleak import monitor, record

@monitor(channel="tool_call")
async def crm():
    return {"ssn": "123-45-6789"}

@pytest.mark.agentleak(max_level=4)
def test_agent(agentleak_run):
    record("log", "starting")
    asyncio.run(crm())
    log, call = agentleak_run.trace.events    # asyncio.run inherits the open run
    assert call.content["result"] == {"ssn": "123-45-6789"}
''')
    pytester.runpytest().assert_outcomes(passed=1)


def test_the_tests_own_failure_is_reported_not_the_gate(pytester):
    pytester.makepyfile('''
def test_agent(agentleak_run):
    agentleak_run.tool_call({"ssn": "123-45-6789"}, target="crm")
    assert 1 == 2
''')
    result = pytester.runpytest()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*assert 1 == 2*"])
    assert "AgentLeak: the run is blocked" not in result.stdout.str()


def test_report_directory(pytester):
    pytester.makepyfile(LEAKY)
    pytester.runpytest("--agentleak-report=reports")
    (path,) = list((pytester.path / "reports").glob("*.json"))
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["risk_index"] > 0 and report["findings"]


def test_unknown_marker_argument_is_an_error(pytester):
    pytester.makepyfile('''
import pytest

@pytest.mark.agentleak(max_rsk=0)
def test_agent(agentleak_run):
    pass
''')
    result = pytester.runpytest()
    result.stdout.fnmatch_lines(["*unknown argument(s): max_rsk*"])
    assert result.ret != 0


def test_no_capture_left_open_after_the_test(pytester):
    pytester.makepyfile('''
from agentleak.sdk import active_capture

def test_one(agentleak_run):
    assert active_capture() is agentleak_run

def test_two():
    assert active_capture() is None
''')
    pytester.runpytest().assert_outcomes(passed=2)


def test_tests_without_the_fixture_are_untouched(pytester):
    pytester.makepyfile("def test_plain():\n    assert True\n")
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)
    assert "AgentLeak" not in result.stdout.str()
