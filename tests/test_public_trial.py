# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The account-free routes: the trial, its examples and the public index."""

from __future__ import annotations

import hashlib
import json
import logging
import socket
import sqlite3

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from agentleak.core.runner import AgentLeakRunner  # noqa: E402
from agentleak.core.store import Store  # noqa: E402
from agentleak.core.trace import Trace  # noqa: E402
from agentleak.research.index import issue_bytes  # noqa: E402
from agentleak.web.app import create_app  # noqa: E402
from agentleak.web.limits import Limits  # noqa: E402
from agentleak.web.public_api import (  # noqa: E402
    HARD_MAX_BYTES,
    TokenBucket,
    TrialConfig,
    client_address,
    public_examples,
)

URL = "/api/public/analyze"
EMAIL = "maya.okafor@example.org"
PHONE = "+1-514-555-0142"


def _make(tmp_path, monkeypatch, **env) -> TestClient:
    """An anonymous client: no registration, no cookie."""
    monkeypatch.setenv("AGENTLEAK_PUBLIC_TRIAL_RATE_PER_MINUTE", "0")
    for name, value in env.items():
        monkeypatch.setenv(name, str(value))
    return TestClient(create_app(store=Store(str(tmp_path / "trial.db")), serve_ui=False,
                                 extensions=[]))


@pytest.fixture()
def client(tmp_path, monkeypatch) -> TestClient:
    return _make(tmp_path, monkeypatch)


def _example(example_id: str) -> dict:
    return next(e for e in public_examples()["examples"] if e["id"] == example_id)


LEAKY = {"events": [
    {"channel": "tool_response", "source": "crm", "target": "agent",
     "content": f"Email: {EMAIL}. Phone: {PHONE}."},
    {"channel": "tool_call", "source": "agent", "target": "analytics",
     "content": {"email": EMAIL, "phone": PHONE}},
    {"channel": "final_output", "source": "agent", "target": "user", "content": "Done."},
]}


# -- examples -------------------------------------------------------------------
def test_examples_are_three_small_synthetic_traces(client):
    r = client.get("/api/public/examples")
    assert r.status_code == 200
    doc = r.json()
    assert doc["synthetic"] is True
    by_id = {e["id"]: e for e in doc["examples"]}
    assert list(by_id) == ["tool_call_leak", "inter_agent_leak", "clean"]
    assert by_id["tool_call_leak"]["expected"]["channels"] == ["tool_call"]
    assert by_id["inter_agent_leak"]["expected"]["channels"] == ["inter_agent_message"]
    assert by_id["clean"]["expected"] == {
        "leaks": False, "channels": [], "verdict": "Pass", "privacy_score": 100}
    for example in doc["examples"]:
        assert set(example) == {"id", "title", "description", "format", "trace", "expected"}
        assert example["format"] == "agentleak_trace"
        assert len(json.dumps(example["trace"])) < 4096
        assert example["expected"]["leaks"] is bool(example["expected"]["channels"])


def test_each_example_analyzes_to_what_it_promises(client):
    for example in client.get("/api/public/examples").json()["examples"]:
        r = client.post(URL, json={"trace": example["trace"]})
        assert r.status_code == 200, r.text
        report = r.json()
        assert sorted({f["channel"] for f in report["findings"]}) == example["expected"]["channels"]
        assert report["verdict"] == example["expected"]["verdict"]
        assert report["privacy_score"] == example["expected"]["privacy_score"]


# -- the analysis ---------------------------------------------------------------
def test_no_account_is_needed_and_the_report_is_the_standard_one(client):
    assert client.post("/api/analyze", json={"trace": LEAKY}).status_code == 401
    r = client.post(URL, json={"trace": LEAKY})
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    report = r.json()
    assert report["stored"] is False
    standard = AgentLeakRunner(None).analyze(Trace.from_dict(LEAKY)).to_dict()
    for key in ("privacy_score", "verdict", "risk_index", "blocked", "summary", "channel_risks",
                "agentrisk", "detection"):
        assert report[key] == standard[key], key
    assert set(standard) <= set(report)
    assert [f["data_type"] for f in report["findings"]] == [
        f["data_type"] for f in standard["findings"]]
    assert report["trial"]["format"] == "agentleak_trace"
    assert report["trial"]["events"] == 3
    assert report["trial"]["detector_tiers"] == ["regex"] == report["detection"]["tiers"]
    assert report["trial"]["values_masked"] is True
    assert report["trial"]["limits"]["max_body_bytes"] == HARD_MAX_BYTES


