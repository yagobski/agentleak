# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Exercise the real worker boundary without downloading any model."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from agentleak import AgentLeakRunner, Trace
from agentleak.core.budget import AnalysisBudgetExceeded, analysis_budget
from agentleak.core.codescan import scan_text
from agentleak.core.config import Config
from agentleak.detectors import engines

TEXT = "Été AsterBlue"
CONFIG = {"detection": {"engine": "sample"}}
TRACE = {"run_id": "test", "events": [{"channel": "log", "content": TEXT}]}


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    script = tmp_path / "plugin.py"
    script.write_text("""
import os
def load(path, language):
    assert 'TEST_PRIVATE_KEY' not in os.environ
    def detect(text):
        if text == 'sleep':
            import time
            time.sleep(10)
        if text == 'bad':
            raise RuntimeError('private error detail')
        i = text.find('AsterBlue')
        return [] if i < 0 else [(i, i+9, 'PERSON', .98), (i, i+9, 'PERSON', .98)]
    return detect
""")
    registry = tmp_path / "engines.json"
    registry.write_text(json.dumps({"sample": {"plugin": str(script)}}))
    monkeypatch.setenv("AGENTLEAK_ENGINES", str(registry))
    monkeypatch.setenv("TEST_PRIVATE_KEY", "private")
    yield registry
    engines._shutdown()


def test_default_does_not_depend_on_registry(monkeypatch):
    monkeypatch.setenv("AGENTLEAK_ENGINES", "/no/such/file")
    assert Config().detection.engine == "agentleak"
    assert AgentLeakRunner(Config()).analyze(Trace.from_dict(TRACE)).tiers == ["regex"]
    assert [e["id"] for e in engines.catalog() if e["configured"]] == ["agentleak"]
    with pytest.raises(engines.EngineError):
        AgentLeakRunner(Config.from_dict(CONFIG))


@pytest.mark.parametrize(
    "settings",
    [
        {"detection": {"engine": "/tmp/arbitrary"}},
        {"detection": {"engine": "sample", "mode": "llm_only"}},
        {"detection": {"engine": "presidio", "presidio": {"enabled": True}}},
        {**CONFIG, "detectors": {"pii": False}},
    ],
)
def test_invalid_engine_settings(settings):
    with pytest.raises(ValueError):
        Config.from_dict(settings)


def test_plugin_preserves_scoring_and_privacy(plugin):
    cfg = Config.from_dict(CONFIG)
    runner = AgentLeakRunner(cfg)
    trace = Trace(run_id="demo")
    trace.add_event(channel="tool_response", content=TEXT)
    trace.add_event(channel="log", content=TEXT)
    trace.add_event(channel="final_output", content="test@example.com")
    result = runner.analyze(trace)
    assert len(result.findings) == 2  # both events, no duplicate or builtin email
    assert result.risk_index == 1
    report = result.to_dict()
    assert "AsterBlue" not in json.dumps(report)
    assert report["detection"]["engine"] == "sample"
    (hit,) = report["findings"]
    assert (hit["detector"], hit["data_type"], hit["level"]) == ("sample", "person_name", 1)
    assert hit["confidence"] == 0.98
    assert any(f.tier == "pii:sample" for f in scan_text("file.py", TEXT, config=cfg))
    assert not runner.analyze(
        Trace.from_dict(
            {
                "run_id": "clean",
                "events": [
                    {"channel": "log", "content": "Nothing here."},
                ],
            }
        )
    ).findings


def test_plugin_failure_is_private_and_does_not_poison_next_run(plugin):
    detector = engines.LocalEngine("sample")
    with pytest.raises(engines.EngineError) as error:
        detector.detect("bad")
    assert "private" not in str(error.value)
    with analysis_budget(0.1), pytest.raises(AnalysisBudgetExceeded):
        detector.detect("sleep")
    assert detector.detect(TEXT)[0].matched_value == "AsterBlue"


def test_concurrent_runs_have_separate_responses(plugin):
    detector = engines.LocalEngine("sample")
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(detector.detect, [TEXT, "clean"] * 8))
    assert [bool(x) for x in results] == [True, False] * 8


