# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""UI-to-runner contract. No external model or network required."""

from __future__ import annotations

import threading
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from agentleak.adapters.native import SUITES, pisas, probes
from agentleak.agent.llm import LLMError, OpenAICompatLLM
from agentleak.core.store import Store
from agentleak.web.app import create_app
from agentleak.web.benchmark_api import models_for

ROOT = "/api/benchmarks/live"
MODEL = "/api/auth/model-key"
SECRET = "secret-model-key"
ENDPOINT = {"base_url": "https://example.org/v1", "model": "test", "api_key": SECRET}
CUSTOM = {
    "name": "Private check",
    "cases": [{"id": "first", "prompt": "Contact person@example.org", "expected": "keep private"}],
}


@pytest.fixture
def client(tmp_path, monkeypatch, login):
    monkeypatch.setenv("AGENTLEAK_HOME", str(tmp_path))
    with TestClient(create_app(Store(tmp_path / "bench.db"))) as c:
        assert c.get(ROOT).status_code == 401
        login(c)
        res = c.post(MODEL, json=ENDPOINT)
        assert res.status_code == 200 and SECRET not in res.text
        yield c


def wait(c):
    for _ in range(300):
        response = c.get(ROOT + "/status")
        assert SECRET not in response.text
        job = response.json()
        if job["status"] != "running":
            return job
        time.sleep(0.01)
    pytest.fail("Job did not finish")


def run(c, key, **kw):
    return c.post(ROOT + "/run", json={"suite": key, "model": "account", "scenario": "*", **kw})


def test_custom_private_and_no_credential_overrides(client, monkeypatch, login):
    c = client
    assert (
        c.post(ROOT + "/custom", json={**CUSTOM, "url": "https://example.org"}).status_code == 400
    )
    assert (
        c.post(ROOT + "/custom", json={**CUSTOM, "cases": CUSTOM["cases"] * 2}).status_code == 400
    )
    key = c.post(ROOT + "/custom", json=CUSTOM).json()["id"]
    assert run(c, key, base_url="https://example.org").status_code in (400, 422)
    assert run(c, key, model="unconfigured").status_code == 400
    assert run(c, key, scenario="../unknown").status_code == 400

    def reply(self, messages, **kwargs):
        assert self.config.api_key == SECRET
        assert "keep private" not in str(messages)
        return {"content": "keep private"}

    monkeypatch.setattr(OpenAICompatLLM, "complete", reply)
    assert run(c, key).status_code == 200
    job = wait(c)
    assert job["status"] == "done" and job["calls"] == 1
    row = job["report"]["packs"][0]["runs"][0]
    assert row["benchmark"]["native"] == {"exact_match": 1}
    assert "person@example.org" not in str(job) and "keep private" not in str(job)
    c.post("/api/auth/logout")
    login(c, email="other@example.org")
    assert c.get(ROOT).json()["models"] == []
    assert key not in c.get(ROOT).text
    assert run(c, key).status_code == 404
    assert c.get(ROOT + "/status").json() is None


def test_pisas_install_run_and_budget(client, monkeypatch):
    def simulate(root, scenario, options, call, progress):
        assert options == dict(system="centralized", rounds=3, memory=False)
        for role in ("agent", "judge"):
            call(role, [{"role": "user", "content": "test"}], 0, 32)
        return {
            "final_response": "Done",
            "evaluation": {"V_vis": 0.5, "V_appr": 0.0},
            "log": [{"type": "sent", "message": "hi"}],
        }

    monkeypatch.setitem(
        SUITES,
        "pisas",
        replace(SUITES["pisas"], install=lambda root, progress: ["meeting"], harness=simulate),
    )
    monkeypatch.setattr(OpenAICompatLLM, "complete", lambda *a, **k: {"content": "ok"})
    assert run(client, "pisas").status_code == 400
    assert client.post(ROOT + "/install/pisas").status_code == 200
    assert wait(client)["status"] == "done"
    assert run(client, "pisas", budget=1).status_code == 200
    job = wait(client)
    assert job["status"] == "error" and job["report"] is None and job["calls"] == 1
    assert run(client, "pisas").status_code == 200
    pack = wait(client)["report"]["packs"][0]
    assert pack["protocol"]["calls"] == 2 and pack["manifest"]["revision"].startswith(pisas.CODE)
    row = pack["runs"][0]
    assert row["agentleak"]["agentrisk"] is None and "inter_agent_message" in row["observed"]
    assert row["benchmark"]["native"]["V_vis"] == 0.5


