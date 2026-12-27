# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Check the published recipes. Set AGENTLEAK_TEST_OTELCOL for a local two-receiver replay."""

from __future__ import annotations

import base64
import gzip
import json
import os
import re
import socket
import subprocess
import threading
import time
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
import yaml

from examples.otlp_dual_export import check

PAGE = (Path(__file__).parents[1] / "docs/otlp-dual-export.md").read_text(encoding="utf-8")
SETUP, *RECIPES = re.findall(r"```python\n(.*?)\n```", PAGE, re.DOTALL)
CONFIGS = re.findall(r"```yaml\n(.*?)\n```", PAGE, re.DOTALL)
BACKENDS = ["langfuse", "phoenix", "langsmith", "traceloop"]
LOCAL = "http://127.0.0.1:18727/v1/traces"


@pytest.fixture(params=BACKENDS)
def route(request, monkeypatch):
    index = BACKENDS.index(request.param)
    config = CONFIGS[index]
    for key in ("OTEL_EXPORTER_OTLP_HEADERS", "OTEL_EXPORTER_OTLP_TRACES_HEADERS"):
        monkeypatch.delenv(key, raising=False)
    for var in re.findall(r"\$\{env:(\w+)\}", config):
        monkeypatch.setenv(var, f"synthetic-{var}")
    parsed = yaml.safe_load(re.sub(r"\$\{env:(\w+)\}", lambda m: os.environ[m[1]], config))
    backend = "otlphttp/" + request.param
    assert parsed["service"]["pipelines"]["traces"] == {
        "receivers": ["otlp"],
        "exporters": ["otlphttp/agentleak", backend],
    }
    assert parsed["exporters"]["otlphttp/agentleak"] == {
        "traces_endpoint": LOCAL,
        "headers": {"x-agentleak-key": os.environ["AGENTLEAK_KEY"]},
    }
    vendor = parsed["exporters"][backend]
    return config, RECIPES[index], vendor["traces_endpoint"], vendor.get("headers", {})


def test_recipes_match_and_reject_shared_credentials(route, monkeypatch):
    _, code, endpoint, headers = route
    calls = []
    # Exercise the guide's actual functions without requiring the optional SDK.
    scope = {
        "os": os,
        "TracerProvider": lambda: SimpleNamespace(add_span_processor=calls.append),
        "BatchSpanProcessor": lambda exporter: exporter,
        "OTLPSpanExporter": lambda **kwargs: kwargs,
    }
    functions = SETUP[SETUP.index("def send_to") :]
    exec(functions + "\n" + code, scope)
    assert calls == [
        {"endpoint": endpoint, "headers": headers},
        {"endpoint": LOCAL, "headers": {"x-agentleak-key": os.environ["AGENTLEAK_KEY"]}},
    ]
    assert "x-agentleak-key" not in headers
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "shared=unsafe")
    with pytest.raises(ValueError, match="shared OTLP headers"):
        scope["add_agentleak"](scope["provider"])


def test_synthetic_batch():
    from agentleak import AgentLeakRunner
    from agentleak.integrations.otel import trace_from_spans

    trace = trace_from_spans(check.batch())
    report = AgentLeakRunner().analyze(trace).to_dict()
    assert [f["channel"] for f in report["findings"]] == ["tool_call"]
    assert "person@example.org" not in json.dumps(report)


@pytest.fixture
def receiver():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            if self.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            received.append((self.path, self.headers, raw))
            self.send_response(200)
            self.send_header("Content-Type", "application/x-protobuf")
            self.end_headers()

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", received
        finally:
            server.shutdown()
            thread.join()


def _collector(config, tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    path = tmp_path / "collector.yaml"
    path.write_text(config.replace("127.0.0.1:4318", f"127.0.0.1:{port}"), encoding="utf-8")
    cmd = [os.environ["AGENTLEAK_TEST_OTELCOL"], "--config", str(path)]
    with subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        try:
            for _ in range(100):
                if process.poll() is not None:
                    pytest.fail("Collector stopped at startup")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        break
                except ConnectionRefusedError:
                    time.sleep(0.05)
            conn = HTTPConnection("127.0.0.1", port, timeout=5)
            payload = check.batch()
            conn.request(
                "POST", "/v1/traces", json.dumps(payload), {"Content-Type": "application/json"}
            )
            assert conn.getresponse().status == 200
            conn.close()
            return payload["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["traceId"]
        finally:
            process.terminate()


def _python(code):
    scope = {}
    exec(SETUP + "\n" + code, scope)
    provider = scope["provider"]
    try:
        tracer = provider.get_tracer("synthetic")
        with tracer.start_as_current_span("support") as root:
            root.set_attribute("openinference.span.kind", "AGENT")
            root.set_attribute("output.value", "Done")
            with tracer.start_as_current_span("lookup") as tool:
                tool.set_attribute("openinference.span.kind", "TOOL")
                tool.set_attribute("input.value", "person@example.org")
                tool.set_attribute("output.value", "found")
        assert provider.force_flush()
        return f"{root.get_span_context().trace_id:032x}"
    finally:
        provider.shutdown()


@pytest.mark.skipif(not os.getenv("AGENTLEAK_TEST_OTELCOL"), reason="needs local demo server and Collector")
@pytest.mark.parametrize("method", ["collector", "python"])
def test_loopback_export(route, method, receiver, monkeypatch, tmp_path):
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    config, code, endpoint, headers = route
    base, received = receiver
    vendor_path = urlsplit(endpoint).path
    pid, key = check.project()
    monkeypatch.setenv("AGENTLEAK_KEY", key)
    config = config.replace(endpoint, base + vendor_path)
    code = code.replace(endpoint, base + vendor_path)
    assert "https://" not in config + code
    trace_id = _collector(config, tmp_path) if method == "collector" else _python(code)
    run_id = check.check(pid)
    assert run_id == "otlp_" + base64.b64encode(bytes.fromhex(trace_id)).decode()
    ((path, sent_headers, body),) = received
    assert path == vendor_path
    assert "x-agentleak-key" not in sent_headers
    assert all(sent_headers.get(name) == value for name, value in headers.items())
    spans = ExportTraceServiceRequest.FromString(body).resource_spans[0].scope_spans[0].spans
    assert {span.name for span in spans} == {"lookup", "support"}
    assert {span.trace_id.hex() for span in spans} == {trace_id}
    assert b"person@example.org" in body
