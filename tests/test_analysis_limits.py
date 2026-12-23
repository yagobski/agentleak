# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Size cap and time budget on the analysis endpoints of a shared server."""

from __future__ import annotations

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from agentleak import AgentLeakRunner, Trace
from agentleak.core import budget
from agentleak.core import runner as runner_module
from agentleak.core.budget import AnalysisBudgetExceeded, analysis_budget
from agentleak.web.analysis_limits import (
    DEFAULT_MAX_BYTES,
    DEFAULT_TIMEOUT_SECONDS,
    MAX_BYTES_ENV,
    SCAN_TIMEOUT_ENV,
    TIMEOUT_ENV,
    AnalysisLimits,
    is_analysis_request,
)
from agentleak.web.app import create_app
from tests.conftest import authenticate

_ENV = (MAX_BYTES_ENV, TIMEOUT_ENV, SCAN_TIMEOUT_ENV, "AGENTLEAK_MAX_BODY_BYTES", "AGENTLEAK_LOCAL_MODE",
        "AGENTLEAK_PUBLIC_MODE")


def _client(tmp_path, monkeypatch, *, local: bool = False, **env: str) -> TestClient:
    for name in _ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AGENTLEAK_HOME", str(tmp_path))
    if local:
        monkeypatch.setenv("AGENTLEAK_LOCAL_MODE", "1")
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    client = TestClient(create_app(serve_ui=False))
    return client if local else authenticate(client)


