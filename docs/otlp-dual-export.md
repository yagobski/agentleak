<!-- SPDX-FileCopyrightText: 2026 AgentLeak contributors -->
<!-- SPDX-License-Identifier: MIT -->

# Send the same spans to AgentLeak and a tracing backend

Pick one backend and one route below. Both routes send **the original span
attributes** to both receivers. Use synthetic data first. Only enable remote
export for data that may leave your machine. AgentLeak's report masking does
not change the other copy. Sampling, dropped attributes and upstream masking
limit what either receiver can see.

## Check AgentLeak first

Run from the repository root in an activated environment. Use a fresh temporary
workspace for this test. Local mode has no account prompt, but OTLP still
requires a project key.

```bash
python -m pip install -e '.[gui,otlp]'
AGENTLEAK_HOME="$(mktemp -d)" agentleak serve --local --no-browser --port 18727
```

In another terminal, run the following command from the same checkout.

```bash
python examples/otlp_dual_export/check.py
```

The script creates a project, requests a key without displaying it, posts a
synthetic OpenInference tool span and its root in one JSON batch to
`POST /v1/traces`, then checks the stored report. It prints the server version,
detector tier and counts. A partial response, missing run, unexpected finding
or unmasked address fails the check. Stop the server with Ctrl+C when done.

