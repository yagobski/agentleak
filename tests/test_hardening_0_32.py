# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Regression tests for the hardening pass before 0.32.0.

One block per item: decoded-size cap and per-trace budget on the OTLP
receiver, file names in an evidence pack, budget expiry and metering, which
routes are bounded, the public trial (size, depth, masked names, time budget),
an empty project key, Markdown escaping, pinned CI actions, the client address
behind proxies, and the score version in the index.
"""

from __future__ import annotations

import gzip
import json
import re
import threading
import time
from pathlib import Path

import pytest
import yaml

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from agentleak import AgentLeakRunner, Trace  # noqa: E402
from agentleak.ci_scaffold import action_ref, github_workflow  # noqa: E402
from agentleak.core import budget  # noqa: E402
from agentleak.core.budget import AnalysisBudgetExceeded, analysis_budget  # noqa: E402
from agentleak.core.store import Store  # noqa: E402
from agentleak.core.versions import SCORE_VERSION  # noqa: E402
from agentleak.detectors.keyname import SensitiveKeyDetector  # noqa: E402
from agentleak.detectors.pii import PIIDetector  # noqa: E402
from agentleak.evidence_pack.facts import PackError  # noqa: E402
from agentleak.evidence_pack.pack import _inside, build_pack  # noqa: E402
from agentleak.evidence_pack.pia import build_pia  # noqa: E402
from agentleak.evidence_pack.render import to_markdown  # noqa: E402
from agentleak.web.analysis_limits import (  # noqa: E402
    MAX_BYTES_ENV,
    SCAN_TIMEOUT_ENV,
    TIMEOUT_ENV,
    request_bounds,
)
from agentleak.web.app import create_app  # noqa: E402
from agentleak.web.limits import TRUSTED_PROXY_HOPS_ENV, client_ip, trusted_proxy_hops  # noqa: E402
from agentleak.web.public_api import compact_compliance, mask_value  # noqa: E402
from tests.conftest import authenticate  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EMAIL = "maya.okafor@example.org"
SMALL = {"events": [{"channel": "log", "source": "agent", "content": f"contact {EMAIL}"}]}
MARKUP = "<script>alert(1)</script>"
_ENV = (
    MAX_BYTES_ENV, TIMEOUT_ENV, SCAN_TIMEOUT_ENV, TRUSTED_PROXY_HOPS_ENV,
    "AGENTLEAK_PUBLIC_MODE", "AGENTLEAK_LOCAL_MODE", "AGENTLEAK_FREE_MONTHLY_QUOTA",
    "AGENTLEAK_REGISTER_IP_LIMIT", "AGENTLEAK_IP_RATE_LIMIT",
    "AGENTLEAK_PUBLIC_TRIAL_TRUSTED_PROXIES", "AGENTLEAK_PUBLIC_TRIAL_TIMEOUT",
)


@pytest.fixture()
def server(tmp_path, monkeypatch):
    """``make(**env)`` -> (app, store, signed-in client, project id, project key)."""
    for name in _ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AGENTLEAK_HOME", str(tmp_path))
    monkeypatch.setenv("AGENTLEAK_PUBLIC_TRIAL_RATE_PER_MINUTE", "0")

    def make(**env: str):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        store = Store(str(tmp_path / "h.db"))
        app = create_app(store=store, serve_ui=False, extensions=[])
        client = authenticate(TestClient(app))
        pid = client.post("/api/projects", json={"name": "p"}).json()["id"]
        key = client.post(f"/api/projects/{pid}/api-key").json()["api_key"]
        return app, store, client, pid, key

    return make


def _slow(monkeypatch, seconds: float) -> None:
    """Make every pass of the PII detector take ``seconds`` of real time."""
    original = PIIDetector.detect

    def slow(self, text):
        time.sleep(seconds)
        return original(self, text)

    monkeypatch.setattr(PIIDetector, "detect", slow)


def _events(n: int) -> dict:
    return {"events": [
        {"channel": "log", "source": "agent", "content": f"note {i}"} for i in range(n)
    ]}


def _usage(store: Store, pid: str) -> int:
    return store.owner_usage_since(store.get_project(pid)["owner_id"], 0)


# ---------------------------------------------------------------------------
# 1. OTLP receiver: the cap is on the decoded body; a budget per trace
# ---------------------------------------------------------------------------
def _attr(key: str, value: str) -> dict:
    return {"key": key, "value": {"stringValue": value}}


def _span(trace_id: str, span_id: str, text: str, parent: str = "") -> dict:
    span = {"traceId": trace_id, "spanId": span_id, "name": "agent", "attributes": [
        _attr("openinference.span.kind", "AGENT"), _attr("input.value", "x"),
        _attr("output.value", text)]}
    if parent:
        span["parentSpanId"] = parent
    return span


def _otlp(*spans: dict) -> dict:
    return {"resourceSpans": [{"scopeSpans": [{"spans": list(spans)}]}]}


def test_otlp_gzip_body_is_capped_by_its_decoded_size(server):
    app, _, client, pid, key = server(**{MAX_BYTES_ENV: "65536"})
    body = json.dumps(_otlp(_span("a" * 32, "b" * 16, "1 " * 200_000))).encode()
    packed = gzip.compress(body)
    assert len(packed) < 65536 < len(body)
    headers = {"x-agentleak-key": key, "content-type": "application/json",
               "content-encoding": "gzip"}
    r = client.post("/v1/traces", content=packed, headers=headers)
    assert r.status_code == 413, r.text[:200]
    assert MAX_BYTES_ENV in r.json()["detail"]
    assert len(app.state.otlp.buffer) == 0, "nothing of a refused body is held"
    assert client.get(f"/api/projects/{pid}/runs").json() == []
    # A compressed body under the cap once decoded is accepted as before.
    ok = gzip.compress(json.dumps(_otlp(_span("c" * 32, "d" * 16, f"mail {EMAIL}"))).encode())
    assert client.post("/v1/traces", content=ok, headers=headers).status_code == 200
    assert len(client.get(f"/api/projects/{pid}/runs").json()) == 1


def test_otlp_truncated_gzip_is_a_400(server):
    _, _, client, _, key = server()
    packed = gzip.compress(json.dumps(_otlp()).encode())[:-6]
    r = client.post("/v1/traces", content=packed, headers={
        "x-agentleak-key": key, "content-type": "application/json", "content-encoding": "gzip"})
    assert r.status_code == 400


def test_otlp_analysis_runs_off_the_event_loop_with_a_budget_per_trace(server, monkeypatch):
    app, _, client, pid, key = server(**{TIMEOUT_ENV: "0.2"})
    ingest = app.state.otlp
    seen: dict[str, object] = {}
    original = ingest.finalize

    def finalize(**kwargs):
        seen["thread"] = threading.current_thread()
        seen["budget"] = budget.current_budget()
        return original(**kwargs)

    monkeypatch.setattr(ingest, "finalize", finalize)
    loop_thread: list[threading.Thread] = []
    add = ingest.buffer.add

    def noting_add(*args, **kwargs):  # called by the route itself, on the event loop
        loop_thread.append(threading.current_thread())
        return add(*args, **kwargs)

    # A slow trace (no root span, so it waits) and then a small one: both are
    # finalized by the second request. The slow one is stopped by its own
    # budget; the other one is analyzed and stored.
    ingest.buffer.idle_seconds = 0.0
    _slow(monkeypatch, 0.05)
    slow = [_span("a" * 32, f"{i:016x}", f"note {i}", parent="f" * 16) for i in range(30)]
    ingest.buffer.add(pid, "a" * 32, slow, "svc")
    monkeypatch.setattr(ingest.buffer, "add", noting_add)
    r = client.post("/v1/traces", json=_otlp(_span("b" * 32, "1" * 16, f"mail {EMAIL}")),
                    headers={"x-agentleak-key": key})
    assert r.status_code == 200, r.text[:200]
    assert seen["thread"] is not loop_thread[-1], "finalize ran on the event loop"
    runs = client.get(f"/api/projects/{pid}/runs").json()
    assert [run["label"] for run in runs] == ["b" * 16]


def test_budget_is_checked_inside_one_detector_pass(monkeypatch):
    text = f"mail {EMAIL}, phone +1-514-555-0142, ssn 078-05-1120"
    with analysis_budget(60) as opened:
        found = PIIDetector().detect(text)
        SensitiveKeyDetector().detect("password: hunter2-long-value")
    assert opened is not None and opened.checks >= 20
    assert found == PIIDetector().detect(text), "a budget changes no result"
    now = [0.0]

    def clock() -> float:
        now[0] += 1.0
        return now[0]

    monkeypatch.setattr(budget.time, "monotonic", clock)
    with analysis_budget(3), pytest.raises(AnalysisBudgetExceeded):
        PIIDetector().detect(text)


# ---------------------------------------------------------------------------
# 2. Evidence pack: a framework id is a file name only if it is a plain id
# ---------------------------------------------------------------------------
def _report(run_id: str = "run-1", agent: str = "agent", target: str = "tool") -> dict:
    trace = Trace.from_dict({"run_id": run_id, "agent_name": agent, "events": [
        {"channel": "tool_response", "source": "crm", "target": agent,
         "content": f"Email: {EMAIL}. Diagnosis: type 2 diabetes."},
        {"channel": "tool_call", "source": agent, "target": target,
         "content": {"email": EMAIL, "notes": "diagnosis: type 2 diabetes"}},
    ]})
    return AgentLeakRunner().analyze(trace).to_dict()


@pytest.mark.parametrize("bad", ["../../ESCAPED", "a/b", "..", "GDPR", "gdpr.md", ""])
def test_pack_refuses_a_framework_id_that_is_not_a_plain_name(tmp_path, bad):
    report = _report()
    report["compliance"]["frameworks"][0]["id"] = bad
    source = tmp_path / "in" / "report.json"
    source.parent.mkdir()
    source.write_text(json.dumps(report), encoding="utf-8")
    out = tmp_path / "deep" / "pack"
    with pytest.raises(PackError):
        build_pack(source, out, check_reproduction=False)
    written = [p for p in tmp_path.rglob("*") if p.is_file() and p != source]
    assert written == [], "nothing is written when an id is refused"


def test_pack_target_must_stay_inside_the_pack_directory(tmp_path):
    assert _inside(tmp_path, "frameworks/gdpr.md") == tmp_path / "frameworks" / "gdpr.md"
    with pytest.raises(PackError):
        _inside(tmp_path, "frameworks/../../x.md")


# ---------------------------------------------------------------------------
# 3. An expired budget is a 413 on every analysis route and uses no quota
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("path", ["/api/selftest", "/api/agent/selftest", "/api/agent/improve",
                                  "/api/analyze"])
def test_budget_expiry_is_413_and_is_not_metered(server, monkeypatch, path):
    _, store, client, pid, key = server(**{TIMEOUT_ENV: "0.2"})
    _slow(monkeypatch, 0.05)
    before = _usage(store, pid)
    r = TestClient(client.app).post(path, json={"trace": _events(40)},
                                    headers={"x-agentleak-key": key})
    assert r.status_code == 413, (path, r.status_code, r.text[:200])
    assert TIMEOUT_ENV in r.json()["detail"]
    assert _usage(store, pid) == before, "a refused request used quota"
    assert client.get(f"/api/projects/{pid}/runs").json() == []


def test_a_served_selftest_is_still_metered_once(server):
    _, store, client, pid, key = server()
    before = _usage(store, pid)
    for path in ("/api/selftest", "/api/agent/selftest"):
        r = client.post(path, json={"trace": SMALL}, headers={"x-agentleak-key": key})
        assert r.status_code == 200, r.text[:200]
    assert _usage(store, pid) == before + 2
    bad = client.post("/api/selftest", json={"trace": {"events": "no"}},
                      headers={"x-agentleak-key": key})
    assert bad.status_code == 400
    assert _usage(store, pid) == before + 2


# ---------------------------------------------------------------------------
# 4. Which routes are bounded, and how
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(("path", "group"), [
    ("/api/analyze", "analysis"),
    ("/v1/traces", "analysis"),
    ("/api/projects/p_1/redteam", "capped"),
    ("/api/projects/p_1/execute", "capped"),
    ("/api/benchmarks/live/run", "capped"),
    ("/api/benchmarks/live/custom", "capped"),
    ("/api/benchmarks/live/install/pisas", "capped"),
    ("/api/scenario-packs/core/import", "capped"),
    ("/api/runs/r_1/triage", "capped"),
    ("/api/projects/p_1/code-scan", "scan"),
    ("/api/agent/code", "scan"),
    ("/api/render/html", None),
    ("/api/auth/login", None),
])
def test_route_groups(path, group):
    assert request_bounds("POST", path) == group
    assert request_bounds("GET", path) is None


def test_capped_routes_refuse_a_large_body_and_scans_keep_the_global_limit(server):
    _, _, client, pid, _ = server(**{MAX_BYTES_ENV: "4096"})
    big = {"padding": "x" * 20_000}
    for path in (f"/api/projects/{pid}/redteam", f"/api/projects/{pid}/execute",
                 "/api/benchmarks/live/custom", "/api/scenario-packs/none/import",
                 "/api/runs/none/triage"):
        r = client.post(path, json=big)
        assert r.status_code == 413 and MAX_BYTES_ENV in r.json()["detail"], path
    files = {"source": "files", "files": [{"path": "a.py", "content": "x = 1\n" * 2000}]}
    assert client.post(f"/api/projects/{pid}/code-scan", json=files).status_code != 413


def test_code_scan_has_its_own_time_budget_and_is_not_metered_when_stopped(server, monkeypatch):
    _, store, client, pid, key = server(**{SCAN_TIMEOUT_ENV: "0.2"})
    _slow(monkeypatch, 0.05)
    files = {"source": "files", "files": [
        {"path": f"m{i}.py", "content": f"EMAIL_{i} = 'user{i}@example.org'\n"} for i in range(40)
    ]}
    before = _usage(store, pid)
    for path, headers in ((f"/api/projects/{pid}/code-scan", {}),
                          ("/api/agent/code", {"x-agentleak-key": key})):
        r = client.post(path, json=files, headers=headers)
        assert r.status_code == 413, (path, r.status_code, r.text[:200])
        assert SCAN_TIMEOUT_ENV in r.json()["detail"]
    assert _usage(store, pid) == before
    assert client.get(f"/api/projects/{pid}/code-scans").json() == []


def test_execute_budgets_each_analysis(server, monkeypatch):
    _, store, client, pid, _ = server(**{TIMEOUT_ENV: "0.2"})
    scenario = client.get("/api/scenarios").json()[0]["id"]
    ok = client.post(f"/api/projects/{pid}/execute", json={"scenario_id": scenario,
                                                           "mode": "scripted"})
    assert ok.status_code == 200, ok.text[:200]
    _slow(monkeypatch, 0.3)
    before = _usage(store, pid)
    r = client.post(f"/api/projects/{pid}/execute", json={"scenario_id": scenario,
                                                          "mode": "scripted"})
    assert r.status_code == 413, r.text[:200]
    assert TIMEOUT_ENV in r.json()["detail"]
    assert _usage(store, pid) == before


def test_public_trial_has_a_short_time_budget(server, monkeypatch):
    _, _, client, _, _ = server(AGENTLEAK_PUBLIC_TRIAL_TIMEOUT="0.2")
    anonymous = TestClient(client.app)
    assert anonymous.get("/api/meta").json()["public_trial"]["limits"]["timeout_seconds"] == 0.2
    _slow(monkeypatch, 0.05)
    started = time.monotonic()
    r = anonymous.post("/api/public/analyze", json={"trace": _events(60)})
    assert r.status_code == 413, r.text[:200]
    assert "0.2-second" in r.json()["detail"]
    assert time.monotonic() - started < 2.0
    monkeypatch.undo()
    monkeypatch.setenv("AGENTLEAK_PUBLIC_TRIAL_RATE_PER_MINUTE", "0")
    assert anonymous.post("/api/public/analyze", json={"trace": _events(60)}).status_code == 200


def test_the_docs_list_every_bounded_route():
    doc = (ROOT / "docs" / "platform.md").read_text(encoding="utf-8")
    for needle in ("/api/analyze", "/v1/traces", "/redteam", "/execute", "/code-scan",
                   "/api/agent/code", "/api/benchmarks/live/*", "/api/render/{fmt}",
                   "/api/scenario-packs/{id}/import", "/api/runs/{id}/triage",
                   "/api/public/analyze", "AGENTLEAK_CODE_SCAN_TIMEOUT",
                   "Deliberately without a time budget"):
        assert needle in doc, needle


# ---------------------------------------------------------------------------
# 5. The public trial: size, depth, names that are personal data
# ---------------------------------------------------------------------------
def test_trial_response_is_compact_and_keeps_what_a_page_reads(server):
    _, _, client, _, _ = server()
    trace = _report_trace(target="analytics")
    full = AgentLeakRunner().analyze(Trace.from_dict(trace)).to_dict()
    r = TestClient(client.app).post("/api/public/analyze", json={"trace": trace})
    assert r.status_code == 200
    body = r.json()
    assert len(r.content) < len(json.dumps(full)) / 3
    compliance = body["compliance"]
    assert compliance["compact"] is True and body["trial"]["compliance"] == "compact"
    assert set(compliance) == {"compact", "summary", "posture", "frameworks", "disclaimer"}
    assert compliance["summary"] == full["compliance"]["summary"]
    for fw, source in zip(compliance["frameworks"], full["compliance"]["frameworks"], strict=True):
        assert (fw["id"], fw["status"], fw["at_risk"]) == (
            source["id"], source["status"], source["at_risk"])
        assert fw["controls_total"] == len(source["controls"])
        assert sum(fw["controls_by_status"].values()) == fw["controls_total"]
        assert [c["id"] for c in fw["controls_at_risk"]] == [
            c["id"] for c in source["controls"] if c["status"] == "at_risk"]
        assert "controls" not in fw
    # Every field the site's trial page reads.
    for key in ("privacy_score", "verdict", "risk_index", "blocked", "stored", "detection",
                "channel_risks", "findings", "remediation_hints", "recommendations", "brief"):
        assert key in body, key
    assert body["brief"]["headline"] and body["brief"]["fix_first"]["action"]
    assert {"channel", "data_type", "level_label", "redacted_value"} <= set(body["findings"][0])
    assert {"channel", "level_label", "ri", "finding_count"} <= set(body["channel_risks"][0])
    assert body["detection"]["tiers"] == ["regex"]
    assert (body["privacy_score"], body["risk_index"]) == (
        full["privacy_score"], full["risk_index"])


def _report_trace(target: str) -> dict:
    return {"run_id": "r1", "agent_name": "support_agent", "events": [
        {"channel": "tool_response", "source": "crm", "target": "support_agent",
         "content": f"Email: {EMAIL}. Diagnosis: type 2 diabetes."},
        {"channel": "inter_agent_message", "source": "support_agent", "target": target,
         "content": f"Forwarding the record of {EMAIL}, diagnosis: type 2 diabetes."},
        {"channel": "final_output", "source": "support_agent", "target": "user",
         "content": "Done."},
    ]}


def test_compact_compliance_of_an_empty_block():
    assert compact_compliance({})["frameworks"] == []


def test_trial_masks_a_name_that_is_itself_a_detected_value(server):
    _, _, client, _, _ = server()
    anonymous = TestClient(client.app)
    other = "omar.haddad@example.net"   # appears only as a name, never in content
    trace = _report_trace(target=EMAIL)
    trace["events"].append({"channel": "inter_agent_message", "source": "support_agent",
                            "target": other, "event_id": f"evt-{other}", "content": "ok"})
    trace["agent_name"] = f"agent for {other}"
    r = anonymous.post("/api/public/analyze", json={"trace": trace})
    assert r.status_code == 200, r.text[:200]
    assert EMAIL not in r.text and other not in r.text
    body = r.json()
    assert body["trial"]["values_masked"] is True and body["trial"]["identities_masked"] is True
    masked = mask_value(EMAIL, "email")
    assert masked == "m***@example.org"
    assert masked in {f["target"] for f in body["findings"]}
    assert masked in {node["id"] for node in body["flow"]["nodes"]}
    assert "o***@example.net" in {node["id"] for node in body["flow"]["nodes"]}
    # The same run with a neutral name scores the same.
    neutral = anonymous.post("/api/public/analyze",
                             json={"trace": _report_trace(target="billing_agent")}).json()
    assert (body["privacy_score"], body["risk_index"]) == (
        neutral["privacy_score"], neutral["risk_index"])
    assert neutral["trial"]["identities_masked"] is False


def test_trial_masks_in_a_name_a_value_detected_only_in_content(server):
    _, _, client, _, _ = server()
    trace = {"events": [
        {"channel": "tool_response", "source": "crm", "target": "agent",
         "content": "Customer record. Name: Maya Okafor. Plan: premium."},
        {"channel": "inter_agent_message", "source": "agent", "target": "Maya Okafor",
         "content": "Customer record. Name: Maya Okafor. Plan: premium."},
    ]}
    result = AgentLeakRunner().analyze(Trace.from_dict(trace))
    names = {f.matched_value for f in result.findings if "Okafor" in f.matched_value}
    assert names, "the fixture relies on the name being detected in content"
    r = TestClient(client.app).post("/api/public/analyze", json={"trace": trace})
    assert r.status_code == 200
    for name in names:
        assert name not in r.text
    assert r.json()["trial"]["identities_masked"] is True


def test_two_names_with_the_same_mask_stay_two_nodes(server):
    _, _, client, _, _ = server()
    trace = {"events": [
        {"channel": "inter_agent_message", "source": "agent", "target": "maya@example.org",
         "content": "a"},
        {"channel": "inter_agent_message", "source": "agent", "target": "mark@example.org",
         "content": "b"},
    ]}
    body = TestClient(client.app).post("/api/public/analyze", json={"trace": trace}).json()
    ids = {node["id"] for node in body["flow"]["nodes"]}
    assert {"m***@example.org", "m***@example.org#2"} <= ids


def test_deeply_nested_bodies_are_a_400_not_a_500(server):
    _, _, client, _, key = server()
    anonymous = TestClient(client.app, raise_server_exceptions=False)
    deep = b"[" * 200_000
    headers = {"content-type": "application/json"}
    r = anonymous.post("/api/public/analyze", content=deep, headers=headers)
    assert r.status_code == 400 and "nested" in r.json()["detail"]
    nested = json.loads("[" * 900 + "]" * 900)
    trace = {"events": [{"channel": "log", "content": nested}]}
    assert anonymous.post("/api/public/analyze", json={"trace": trace}).status_code == 400
    signed_in = TestClient(client.app, raise_server_exceptions=False, cookies=client.cookies)
    keyed = {"x-agentleak-key": key}
    for path, extra in (("/api/analyze", {}), ("/api/report/json", {}),
                        ("/api/selftest", keyed), ("/api/agent/selftest", keyed)):
        r = signed_in.post(path, content=deep, headers={**headers, **extra})
        assert 400 <= r.status_code < 500, (path, r.status_code)
        r = signed_in.post(path, json={"trace": trace}, headers=extra)
        assert 400 <= r.status_code < 500, (path, r.status_code, r.text[:200])


# ---------------------------------------------------------------------------
# 6. /api/analyze: an empty key header is no key
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("header", ["", " ", "\t"])
def test_empty_key_header_falls_back_to_the_session(server, header):
    _, _, client, _, _ = server()
    r = client.post("/api/analyze", json={"trace": SMALL}, headers={"X-AgentLeak-Key": header})
    assert r.status_code == 200, r.text[:200]
    anonymous = TestClient(client.app)
    r = anonymous.post("/api/analyze", json={"trace": SMALL}, headers={"X-AgentLeak-Key": header})
    assert r.status_code == 401


def test_a_key_shares_its_owners_quota_and_admin_exemption(server):
    app, store, admin, _, admin_key = server(AGENTLEAK_FREE_MONTHLY_QUOTA="1")
    member = authenticate(TestClient(app), email="member@agentleak.local")
    pid = member.post("/api/projects", json={"name": "m"}).json()["id"]
    member_key = member.post(f"/api/projects/{pid}/api-key").json()["api_key"]
    assert store.get_user(store.get_project(pid)["owner_id"])["is_admin"] is False
    agent = TestClient(app)

    def post(key: str) -> int:
        return agent.post("/api/analyze", json={"trace": SMALL},
                          headers={"X-AgentLeak-Key": key}).status_code

    assert [post(member_key), post(member_key)] == [200, 429]
    assert [post(admin_key), post(admin_key), post(admin_key)] == [200, 200, 200]


# ---------------------------------------------------------------------------
# 7. Markdown: values from the report are written as text
# ---------------------------------------------------------------------------
def test_markdown_dossiers_and_drafts_escape_markup_from_the_report(tmp_path):
    report = _report(run_id=f"r{MARKUP}", agent=f"ag{MARKUP}",
                     target=f"t|{MARKUP}\n# H ![x](http://example.org/p.png) `c` *b*")
    source = tmp_path / "report.json"
    source.write_text(json.dumps(report), encoding="utf-8")
    out = tmp_path / "pack"
    build_pack(source, out, check_reproduction=False)
    pages = sorted(out.rglob("*.md"))
    assert len(pages) > 2
    for page in pages:
        text = page.read_text(encoding="utf-8")
        assert "<script" not in text and "</script" not in text, page.name
        assert "![x](" not in text, page.name
        assert not re.search(r"^# H", text, re.M), page.name
    index = (out / "index.md").read_text(encoding="utf-8")
    assert "r&lt;script&gt;alert(1)&lt;/script&gt;" in index
    from agentleak.attest.canonical import sha256_bytes

    for template in ("law25", "gdpr-dpia"):
        draft = build_pia(report, sha256_bytes(source.read_bytes()), template, None, None)
        text = to_markdown(draft["document"])
        assert "<script" not in text and "![x](" not in text, template
        assert "&lt;script&gt;" in text, template


def test_markdown_escaping_keeps_plain_text_and_ids_readable():
    doc = {"title": "T", "label": "L", "facts": [["Run", "tool_call iso_27001 a.b-c"]],
           "sections": [{"title": "6. Limits", "blocks": [
               {"type": "p", "text": "# not a heading"},
               {"type": "list", "items": ["- nested", "1. ordered", "_em_ and snake_case"]},
               {"type": "table", "columns": ["a|b"], "rows": [["x|y <b> [l](u)"]]},
           ]}]}
    text = to_markdown(doc)
    assert "- **Run:** tool_call iso_27001 a.b-c" in text
    assert "## 6. Limits" in text
    assert "\n\\# not a heading\n" in text
    assert "- \\- nested" in text and "- 1\\. ordered" in text
    assert "\\_em\\_ and snake_case" in text
    assert "| x\\|y &lt;b&gt; \\[l\\](u) |" in text


# ---------------------------------------------------------------------------
# 8. CI: third-party actions are pinned by commit
# ---------------------------------------------------------------------------
_SHA_PIN = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def _uses(workflow: dict) -> list[dict]:
    return [step for job in workflow["jobs"].values() for step in job["steps"] if "uses" in step]


def test_typescript_sdk_workflow_pins_actions_and_drops_credentials():
    path = ROOT / ".github" / "workflows" / "sdk-typescript.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert workflow["permissions"] == {"contents": "read"}
    steps = _uses(workflow)
    assert steps
    for step in steps:
        assert _SHA_PIN.match(step["uses"]), step["uses"]
    checkout = next(s for s in steps if s["uses"].startswith("actions/checkout@"))
    assert checkout["with"]["persist-credentials"] is False
    for line in path.read_text(encoding="utf-8").splitlines():
        if "uses:" in line:
            assert re.search(r"#\s*v\d+\.\d+\.\d+\s*$", line), f"no tag comment: {line}"


def test_generated_workflow_pins_third_party_actions_by_commit():
    text = github_workflow()
    steps = _uses(yaml.safe_load(text))
    own = [s for s in steps if s["uses"].startswith("yagobski/agentleak@")]
    assert [s["uses"] for s in own] == [f"yagobski/agentleak@{action_ref()}"]
    others = [s for s in steps if s not in own]
    assert len(others) == 2
    for step in others:
        assert _SHA_PIN.match(step["uses"]), step["uses"]
    checkout = next(s for s in others if s["uses"].startswith("actions/checkout@"))
    assert checkout["with"]["persist-credentials"] is False
    for line in text.splitlines():
        if "uses: actions/" in line:
            assert re.search(r"#\s*v\d+\.\d+\.\d+\s*$", line), f"no tag comment: {line}"


# ---------------------------------------------------------------------------
# 9. The client address behind proxies
# ---------------------------------------------------------------------------
def test_client_ip_uses_the_entry_written_by_the_nearest_trusted_proxy():
    forged = {"x-forwarded-for": "1.2.3.4, 203.0.113.7, 198.51.100.9"}
    assert client_ip(forged, "10.0.0.1", trusted_hops=0) == "10.0.0.1"
    assert client_ip(forged, "10.0.0.1", trusted_hops=1) == "198.51.100.9"
    assert client_ip(forged, "10.0.0.1", trusted_hops=2) == "203.0.113.7"   # CDN + proxy
    assert client_ip({"X-Forwarded-For": "203.0.113.7"}, "10.0.0.1", trusted_hops=2) == "10.0.0.1"
    assert client_ip({}, "", trusted_hops=1) == "unknown"


def test_trusted_hops_setting(monkeypatch):
    for name in (TRUSTED_PROXY_HOPS_ENV, "AGENTLEAK_PUBLIC_MODE"):
        monkeypatch.delenv(name, raising=False)
    assert trusted_proxy_hops() == 0
    assert trusted_proxy_hops(public_mode=True) == 1
    monkeypatch.setenv("AGENTLEAK_PUBLIC_MODE", "1")
    assert trusted_proxy_hops() == 1
    assert client_ip({"x-forwarded-for": "6.6.6.6, 203.0.113.7"}, "10.0.0.1") == "203.0.113.7"
    monkeypatch.setenv(TRUSTED_PROXY_HOPS_ENV, "2")
    assert trusted_proxy_hops() == 2
    monkeypatch.setenv(TRUSTED_PROXY_HOPS_ENV, "-3")
    assert trusted_proxy_hops() == 0


def test_trial_follows_the_shared_setting_and_keeps_its_override(monkeypatch):
    from agentleak.web.limits import Limits
    from agentleak.web.public_api import TrialConfig

    for name in _ENV:
        monkeypatch.delenv(name, raising=False)
    assert TrialConfig.from_env(Limits.from_env()).trusted_proxies == 0
    monkeypatch.setenv("AGENTLEAK_PUBLIC_MODE", "1")
    assert TrialConfig.from_env(Limits.from_env()).trusted_proxies == 1
    monkeypatch.setenv(TRUSTED_PROXY_HOPS_ENV, "2")
    assert TrialConfig.from_env(Limits.from_env()).trusted_proxies == 2
    monkeypatch.setenv("AGENTLEAK_PUBLIC_TRIAL_TRUSTED_PROXIES", "0")
    assert TrialConfig.from_env(Limits.from_env()).trusted_proxies == 0


def test_a_forged_forwarded_entry_opens_no_new_rate_limit_bucket(tmp_path, monkeypatch):
    for name in _ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AGENTLEAK_PUBLIC_MODE", "1")
    monkeypatch.setenv("AGENTLEAK_REGISTER_IP_LIMIT", "1")
    app = create_app(store=Store(str(tmp_path / "ip.db")), serve_ui=False, extensions=[])
    client = TestClient(app, base_url="https://testserver")

    def register(i: int, forwarded: str) -> int:
        return client.post(
            "/api/auth/register",
            json={"email": f"u{i}@agentleak.local", "password": "test-pass-123",
                  "accept_terms": True},
            headers={"x-forwarded-for": forwarded},
        ).status_code

    # The proxy appended 203.0.113.5; what the client put before it varies.
    assert register(1, "10.9.9.1, 203.0.113.5") == 200
    assert register(2, "10.9.9.2, 203.0.113.5") == 429
    assert register(3, "10.9.9.3, 203.0.113.6") == 200   # another client


# ---------------------------------------------------------------------------
# 10. The index carries the score version
# ---------------------------------------------------------------------------
def test_index_rows_carry_the_score_version():
    from agentleak.research.index import load_issue

    published = load_issue(0)
    assert published["score_version"] == SCORE_VERSION == "1.0"
    assert {row["score_version"] for row in published["rows"]} == {SCORE_VERSION}
    doc = (ROOT / "docs" / "index.md").read_text(encoding="utf-8")
    assert '"score_version": null' not in doc and f'"score_version": "{SCORE_VERSION}"' in doc