def _trace(chars: int, events: int = 1) -> dict:
    return {"events": [
        {"channel": "log", "source": "agent", "content": "x" * (chars // events)}
        for _ in range(events)
    ]}


_SMALL = {"trace": {"events": [{"channel": "log", "content": "contact jane.roe@example.com"}]}}


# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------
def test_defaults(monkeypatch):
    monkeypatch.delenv(MAX_BYTES_ENV, raising=False)
    monkeypatch.delenv(TIMEOUT_ENV, raising=False)
    shared = AnalysisLimits.from_env()
    assert shared.max_bytes == DEFAULT_MAX_BYTES == 2 * 1024 * 1024
    assert shared.timeout_seconds == DEFAULT_TIMEOUT_SECONDS == 30.0
    local = AnalysisLimits.from_env(local_mode=True)
    assert (local.max_bytes, local.timeout_seconds, local.enabled) == (0, 0.0, False)


def test_environment_overrides_and_bad_values_fall_back(monkeypatch):
    monkeypatch.setenv(MAX_BYTES_ENV, "4096")
    monkeypatch.setenv(TIMEOUT_ENV, "2.5")
    assert AnalysisLimits.from_env() == AnalysisLimits(4096, 2.5)
    assert AnalysisLimits.from_env(local_mode=True) == AnalysisLimits(4096, 2.5, 0.0)
    monkeypatch.setenv(MAX_BYTES_ENV, "lots")
    monkeypatch.setenv(TIMEOUT_ENV, "-1")
    assert AnalysisLimits.from_env() == AnalysisLimits()
    monkeypatch.setenv(MAX_BYTES_ENV, "0")
    monkeypatch.setenv(TIMEOUT_ENV, "0")
    assert AnalysisLimits.from_env().enabled is True  # the code-scan budget is still on
    monkeypatch.setenv(SCAN_TIMEOUT_ENV, "0")
    assert AnalysisLimits.from_env().enabled is False


@pytest.mark.parametrize(("method", "path", "expected"), [
    ("POST", "/api/analyze", True),
    ("POST", "/api/trace/read", True),
    ("POST", "/api/report/html", True),
    ("POST", "/api/selftest", True),
    ("POST", "/api/selftest-header", True),
    ("POST", "/api/agent/selftest", True),
    ("POST", "/api/agent/improve", True),
    ("POST", "/api/projects/p_1/runs", True),
    ("POST", "/api/scenarios", True),
    ("POST", "/api/benchmarks/agentdojo/evaluate", True),
    ("POST", "/v1/traces", True),
    ("GET", "/api/projects/p_1/runs", False),
    ("POST", "/api/projects/p_1/code-scan", False),
    ("POST", "/api/agent/code", False),
    ("POST", "/api/render/html", False),
    ("POST", "/api/auth/login", False),
    ("POST", "/api/analyze/extra", False),
])
def test_which_requests_are_analysis_requests(method, path, expected):
    assert is_analysis_request(method, path) is expected


# ---------------------------------------------------------------------------
# size cap
# ---------------------------------------------------------------------------
def test_analysis_body_over_the_cap_is_refused_with_a_message_naming_the_limit(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, **{MAX_BYTES_ENV: "4096"})
    assert client.post("/api/trace/read", json={"trace": _trace(20_000)}).status_code == 413
    r = client.post("/api/analyze", json={"trace": _trace(20_000)})
    assert r.status_code == 413
    detail = r.json()["detail"]
    assert "4096-byte" in detail and MAX_BYTES_ENV in detail
    assert "agentleak run --trace" in detail
    assert client.post("/api/analyze", json=_SMALL).status_code == 200


def test_chunked_analysis_body_over_the_cap_is_refused(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, **{MAX_BYTES_ENV: "4096"})
    body = json.dumps({"trace": _trace(20_000)}).encode()

    def chunks():
        for i in range(0, len(body), 1000):
            yield body[i:i + 1000]

    r = client.post("/api/analyze", content=chunks(), headers={"content-type": "application/json"})
    assert r.status_code == 413, r.text[:200]
    assert MAX_BYTES_ENV in r.json()["detail"]


def test_default_cap_is_two_mebibytes(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, **{TIMEOUT_ENV: "0"})
    over = client.post("/api/analyze", json={"trace": _trace(DEFAULT_MAX_BYTES + 1024)})
    assert over.status_code == 413
    assert str(DEFAULT_MAX_BYTES) in over.json()["detail"]


def test_the_cap_applies_to_every_analysis_endpoint_and_to_no_other(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, **{MAX_BYTES_ENV: "4096"})
    big = {"trace": _trace(20_000)}
    pid = client.post("/api/projects", json={"name": "P"}).json()["id"]
    for path in ("/api/analyze", "/api/report/json", "/api/selftest", "/api/agent/selftest",
                 "/api/agent/improve", f"/api/projects/{pid}/runs", "/api/scenarios", "/v1/traces"):
        assert client.post(path, json=big).status_code == 413, path
    # A source upload keeps the global limit: refused for another reason, if at all.
    files = {"source_type": "files", "files": [{"path": "a.py", "content": "x = 1\n" * 2000}]}
    assert client.post(f"/api/projects/{pid}/code-scan", json=files).status_code != 413


def test_zero_turns_the_cap_off(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, **{MAX_BYTES_ENV: "0", TIMEOUT_ENV: "0"})
    r = client.post("/api/analyze", json={"trace": _trace(DEFAULT_MAX_BYTES + 1024, events=64)})
    assert r.status_code == 200


def test_local_mode_has_no_cap_and_no_budget_by_default(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, local=True)
    r = client.post("/api/analyze", json={"trace": _trace(DEFAULT_MAX_BYTES + 1024, events=64)})
    assert r.status_code == 200, r.text[:200]


def test_local_mode_honours_an_explicit_cap(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, local=True, **{MAX_BYTES_ENV: "4096"})
    assert client.post("/api/analyze", json={"trace": _trace(20_000)}).status_code == 413


# ---------------------------------------------------------------------------
# time budget: the cooperative mechanism
# ---------------------------------------------------------------------------
def test_check_is_a_no_op_without_a_budget():
    assert budget.current_budget() is None
    budget.check()


def test_budget_clock_starts_at_the_first_check(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(budget.time, "monotonic", lambda: now[0])
    with analysis_budget(5) as opened:
        assert opened is not None and opened.deadline is None
        now[0] = 500.0           # time before the analysis starts is not counted
        budget.check()
        assert opened.deadline == 505.0
        now[0] = 504.9
        budget.check()
        now[0] = 505.1
        with pytest.raises(AnalysisBudgetExceeded) as err:
            budget.check()
        assert err.value.seconds == 5 and opened.exceeded
        now[0] = 0.0             # once exceeded, it stays exceeded
        with pytest.raises(AnalysisBudgetExceeded):
            budget.check()
    assert budget.current_budget() is None


def test_zero_or_negative_seconds_open_no_budget():
    with analysis_budget(0) as opened:
        assert opened is None and budget.current_budget() is None


def test_runner_stops_between_events_and_leaves_no_thread(monkeypatch):
    trace = Trace(run_id="slow")
    for i in range(50):
        trace.add_event(channel="log", source="agent", content=f"note {i} for jane.roe@example.com")
    now = [0.0]
    monkeypatch.setattr(budget.time, "monotonic", lambda: now[0])
    runner = AgentLeakRunner()
    seen: list[str] = []
    original = runner._pipeline.run_event

    def slow_event(**kwargs):
        seen.append(kwargs["event_id"])
        now[0] += 1.0            # each event "takes" one second
        return original(**kwargs)

    monkeypatch.setattr(runner._pipeline, "run_event", slow_event)
    threads_before = threading.active_count()
    with analysis_budget(3), pytest.raises(AnalysisBudgetExceeded):
        runner.analyze(trace)
    assert 3 <= len(seen) <= 5, "stopped a few events in, not at the end"
    assert threading.active_count() == threads_before
    # The same runner, with no budget, finishes the trace.
    assert AgentLeakRunner().analyze(trace).event_count == 50


def _trace_with_copies() -> Trace:
    """A reversed copy and an unlabelled copy, so every later pass has work."""
    secret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
    trace = Trace(run_id="copies")
    trace.add_event(channel="log", source="agent", content="contact jane.roe@example.com")
    trace.add_event(channel="log", source="agent", content=f"AWS_SECRET_ACCESS_KEY={secret}")
    trace.add_event(channel="log", source="agent", content="moc.elpmaxe@eor.enaj")
    trace.add_event(channel="log", source="agent", content=f"body: {secret}")
    return trace


@pytest.mark.parametrize(
    ("pass_name", "expires_after"),
    [
        ("_add_obscured_copies", None),
        ("_add_obscured_copies", "find_obscured_copies"),
        ("_add_verbatim_copies", None),
        ("_add_verbatim_copies", "find_verbatim_copies"),
        ("_annotate_provenance", None),
    ],
)
def test_budget_that_expires_during_a_later_pass_stops_it(monkeypatch, pass_name, expires_after):
    now = [0.0]
    entered: list[str] = []
    finished: list[str] = []
    monkeypatch.setattr(budget.time, "monotonic", lambda: now[0])
    original_pass = getattr(runner_module, pass_name)

    def watched_pass(*args, **kwargs):
        entered.append(pass_name)
        if expires_after is None:
            now[0] += 10.0
        result = original_pass(*args, **kwargs)
        finished.append(pass_name)
        return result

    monkeypatch.setattr(runner_module, pass_name, watched_pass)
    if expires_after is not None:
        original_search = getattr(runner_module, expires_after)

        def slow_search(*args, **kwargs):
            copies = original_search(*args, **kwargs)
            assert copies, "the pass needs copies to loop over"
            now[0] += 10.0
            return copies

        monkeypatch.setattr(runner_module, expires_after, slow_search)

    with analysis_budget(3), pytest.raises(AnalysisBudgetExceeded):
        AgentLeakRunner().analyze(_trace_with_copies())
    assert entered and not finished, "stopped inside the pass, not after it"


def test_cli_and_python_api_have_no_budget():
    trace = Trace(run_id="plain")
    trace.add_event(channel="log", content="jane.roe@example.com")
    assert AgentLeakRunner().analyze(trace).findings
    assert budget.current_budget() is None


# ---------------------------------------------------------------------------
# time budget: over HTTP
# ---------------------------------------------------------------------------
def _slow_detectors(monkeypatch, seconds: float) -> None:
    """Make every detector pass take ``seconds`` of real time."""
    from agentleak.detectors.pii import PIIDetector

    original = PIIDetector.detect

    def slow(self, text):
        time.sleep(seconds)
        return original(self, text)

    monkeypatch.setattr(PIIDetector, "detect", slow)


def test_request_over_the_time_budget_gets_413_naming_the_budget(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, **{TIMEOUT_ENV: "0.2"})
    _slow_detectors(monkeypatch, 0.08)
    started = time.monotonic()
    threads_before = threading.active_count()
    r = client.post("/api/analyze", json={"trace": _trace(4000, events=40)})
    elapsed = time.monotonic() - started
    assert r.status_code == 413, r.text[:300]
    detail = r.json()["detail"]
    assert "0.2-second" in detail and TIMEOUT_ENV in detail and "agentleak run --trace" in detail
    assert elapsed < 2.0, "40 events at 0.08 s would take over 3 s if the analysis ran on"
    time.sleep(0.3)
    assert threading.active_count() <= threads_before + 1  # the test client's worker thread


def test_request_inside_the_time_budget_is_unchanged(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, **{TIMEOUT_ENV: "30"})
    r = client.post("/api/analyze", json=_SMALL)
    assert r.status_code == 200
    assert r.json()["summary"]["total_findings"] >= 1


def test_stored_run_over_the_budget_is_not_created(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, **{TIMEOUT_ENV: "0.2"})
    _slow_detectors(monkeypatch, 0.08)
    pid = client.post("/api/projects", json={"name": "P"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/runs", json={"trace": _trace(4000, events=40)})
    assert r.status_code == 413
    assert client.get(f"/api/projects/{pid}/runs").json() == []


def test_budgeted_wrapper_applies_outside_a_request():
    limits = AnalysisLimits(max_bytes=0, timeout_seconds=5)
    seen = []
    wrapped = limits.budgeted(lambda: seen.append(budget.current_budget()))
    wrapped()
    assert seen[0] is not None and seen[0].seconds == 5
    assert budget.current_budget() is None
    off = AnalysisLimits(max_bytes=0, timeout_seconds=0)
    marker = object()
    assert off.budgeted(lambda: marker)() is marker


def test_post_detection_passes_check_time_budget(monkeypatch):
    from types import SimpleNamespace

    from agentleak.core import runner as runner_mod

    trace = Trace(run_id="post-budget")
    ssn = "412-55-9087"
    trace.add_event(channel="log", source="agent", content=f"ssn {ssn} and a@example.com")
    trace.add_event(channel="final_output", source="agent", content=f"copy1 {ssn}")
    trace.add_event(channel="final_output", source="agent", content=f"copy2 {ssn}")
    base = AgentLeakRunner().analyze(trace)
    plain = [f for f in base.findings if not f.metadata.get("transform")]
    assert len(plain) >= 2
    sample_val = plain[0].matched_value

    monkeypatch.setattr(
        runner_mod,
        "find_obscured_copies",
        lambda _events, _values: [
            SimpleNamespace(event_index=1, value=sample_val, transform="reversed", fragments=()),
            SimpleNamespace(event_index=2, value=sample_val, transform="reversed", fragments=()),
            SimpleNamespace(event_index=1, value=sample_val, transform="reversed", fragments=()),
        ],
    )
    monkeypatch.setattr(
        runner_mod,
        "find_verbatim_copies",
        lambda _events, _values: [(1, sample_val), (2, sample_val), (1, sample_val)],
    )

    def _run_with_ticks(fn):
        now = [0.0]
        calls = [0]

        def fake_monotonic():
            calls[0] += 1
            now[0] += 1.0
            return now[0]

        monkeypatch.setattr(budget.time, "monotonic", fake_monotonic)
        with analysis_budget(1.5), pytest.raises(AnalysisBudgetExceeded):
            fn()
        return calls[0]

    assert _run_with_ticks(lambda: runner_mod._annotate_provenance(trace, list(plain))) >= 2
    assert _run_with_ticks(
        lambda: runner_mod._add_obscured_copies(trace, list(plain), None, len(plain))
    ) >= 2
    assert _run_with_ticks(
        lambda: runner_mod._add_verbatim_copies(trace, list(plain), None)
    ) >= 2


def test_meta_publishes_analysis_limits(tmp_path, monkeypatch):
    default_client = _client(tmp_path / "default", monkeypatch)
    assert default_client.get("/api/meta").json()["analysis_limits"] == AnalysisLimits().describe()

    configured_client = _client(
        tmp_path / "configured",
        monkeypatch,
        **{MAX_BYTES_ENV: "4096", TIMEOUT_ENV: "2.5", SCAN_TIMEOUT_ENV: "10"},
    )
    assert (
        configured_client.get("/api/meta").json()["analysis_limits"]
        == AnalysisLimits(4096, 2.5, 10.0).describe()
    )

    local_client = _client(tmp_path / "local", monkeypatch, local=True)
    assert (
        local_client.get("/api/meta").json()["analysis_limits"]
        == AnalysisLimits.from_env(local_mode=True).describe()
    )