For the routes below, use your own project's key in `AGENTLEAK_KEY` and
adjust port 18727 if needed. Keep secrets in your environment or secret store.
Use the `otlp` extra for protobuf. See [receiver limits](integrations.md#otlp-receiver)
for trace completion and buffering.

## Choose a route

**Collector**. Save one complete YAML block as `collector.yaml`. Run the
[OpenTelemetry Collector](https://github.com/open-telemetry/opentelemetry-collector/blob/v0.140.0/exporter/otlphttpexporter/README.md)
on the same host as AgentLeak. Give it the keys for both receivers. Configure
your application's existing OTLP/HTTP exporter to use the local Collector with
no remote credentials. Run the Collector and the application in separate terminals.

```bash
otelcol validate --config=collector.yaml
otelcol --config=collector.yaml
```

```bash
unset OTEL_EXPORTER_OTLP_HEADERS OTEL_EXPORTER_OTLP_TRACES_HEADERS
export OTEL_EXPORTER_OTLP_TRACES_PROTOCOL=http/protobuf
export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://127.0.0.1:4318/v1/traces
```

**Python**. Install `opentelemetry-exporter-otlp-proto-http==1.46.2`.
Use this setup once, then append the Python block for one backend. Supply
the same SDK `TracerProvider` your instrumentors use. If it already exports
to that backend, just call `add_agentleak(provider)` once. With a new provider,
pass it to your instrumentation or register it globally before creating tracers.
Call `provider.force_flush()` before a short script exits.

```python
import os
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

def send_to(provider, endpoint, headers):
    # The HTTP exporter merges environment headers with explicit headers.
    if os.getenv("OTEL_EXPORTER_OTLP_HEADERS") or os.getenv("OTEL_EXPORTER_OTLP_TRACES_HEADERS"):
        raise ValueError("Clear shared OTLP headers and configure each receiver separately")
    exporter = OTLPSpanExporter(endpoint=endpoint, headers=headers)
    provider.add_span_processor(BatchSpanProcessor(exporter))

def add_agentleak(provider):
    send_to(provider, "http://127.0.0.1:18727/v1/traces",
            {"x-agentleak-key": os.environ["AGENTLEAK_KEY"]})

provider = TracerProvider()  # reuse your provider here if you already have one
```

## Langfuse

Use the [Langfuse HTTP trace endpoint](https://langfuse.com/integrations/native/opentelemetry)
for your region. This example uses the EU host. Set `LANGFUSE_SECRET_KEY` and
`LANGFUSE_PROJECT_ID` for the same project. The second value is the project ID.

```yaml
receivers:
  otlp:
    protocols:
      http:
        endpoint: 127.0.0.1:4318
exporters:
  otlphttp/agentleak:
    traces_endpoint: http://127.0.0.1:18727/v1/traces
    headers:
      x-agentleak-key: "${env:AGENTLEAK_KEY}"
  otlphttp/langfuse:
    traces_endpoint: https://cloud.langfuse.com/api/public/otel/v1/traces
    headers:
      Authorization: "Bearer ${env:LANGFUSE_SECRET_KEY}"
      langfuse-project-id: "${env:LANGFUSE_PROJECT_ID}"
      x-langfuse-ingestion-version: "4"
service:
  pipelines:
    traces:
      receivers: [otlp]
      exporters: [otlphttp/agentleak, otlphttp/langfuse]
```

```python
send_to(provider, "https://cloud.langfuse.com/api/public/otel/v1/traces", {
    "Authorization": "Bearer " + os.environ["LANGFUSE_SECRET_KEY"],
    "langfuse-project-id": os.environ["LANGFUSE_PROJECT_ID"],
    "x-langfuse-ingestion-version": "4",
})
add_agentleak(provider)
```

## Arize Phoenix

Start [self-hosted Phoenix](https://arize.com/docs/phoenix/self-hosting/configuration)
on the same host with its local HTTP listener on port 6006. This example uses
a local instance with authentication off. It assumes no Phoenix Cloud access.

```yaml
receivers:
  otlp:
    protocols:
      http:
        endpoint: 127.0.0.1:4318
exporters:
  otlphttp/agentleak:
    traces_endpoint: http://127.0.0.1:18727/v1/traces
    headers:
      x-agentleak-key: "${env:AGENTLEAK_KEY}"
  otlphttp/phoenix:
    traces_endpoint: http://127.0.0.1:6006/v1/traces
service:
  pipelines:
    traces:
      receivers: [otlp]
      exporters: [otlphttp/agentleak, otlphttp/phoenix]
```

```python
send_to(provider, "http://127.0.0.1:6006/v1/traces", {})
add_agentleak(provider)
```

## LangSmith

Set `LANGSMITH_API_KEY` and `LANGSMITH_PROJECT` to a key and project name for
your [LangSmith deployment](https://docs.langchain.com/langsmith/trace-with-opentelemetry).
Use your deployment's host. Keep the full `/otel/v1/traces` path in both examples.

```yaml
receivers:
  otlp:
    protocols:
      http:
        endpoint: 127.0.0.1:4318
exporters:
  otlphttp/agentleak:
    traces_endpoint: http://127.0.0.1:18727/v1/traces
    headers:
      x-agentleak-key: "${env:AGENTLEAK_KEY}"
  otlphttp/langsmith:
    traces_endpoint: https://api.smith.langchain.com/otel/v1/traces
    headers:
      x-api-key: "${env:LANGSMITH_API_KEY}"
      Langsmith-Project: "${env:LANGSMITH_PROJECT}"
service:
  pipelines:
    traces:
      receivers: [otlp]
      exporters: [otlphttp/agentleak, otlphttp/langsmith]
```

```python
send_to(provider, "https://api.smith.langchain.com/otel/v1/traces", {
    "x-api-key": os.environ["LANGSMITH_API_KEY"],
    "Langsmith-Project": os.environ["LANGSMITH_PROJECT"],
})
add_agentleak(provider)
```

## OpenLLMetry and Traceloop

Use `TRACELOOP_API_KEY` with the [Traceloop trace endpoint](https://www.traceloop.com/docs/hub/configuration).
For an app already using [traceloop-sdk 0.64.2](https://pypi.org/project/traceloop-sdk/0.64.2/),
keep its instrumentors. If it already exports to Traceloop, use only the shared
`add_agentleak(provider)` call on that provider. For a Collector, point
[OpenLLMetry](https://www.traceloop.com/docs/openllmetry/configuration) at
`TRACELOOP_BASE_URL=http://127.0.0.1:4318` and keep the cloud key on the Collector.

```yaml
receivers:
  otlp:
    protocols:
      http:
        endpoint: 127.0.0.1:4318
exporters:
  otlphttp/agentleak:
    traces_endpoint: http://127.0.0.1:18727/v1/traces
    headers:
      x-agentleak-key: "${env:AGENTLEAK_KEY}"
  otlphttp/traceloop:
    traces_endpoint: https://api.traceloop.com/v1/traces
    headers:
      Authorization: "Bearer ${env:TRACELOOP_API_KEY}"
service:
  pipelines:
    traces:
      receivers: [otlp]
      exporters: [otlphttp/agentleak, otlphttp/traceloop]
```

```python
send_to(provider, "https://api.traceloop.com/v1/traces", {
    "Authorization": "Bearer " + os.environ["TRACELOOP_API_KEY"],
})
add_agentleak(provider)
```

## Verify both copies

Run your instrumented application with a synthetic tool argument such as
`person@example.org`. Check the tool span and trace ID in your backend, then
look for the masked `tool_call` finding in AgentLeak's project runs. An HTTP
success alone cannot show that a span carried recognizable agent content.

Endpoint and header references were checked on 2026-12-22. The examples use
the [OpenTelemetry Python HTTP exporter](https://pypi.org/project/opentelemetry-exporter-otlp-proto-http/1.46.2/)
and the Collector's OTLP/HTTP exporter. Local tests replace each backend with
a loopback HTTP receiver. They check trace IDs, span content and header separation.
They do not test hosted credentials, ingestion rules or dashboard rendering.

To replay from the checkout, keep the isolated server running, install the
Python exporter and the development dependencies, and set `AGENTLEAK_TEST_OTELCOL` to the
path of the Collector executable. The test uses the core Collector from the
[0.140.0 release](https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.140.0).

```bash
AGENTLEAK_TEST_OTELCOL="$(command -v otelcol)" pytest -q tests/test_otlp_dual_export.py
```