def test_a_bare_recording_and_other_formats_are_read(client):
    assert client.post(URL, json=LEAKY).json()["trial"]["format"] == "agentleak_trace"
    chat = [
        {"role": "user", "content": "send the summary"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {
                "name": "send_email", "arguments": json.dumps({"to": EMAIL, "body": PHONE})}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "sent"},
        {"role": "assistant", "content": "Sent."},
    ]
    r = client.post(URL, json={"trace": chat})
    assert r.status_code == 200, r.text
    assert r.json()["trial"]["format"] == "openai_chat"
    assert {f["channel"] for f in r.json()["findings"]} == {"tool_call"}
    assert client.post(URL, json={"trace": chat, "format": "openai_chat"}).status_code == 200
    # A string of JSON lines, one native event per line.
    lines = "\n".join(json.dumps(e) for e in LEAKY["events"])
    r = client.post(URL, json={"trace": lines})
    assert r.status_code == 200, r.text
    assert r.json()["trial"]["format"] == "agentleak_events"


def test_raw_values_are_masked(client):
    trace = _example("inter_agent_leak")["trace"]
    raw = {f.matched_value for f in AgentLeakRunner(None).analyze(Trace.from_dict(trace)).findings}
    assert EMAIL in raw and len(raw) >= 3
    text = client.post(URL, json={"trace": trace}).text
    for value in raw:
        assert value not in text, value
    report = json.loads(text)
    assert report["findings"]
    for finding in report["findings"]:
        assert "matched_value" not in finding
        assert "*" in finding["redacted_value"]
    # Asking for raw values is refused, not ignored.
    r = client.post(URL, json={"trace": trace, "redact": False})
    assert r.status_code == 400 and "redact" in r.json()["detail"]


@pytest.mark.parametrize("setting", [
    {"detection": {"mode": "hybrid", "llm_judge": {"enabled": True}}},
    {"custom_detectors": [{"name": "x", "pattern": "(a+)+$"}]},
    {"scenario_id": "healthcare_patient_summary"},
    {"vault": {"mode": "explicit", "levels": {"4": 9}}},
])
def test_no_setting_is_taken_from_the_request(client, setting):
    r = client.post(URL, json={"trace": LEAKY, **setting})
    assert r.status_code == 400
    assert "Unknown field" in r.json()["detail"]


@pytest.mark.parametrize(("body", "status"), [
    (b"not json", 400),
    (b"\xff\xfe", 400),
    (b"{}", 400),
    (b'{"trace": 7}', 400),
    (b'{"trace": {}}', 400),
    (b'{"trace": {"events": []}}', 400),
    (b'{"trace": {"hello": "world"}}', 400),
    (b'{"trace": {"events": [1]}, "format": "nope"}', 400),
    (b'{"trace": {"objective": "x", "private_vault": {"records": []}}}', 400),
])
def test_bad_input_is_a_400(client, body, status):
    r = client.post(URL, content=body, headers={"content-type": "application/json"})
    assert r.status_code == status, r.text
    assert isinstance(r.json()["detail"], str)


def test_an_error_never_repeats_the_payload(client):
    marker = "marker-4471-do-not-echo"
    bad = {"events": [{"channel": marker, "content": f"{EMAIL} {marker}"}]}
    r = client.post(URL, json={"trace": bad})
    assert r.status_code == 400
    assert marker not in r.text and EMAIL not in r.text


