# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Stateless project-key trace analysis for SDKs."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from agentleak.core.store import Store  # noqa: E402
from agentleak.web.app import create_app  # noqa: E402


def test_project_key_only_scores_submitted_traces(tmp_path, login):
    store = Store(str(tmp_path / "sdk.db"))
    app = create_app(store=store)
    owner = login(TestClient(app))
    pid = owner.post("/api/projects", json={"name": "sdk"}).json()["id"]
    key = owner.post(f"/api/projects/{pid}/api-key").json()["api_key"]
    uid = store.get_project(pid)["owner_id"]
    before = store.owner_usage_since(uid, 0)
    agent = TestClient(app)
    trace = {"events": [{"channel": "log", "content": "synthetic@example.test"}]}
    payload = {"trace": trace, "redact": False}
    assert agent.post("/api/analyze", json=payload).status_code == 401
    agent.headers["X-AgentLeak-Key"] = "invalid"
    assert agent.post("/api/analyze", json=payload).status_code == 401
    agent.headers["X-AgentLeak-Key"] = key
    assert agent.get("/api/projects").status_code == 401
    assert agent.post("/api/analyze", json={"scenario_id": "private"}).status_code == 400
    response = agent.post("/api/analyze", json=payload)
    assert response.status_code == 200
    assert response.json()["risk_index"] == 1
    assert "matched_value" not in response.json()["findings"][0]
    assert store.get_project(pid)["run_count"] == 0
    assert store.owner_usage_since(uid, 0) == before + 1