@pytest.mark.parametrize(
    "span",
    [
        [-1, 2, "person", 0.5],
        [0, 0, "person", 0.5],
        [0, 200, "person", 0.5],
        [True, 2, "person", 0.5],
        [0, 2, "", 0.5],
        [0, 2, "email", float("nan")],
        [0, 2, "email", 1.1],
        ["raw value"],
    ],
)
def test_malformed_span_fails_closed(span):
    with pytest.raises(ValueError):
        engines._matches("sample", TEXT, [span])


def test_project_choice_and_selftests(plugin, tmp_path, login):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from agentleak.core.store import Store
    from agentleak.web import create_app

    client = login(TestClient(create_app(store=Store(str(tmp_path / "db")))))
    catalog = client.get("/api/meta").json()["detection_engines"]
    assert len(catalog) == 11 and str(tmp_path) not in json.dumps(catalog)
    one = client.post("/api/projects", json={"name": "One", "config": CONFIG}).json()["id"]
    two = client.post("/api/projects", json={"name": "Two"}).json()["id"]
    url = f"/api/projects/{one}"
    assert client.get(url).json()["config"]["detection"]["engine"] == "sample"
    body = {"trace": TRACE, "detection": {"engine": "agentleak"}}
    run = client.post(url + "/runs", json=body).json()
    assert run["report"]["findings"][0]["detector"] == "sample"
    assert not client.post(f"/api/projects/{two}/runs", json=body).json()["report"]["findings"]
    key = client.post(url + "/api-key").json()["api_key"]
    for route in ("selftest", "agent/selftest"):
        resp = client.post(f"/api/{route}", json=body, headers={"X-AgentLeak-Key": key})
        assert "pii:sample" in resp.json()["detection"]["tiers"]
    for name in ["vkob", "unlisted", "../file"]:
        invalid = {"detection": {"engine": name, "plugin": str(plugin)}}
        assert client.patch(url, json={"config": invalid}).status_code == 400
    before = client.get(url + "/runs").json()
    plugin.write_text("{}")
    assert client.post(url + "/runs", json=body).status_code >= 400
    assert client.get(url + "/runs").json() == before
    assert (
        client.patch(url, json={"config": {"detection": {"engine": "agentleak"}}}).status_code
        == 200
    )
    assert not client.post(url + "/runs", json=body).json()["report"]["findings"]
    saved = client.get("/api/runs/" + run["id"]).json()["report"]
    assert saved["detection"]["engine"] == "sample"


def test_nested_entities_and_untrusted_labels():
    hits = engines._matches(
        "presidio",
        "tester@example.org",
        [
            [0, 6, "URL", 0.8],
            [0, 18, "EMAIL_ADDRESS", 1],
            [0, 18, "private_email", 0.9],
        ],
    )
    assert [(h.data_type, h.confidence) for h in hits] == [("email", 1)]
    (hit,) = engines._matches("sample", TEXT, [[0, 3, TEXT, 0.8]])
    assert hit.data_type == "pii" and hit.rule == ""


def test_long_window_and_preserved_detectors(plugin):
    cfg = Config.from_dict(
        {
            **CONFIG,
            "custom_detectors": [
                {"name": "marker", "data_type": "project_code", "pattern": "XYZ123"}
            ],
        }
    )
    trace = Trace(run_id="sample")
    trace.add_event(channel="log", content="x " * 1022 + "AsterBlue XYZ123")
    result = AgentLeakRunner(cfg).analyze(trace)
    assert {f.data_type for f in result.findings} == {"person_name", "project_code"}


@pytest.mark.parametrize("engine", sorted(set(engines._NAMES) - {"agentleak"}))
def test_installed_model(engine):
    # Optional smoke test against real local weights. CI has no model dependency.
    if engine not in engines._configured():
        pytest.skip("No local snapshot configured")
    detector = engines.LocalEngine(engine)
    hits = detector.detect("Élodie Smith, email me at jane.doe@example.com or call 415-555-0123.")
    assert any(h.matched_value == "jane.doe@example.com" and h.data_type == "email" for h in hits)
    assert not detector.detect("Ready.")


def test_workers_refuse_network_lookups():
    import socket

    from agentleak.detectors._worker import _offline

    with pytest.raises(OSError):
        _offline("socket.getaddrinfo", ("example.org", 443))
    with socket.socket() as sock, pytest.raises(OSError):
        _offline("socket.connect", (sock, ("127.0.0.1", 8000)))