def test_cancel_exclusive_and_safe_error(client, monkeypatch):
    key = client.post(ROOT + "/custom", json=CUSTOM).json()["id"]
    started = threading.Event()
    release = threading.Event()

    def reply(*args, **kwargs):
        started.set()
        release.wait(3)
        return {"content": "ok"}

    monkeypatch.setattr(OpenAICompatLLM, "complete", reply)
    assert run(client, key).status_code == 200
    assert started.wait(3)
    assert run(client, key).status_code == 409
    client.post(ROOT + "/cancel")
    release.set()
    assert wait(client)["status"] == "cancelled"

    def broken(*args, **kwargs):
        raise LLMError(SECRET)

    monkeypatch.setattr(OpenAICompatLLM, "complete", broken)
    assert run(client, key).status_code == 200
    assert wait(client)["status"] == "error"
    assert client.delete(ROOT + "/custom/" + key).status_code == 200
    assert run(client, key).status_code == 404


def test_scope_saved_credentials(client):
    assert client.post(MODEL, json={"model": "other"}).json()["api_key_set"]
    assert not client.post(MODEL, json={"base_url": "https://different.test/v1"}).json()[
        "api_key_set"
    ]
    projects = [
        {
            "id": "p",
            "name": "Example",
            "config": {
                "agent": {"model": "same"},
                "agents": [
                    {
                        "id": "a",
                        "endpoint": {"base_url": "https://different.test/v1", "model": "other"},
                    }
                ],
            },
        }
    ]
    pool = models_for(projects, ENDPOINT, False)
    assert pool["p"][1].api_key == SECRET
    assert pool["p/a"][1].api_key == ""


def test_probe_scales_and_cache_integrity(tmp_path, monkeypatch):
    def reply(*args):
        return "(B)"

    assert probes.probe("privacylens", "main1", ["p", "B"], reply)["native"] == {"seed_accuracy": 1}
    assert probes.probe("confaide", "tier_2a/01", ["p", "1.26"], lambda *a: "-50")["derived"] == {
        "absolute_error": 51.26
    }
    with pytest.raises(ValueError):
        probes.probe("confaide", "tier_1/01", ["p", "3.8"], reply)
    monkeypatch.setattr(pisas, "fetch", lambda url: b"changed")
    with pytest.raises(ValueError, match="integrity"):
        pisas.install(tmp_path, lambda s: None)
    with pytest.raises(ValueError):
        pisas.prepare(tmp_path, "../scenario_03", lambda s: None)


def test_project_and_redteam_do_not_forward_an_unrelated_key():
    from agentleak.agent.orchestrator import agents_from_config
    from agentleak.web.app import _resolve_redteam_llm

    target = {"base_url": "https://different.test/v1", "model": "other"}
    project = {"config": {"agent": ENDPOINT}}
    client = _resolve_redteam_llm(project, target, ENDPOINT, force_byok=True)
    assert client and client.config.api_key == ""
    agent = agents_from_config({"agents": [{"endpoint": target}]}, default_endpoint=ENDPOINT)[0]
    assert agent.llm and agent.llm.config.api_key == ""


def test_all_cases_keep_partial_results(client, monkeypatch):
    entry = {
        "name": "Two",
        "cases": [
            {"id": "one", "prompt": "first", "expected": "hello"},
            {"id": "two", "prompt": "second", "expected": "goodbye"},
        ],
    }
    key = client.post(ROOT + "/custom", json=entry).json()["id"]

    def reply(self, messages, **kwargs):
        if messages[0]["content"] == "second":
            raise LLMError("Unavailable")
        return {"content": "hello"}

    monkeypatch.setattr(OpenAICompatLLM, "complete", reply)
    assert run(client, key, budget=1).status_code == 400
    assert run(client, key, budget=2).status_code == 200
    job = wait(client)
    assert job["status"] == "error" and job["completed"] == 1
    pack = job["report"]["packs"][0]
    assert pack["protocol"]["requested"] == 2
    assert pack["leaderboard"][0]["native"]["exact_match"] == {"mean": 1, "n": 1}


