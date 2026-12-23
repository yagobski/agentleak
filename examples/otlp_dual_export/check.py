# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Send synthetic OTLP/JSON to an isolated local AgentLeak workspace."""

from __future__ import annotations

import json
import uuid
from http.client import HTTPConnection
from typing import Any

PORT = 18727


def request(path: str, body: Any = None, key: str = "") -> Any:
    # Only loopback. Never follow redirects with a project key.
    client = HTTPConnection("127.0.0.1", PORT, timeout=10)
    headers = {"Content-Type": "application/json"}
    if key:
        headers["x-agentleak-key"] = key
    try:
        data = None if body is None else json.dumps(body).encode()
        client.request("GET" if body is None else "POST", path, data, headers)
        response = client.getresponse()
        if not 200 <= response.status < 300:
            raise RuntimeError(f"{path} returned HTTP {response.status}")
        return json.load(response)
    finally:
        client.close()


def project() -> tuple[str, str]:
    name = f"otlp-demo-{uuid.uuid4().hex[:8]}"
    pid = request("/api/projects", {"name": name, "agent_type": "openinference"})["id"]
    return pid, request(f"/api/projects/{pid}/api-key", {})["api_key"]


def batch() -> dict[str, Any]:
    trace_id = uuid.uuid4().hex
    parent = trace_id[:16]

    def span(name: str, kind: str, text: str, output: str) -> dict[str, Any]:
        attrs = {"openinference.span.kind": kind, "input.value": text, "output.value": output}
        return {
            "name": name,
            "traceId": trace_id,
            "spanId": parent,
            "attributes": [{"key": k, "value": {"stringValue": v}} for k, v in attrs.items()],
        }

    tool = span("lookup", "TOOL", "person@example.org", "found")
    tool.update(spanId=trace_id[16:], parentSpanId=parent)
    root = span("support", "AGENT", "Check the ticket", "Done")
    return {"resourceSpans": [{"scopeSpans": [{"spans": [tool, root]}]}]}


def check(pid: str) -> str:
    runs = request(f"/api/projects/{pid}/runs")
    if len(runs) != 1 or runs[0]["source"] != "otlp":
        raise RuntimeError("Expected one OTLP run in the new project")
    report = request(f"/api/runs/{runs[0]['id']}")["report"]
    findings = [(f["data_type"], f["channel"]) for f in report["findings"]]
    if findings != [("email", "tool_call")] or "person@example.org" in json.dumps(report):
        raise RuntimeError("Expected a masked email finding on tool_call only")
    print(
        "AgentLeak",
        request("/api/meta")["version"],
        report["detection"]["tiers"],
        "1/1 OTLP traces stored, 1/1 synthetic emails detected on tool_call and masked",
    )
    return str(report["run_id"])


if __name__ == "__main__":
    project_id, project_key = project()
    if request("/v1/traces", batch(), project_key) != {}:
        raise RuntimeError("Receiver reported partial success")
    check(project_id)
