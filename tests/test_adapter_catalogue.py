# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from agentleak.core.store import AGENT_TYPES
from agentleak.integrations import registry

ADAPTERS = {
    "claude_agent_sdk": "Claude Agent SDK",
    "openai_agents": "OpenAI Agents SDK tracing",
    "strands": "Strands Agents",
    "agno": "Agno",
    "a2a": "A2A (Agent2Agent)",
}


def test_registry_connect_and_meta(tmp_path, login):
    testclient = pytest.importorskip("fastapi.testclient")
    from agentleak.core.store import Store
    from agentleak.web import create_app

    client = login(testclient.TestClient(create_app(store=Store(str(tmp_path / "api.db")))))
    catalogue = {
        item["id"]: item["label"] for item in client.get("/api/meta").json()["agent_types"]
    }
    for adapter in ADAPTERS:
        assert adapter in AGENT_TYPES
        assert catalogue[adapter] == registry.label_for(adapter)
        name = "demo's " + adapter
        project = client.post("/api/projects", json={"name": name, "agent_type": adapter}).json()
        response = client.get(f"/api/projects/{project['id']}/connect").json()
        snippet = response["snippet"]
        assert f"agentleak.integrations.{adapter}" in snippet
        assert f"agentleak.watch({name!r})" in snippet
        compile(snippet, adapter, "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_documented_examples(adapter):
    page = (Path(__file__).parents[1] / "docs/integrations.md").read_text(encoding="utf-8")
    section = page.split(f"### {ADAPTERS[adapter]}\n", 1)[1].split("\n### ", 1)[0]
    (code,) = re.findall(r"```python\n(.*?)\n```", section, re.DOTALL)
    assert len(code.splitlines()) == 10
    assert f"agentleak.integrations.{adapter}" in code
    if adapter == "openai_agents":
        # A standalone script changes SDK globals. Exercise it in a fresh process.
        import importlib.util
        import subprocess
        import sys

        if importlib.util.find_spec("agents") is None:
            compile(code, adapter, "exec")
            return
        subprocess.run([sys.executable, "-c", code], check=True)
    else:
        scope = {}
        exec(code, scope)
        assert scope["trace"].events