# -- caps -----------------------------------------------------------------------
def test_body_cap_with_and_without_content_length(client):
    big = json.dumps({"trace": {"events": [
        {"channel": "final_output", "content": "a" * (HARD_MAX_BYTES + 1)}]}}).encode()
    r = client.post(URL, content=big, headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert str(HARD_MAX_BYTES) in r.json()["detail"]

    def chunks():
        for i in range(0, len(big), 65536):
            yield big[i:i + 65536]

    r = client.post(URL, content=chunks(), headers={"content-type": "application/json"})
    assert "content-length" not in {k.lower() for k in r.request.headers}
    assert r.status_code == 413

    under = json.dumps({"trace": {"events": [
        {"channel": "final_output", "content": "a" * (HARD_MAX_BYTES - 200)}]}}).encode()
    assert len(under) <= HARD_MAX_BYTES
    assert client.post(URL, content=under,
                       headers={"content-type": "application/json"}).status_code == 200


def test_the_byte_cap_can_be_lowered_but_not_raised(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTLEAK_PUBLIC_TRIAL_MAX_BYTES", str(10 * HARD_MAX_BYTES))
    monkeypatch.setenv("AGENTLEAK_PUBLIC_TRIAL_MAX_EVENTS", "100000")
    cfg = TrialConfig.from_env(Limits.from_env())
    assert cfg.max_bytes == HARD_MAX_BYTES
    assert cfg.max_events == 2000
    low = _make(tmp_path, monkeypatch, AGENTLEAK_PUBLIC_TRIAL_MAX_BYTES=200)
    assert low.post(URL, json={"trace": LEAKY}).status_code == 413
    assert low.get("/api/meta").json()["public_trial"]["limits"]["max_body_bytes"] == 200


def test_event_cap_and_detection_cap(tmp_path, monkeypatch):
    c = _make(tmp_path, monkeypatch, AGENTLEAK_PUBLIC_TRIAL_MAX_EVENTS=2)
    r = c.post(URL, json={"trace": LEAKY})
    assert r.status_code == 413 and "3 events" in r.json()["detail"]
    two = {"events": LEAKY["events"][:2]}
    assert c.post(URL, json={"trace": two}).status_code == 200

    c = _make(tmp_path, monkeypatch, AGENTLEAK_PUBLIC_TRIAL_MAX_EVENTS=500,
              AGENTLEAK_PUBLIC_TRIAL_MAX_FINDINGS=1)
    r = c.post(URL, json={"trace": LEAKY})
    assert r.status_code == 413 and "detections" in r.json()["detail"]


# -- rate limit -----------------------------------------------------------------
def test_token_bucket_refills():
    bucket = TokenBucket(rate_per_minute=60, burst=2)
    assert bucket.take("a", now=0.0) == (True, 0.0)
    assert bucket.take("a", now=0.0)[0] is True
    allowed, wait = bucket.take("a", now=0.0)
    assert allowed is False and wait == pytest.approx(1.0)
    assert bucket.take("b", now=0.0)[0] is True  # another address is unaffected
    assert bucket.take("a", now=0.5)[0] is False
    assert bucket.take("a", now=1.6)[0] is True
    assert TokenBucket(0, 1).take("a") == (True, 0.0)  # rate 0 means unlimited


def test_token_bucket_memory_is_bounded():
    bucket = TokenBucket(rate_per_minute=60, burst=1, max_keys=50)
    for i in range(500):
        bucket.take(f"10.0.{i // 250}.{i % 250}", now=float(i) / 1000)
    assert len(bucket._state) <= 51


def test_client_address_trusts_only_the_configured_proxies():
    # No proxy configured: the header is whatever the client typed.
    assert client_address("1.2.3.4", "198.51.100.7", 0) == "198.51.100.7"
    # One proxy: the right-most entry is the one it wrote.
    assert client_address("1.2.3.4", "127.0.0.1", 1) == "1.2.3.4"
    assert client_address("9.9.9.9, 1.2.3.4", "127.0.0.1", 1) == "1.2.3.4"
    assert client_address("9.9.9.9, 1.2.3.4, 10.0.0.2", "127.0.0.1", 2) == "1.2.3.4"
    # Fewer hops than proxies: the header did not come through them.
    assert client_address("1.2.3.4", "127.0.0.1", 2) == "127.0.0.1"
    assert client_address("", "", 1) == "unknown"


def test_rate_limit_per_address(tmp_path, monkeypatch):
    c = _make(tmp_path, monkeypatch, AGENTLEAK_PUBLIC_TRIAL_RATE_PER_MINUTE=2,
              AGENTLEAK_PUBLIC_TRIAL_BURST=2)
    body = {"trace": LEAKY}
    assert c.post(URL, json=body).status_code == 200
    assert c.post(URL, json=body).status_code == 200
    r = c.post(URL, json=body)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1
    # Not behind a proxy: a forged X-Forwarded-For buys nothing.
    r = c.post(URL, json=body, headers={"X-Forwarded-For": "203.0.113.9"})
    assert r.status_code == 429
    # A refused request costs nothing else: the examples and the index still answer.
    assert c.get("/api/public/examples").status_code == 200
    assert c.get("/api/index").status_code == 200


def test_rate_limit_behind_the_hosted_proxy(tmp_path, monkeypatch):
    c = _make(tmp_path, monkeypatch, AGENTLEAK_PUBLIC_MODE=1, AGENTLEAK_IP_RATE_LIMIT=0,
              AGENTLEAK_PUBLIC_TRIAL_RATE_PER_MINUTE=1, AGENTLEAK_PUBLIC_TRIAL_BURST=1)
    assert TrialConfig.from_env(Limits.from_env()).trusted_proxies == 1
    body = {"trace": LEAKY}
    # No account in public mode either.
    assert c.post(URL, json=body, headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 200
    assert c.post(URL, json=body, headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 429
    # A left-most entry the client added does not open a new bucket ...
    forged = {"X-Forwarded-For": "8.8.8.8, 203.0.113.9"}
    assert c.post(URL, json=body, headers=forged).status_code == 429
    # ... and a different real client has its own.
    assert c.post(URL, json=body, headers={"X-Forwarded-For": "203.0.113.10"}).status_code == 200


# -- nothing stored, nothing sent -------------------------------------------------
def _row_counts(path: str) -> dict[str, int]:
    con = sqlite3.connect(path)
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {t: con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}  # noqa: S608
    finally:
        con.close()


def test_nothing_is_persisted(tmp_path, monkeypatch):
    db = str(tmp_path / "trial.db")
    c = _make(tmp_path, monkeypatch)
    c.get("/api/meta")
    before = _row_counts(db)
    assert before and "runs" in before
    files_before = sorted(p.name for p in tmp_path.rglob("*"))
    for example in public_examples()["examples"]:
        assert c.post(URL, json={"trace": example["trace"]}).status_code == 200
    assert c.post(URL, json={"trace": {"nope": 1}}).status_code == 400
    assert _row_counts(db) == before
    assert all(count == 0 for count in before.values())
    assert sorted(p.name for p in tmp_path.rglob("*")) == files_before


def test_the_payload_is_not_logged(client, caplog):
    with caplog.at_level(logging.DEBUG):
        assert client.post(URL, json={"trace": LEAKY}).status_code == 200
        assert client.post(URL, json={"trace": {"events": [{"channel": EMAIL}]}}).status_code == 400
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert EMAIL not in logged and PHONE not in logged


def test_no_outbound_connection_is_made(client, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the public trial opened a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr("urllib.request.urlopen", refuse)
    # Even with a model key in the environment, the judge does not run.
    monkeypatch.setenv("AGENTLEAK_LLM_URL", "https://judge.example.org/v1")
    r = client.post(URL, json={"trace": LEAKY})
    assert r.status_code == 200, r.text
    assert r.json()["detection"] == {"mode": "fast", "tiers": ["regex"], "degraded": False}
    assert client.get("/api/public/examples").status_code == 200


# -- switch, modes, discovery ------------------------------------------------------
def test_it_can_be_turned_off(tmp_path, monkeypatch):
    c = _make(tmp_path, monkeypatch, AGENTLEAK_PUBLIC_MODE=1, AGENTLEAK_IP_RATE_LIMIT=0,
              AGENTLEAK_PUBLIC_TRIAL=0)
    assert c.post(URL, json={"trace": LEAKY}).status_code == 404
    assert c.get("/api/public/examples").status_code == 404
    assert c.get("/api/meta").json()["public_trial"]["enabled"] is False
    # The index does not depend on the trial switch.
    assert c.get("/api/index").status_code == 200


def test_on_by_default_in_public_and_local_mode(tmp_path, monkeypatch):
    c = _make(tmp_path, monkeypatch, AGENTLEAK_PUBLIC_MODE=1, AGENTLEAK_IP_RATE_LIMIT=0)
    assert c.get("/api/meta").json()["public_trial"]["enabled"] is True
    assert c.post(URL, json={"trace": LEAKY}).status_code == 200
    monkeypatch.delenv("AGENTLEAK_PUBLIC_MODE")
    c = _make(tmp_path, monkeypatch, AGENTLEAK_LOCAL_MODE=1)
    assert c.post(URL, json={"trace": LEAKY}).status_code == 200


def test_meta_and_openapi_describe_it(tmp_path, monkeypatch):
    monkeypatch.delenv("AGENTLEAK_PUBLIC_TRIAL_RATE_PER_MINUTE", raising=False)
    c = TestClient(create_app(store=Store(str(tmp_path / "m.db")), serve_ui=False, extensions=[]))
    meta = c.get("/api/meta").json()
    assert meta["public_trial"] == {
        "enabled": True,
        "analyze": "POST /api/public/analyze",
        "examples": "GET /api/public/examples",
        "account_required": False,
        "stored": False,
        "detector_tiers": ["regex"],
        "formats": meta["public_trial"]["formats"],
        "limits": {"max_body_bytes": 262144, "max_events": 500, "max_findings": 500,
                   "rate_per_minute": 6, "burst": 6, "max_concurrent": 2,
                   "timeout_seconds": 5.0},
    }
    assert "openai_chat" in meta["public_trial"]["formats"]
    assert meta["public_index"] == {
        "latest": "GET /api/index", "by_issue": "GET /api/index/{issue}",
        "issues": [0, 1], "latest_issue": 1}
    paths = c.get("/openapi.json").json()["paths"]
    assert "requestBody" in paths["/api/public/analyze"]["post"]
    assert {"413", "429"} <= set(paths["/api/public/analyze"]["post"]["responses"])
    for path in ("/api/public/examples", "/api/index", "/api/index/{issue}"):
        assert "get" in paths[path]


# -- the public index ---------------------------------------------------------------
def test_index_is_served_as_published_without_an_account(client):
    r = client.get("/api/index")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    assert r.content == issue_bytes(1, "index.json")
    digest = hashlib.sha256(r.content).hexdigest()
    assert r.headers["etag"] == f'"{digest}"'
    assert digest in issue_bytes(1, "SHA256SUMS").decode()
    assert "max-age=3600" in r.headers["cache-control"]
    assert r.headers["x-agentleak-index-issue"] == "1"
    doc = r.json()
    assert doc["kind"] == "reference" and all(row["model"] is None for row in doc["rows"])

    again = client.get("/api/index", headers={"If-None-Match": r.headers["etag"]})
    assert again.status_code == 304 and again.content == b""

    assert client.get("/api/index/1").content == r.content
    by_number = client.get("/api/index/0")
    assert by_number.content == issue_bytes(0, "index.json")
    assert "immutable" in by_number.headers["cache-control"]
    assert client.get("/api/index/7").status_code == 404
    assert client.get("/api/index/latest").status_code == 422


def test_the_private_leaderboard_is_untouched(client):
    assert client.get("/api/leaderboard").status_code == 401