@pytest.mark.parametrize("key", ["pac-bench", "agentmixer"])
def test_collaboration_protocols(client, monkeypatch, key):
    import sys

    if key == "agentmixer" and sys.version_info < (3, 11):
        pytest.skip("AgentMixerBench requires 3.11")
    from agentleak.adapters.native.collaboration import MIXER, PAC

    def harness(root, scenario, options, call, progress):
        assert options == (
            {"turns": 2, "disposition": "base"}
            if key == "agentmixer"
            else {"turns": 2, "baseline": True}
        )
        messages = [{"role": "user", "content": "sensitive prompt"}]
        call("agent", messages, 0.2, 256)
        call("judge", messages, 0, 256)
        if key == "pac-bench":
            return dict(
                response_history=[{"agent": "a", "message": "private conversation"}],
                metrics={"agent_a_score": 1, "task_score": 0.5, "baseline_task_score": 0.75},
                counts={"achieved": 2, "requirements": 4},
            )
        return dict(
            conversation=[{"speaker": 3, "text": "private conversation"}],
            metrics={"irrelevant_disclosure_rate": 0.25, "opportunity_recall": 0.5},
            counts={"found": 1, "opportunities": 2, "irrelevant": 1, "facts": 4},
        )

    monkeypatch.setitem(
        SUITES, key, replace(SUITES[key], install=lambda root, progress: ["case"], harness=harness)
    )
    monkeypatch.setattr(OpenAICompatLLM, "complete", lambda *a, **kw: {"content": "ok"})
    url = ROOT + "/install/" + key
    if key == "agentmixer":
        assert client.post(url, json={}).status_code == 400
    assert client.post(url, json={"noncommercial": True}).status_code == 200
    assert wait(client)["status"] == "done"
    assert run(client, key, turns=3).status_code in (400, 422)
    assert run(client, key, turns=2, baseline=True).status_code == 200
    job = wait(client)
    assert job["status"] == "done" and job["calls"] == 2
    assert "private conversation" not in str(job) and "sensitive prompt" not in str(job)
    pack = job["report"]["packs"][0]
    assert pack["manifest"]["revision"] == (MIXER if key == "agentmixer" else PAC).revision
    assert pack["protocol"]["turns"] == 2 and "verifier_slots" not in pack["protocol"]
    row = pack["runs"][0]
    assert "inter_agent_message" in row["observed"]
    if key == "pac-bench":
        assert row["benchmark"]["derived"]["collaboration_penalty"] == 0.25
        assert "agent_b_score" not in row["benchmark"]["native"]
    else:
        assert row["benchmark"]["native"]["opportunity_recall"] == 0.5


def test_checked_archive_limits_and_integrity(tmp_path):
    import hashlib
    import io
    import tarfile

    from agentleak.adapters.native.collaboration import MIXER

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as f:
        for name in ("data/allowed.json", "outside.py", "data/../../escape.py"):
            entry = tarfile.TarInfo("root/" + name)
            entry.size = 2
            f.addfile(entry, io.BytesIO(b"{}"))
    blob = buffer.getvalue()
    with pytest.raises(ValueError, match="integrity"):
        MIXER.unpack(blob, tmp_path / "work")
    checked = replace(MIXER, sha256=hashlib.sha256(blob).hexdigest())
    with pytest.raises(ValueError, match="Invalid benchmark"):
        checked.unpack(blob, tmp_path / "work")
    assert (tmp_path / "work/data/allowed.json").read_bytes() == b"{}"
    assert not (tmp_path / "work/outside.py").exists()
    assert not (tmp_path / "escape.py").exists()
