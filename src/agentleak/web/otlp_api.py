# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""OTLP/HTTP trace receiver: ``POST /v1/traces``.

An application that already exports OpenTelemetry spans (OpenInference,
OpenLLMetry, the GenAI semantic conventions) can send the same spans here and
get a privacy run per trace, with no AgentLeak code in the agent::

    OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://127.0.0.1:8000/v1/traces
    OTEL_EXPORTER_OTLP_TRACES_HEADERS=x-agentleak-key=ak_...

The project is the one the API key belongs to. JSON bodies are read with the
standard library. Protobuf bodies (what most SDK exporters send) need the
``opentelemetry-proto`` package: ``pip install 'agentleak[otlp]'``.

**One run per trace, not per request.** An exporter sends spans in batches as
they end, so the spans of one agent run arrive over several requests. They are
held in memory per (project, trace id) and analysed once, when the trace is
complete: when its root span arrives (a root ends last), or when no span has
arrived for ``AGENTLEAK_OTLP_IDLE_SECONDS`` (default 30). Held spans are
bounded per trace and in total; what does not fit is refused, not dropped
silently. Spans waiting in memory are lost if the server stops: the buffer is
a staging area for seconds, and nothing is written to disk until the run is.
"""

from __future__ import annotations

import gzip
import io
import json
import logging
import os
import threading
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from ..core.budget import analysis_budget
from ..core.store import Store
from ..core.trace import Trace
from ..integrations.otel import trace_from_spans
from .auth import RateLimiter

log = logging.getLogger(__name__)

PROTOBUF_TYPES = ("application/x-protobuf", "application/protobuf")

#: Bounds on what the receiver holds in memory.
MAX_SPANS_PER_TRACE = 5_000
MAX_BUFFERED_SPANS = 50_000
#: A decompressed body may not exceed this (a small gzip can expand a lot).
#: The server passes the lower analysis cap (``AGENTLEAK_MAX_ANALYSIS_BYTES``).
MAX_DECODED_BYTES = 32 * 1024 * 1024


def _idle_seconds() -> float:
    try:
        return max(float(os.environ.get("AGENTLEAK_OTLP_IDLE_SECONDS", "") or 30.0), 0.0)
    except ValueError:
        return 30.0


@dataclass
class _Pending:
    project_id: str
    trace_id: str
    spans: list[dict[str, Any]] = field(default_factory=list)
    service: str = ""
    last_seen: float = 0.0
    has_root: bool = False


class SpanBuffer:
    """Spans of traces still in progress, keyed by (project, trace id)."""

    def __init__(
        self,
        *,
        idle_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        max_spans_per_trace: int = MAX_SPANS_PER_TRACE,
        max_total_spans: int = MAX_BUFFERED_SPANS,
    ) -> None:
        self.idle_seconds = _idle_seconds() if idle_seconds is None else idle_seconds
        self.clock = clock
        self.max_spans_per_trace = max_spans_per_trace
        self.max_total_spans = max_total_spans
        self._lock = threading.Lock()
        self._pending: dict[tuple[str, str], _Pending] = {}
        self._total = 0

    def __len__(self) -> int:
        return self._total

    def add(self, project_id: str, trace_id: str, spans: list[dict[str, Any]], service: str) -> int:
        """Hold ``spans``; return how many were refused for lack of room."""
        with self._lock:
            entry = self._pending.setdefault(
                (project_id, trace_id), _Pending(project_id, trace_id)
            )
            room = min(
                self.max_spans_per_trace - len(entry.spans),
                self.max_total_spans - self._total,
            )
            accepted = spans[: max(room, 0)]
            entry.spans.extend(accepted)
            self._total += len(accepted)
            entry.last_seen = self.clock()
            if service and not entry.service:
                entry.service = service
            if any(not s.get("parentSpanId") for s in accepted):
                entry.has_root = True
            if not entry.spans:
                del self._pending[(project_id, trace_id)]
            return len(spans) - len(accepted)

    def take_complete(self, *, everything: bool = False) -> list[_Pending]:
        """Remove and return the traces that are ready to analyse."""
        now = self.clock()
        with self._lock:
            ready = [
                key for key, e in self._pending.items()
                if everything or e.has_root or now - e.last_seen >= self.idle_seconds
            ]
            out = [self._pending.pop(key) for key in ready]
            self._total -= sum(len(e.spans) for e in out)
            return out


def _decode_body(
    raw: bytes,
    content_type: str,
    encoding: str,
    *,
    max_decoded: int = MAX_DECODED_BYTES,
    too_large_detail: str = "Decompressed body is too large.",
) -> dict[str, Any]:
    """Return the ExportTraceServiceRequest as the OTLP/JSON dict.

    ``max_decoded`` bounds the body after decompression. The stream is read up
    to one byte past the bound and no further, so what a compressed body
    expands to is never held in memory.
    """
    if encoding.strip().lower() == "gzip":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as fh:
                raw = fh.read(max_decoded + 1)
        except (OSError, EOFError, zlib.error) as exc:
            raise HTTPException(status_code=400, detail=f"Body is not valid gzip: {exc}") from exc
        if len(raw) > max_decoded:
            raise HTTPException(status_code=413, detail=too_large_detail)
    elif encoding.strip():
        raise HTTPException(status_code=415, detail=f"Unsupported Content-Encoding {encoding!r}.")

    ctype = content_type.split(";")[0].strip().lower()
    if ctype in PROTOBUF_TYPES:
        try:
            from google.protobuf.json_format import MessageToDict
            from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
                ExportTraceServiceRequest,
            )
        except ImportError as exc:
            raise HTTPException(
                status_code=415,
                detail=(
                    "This server reads OTLP/JSON only. For protobuf, install "
                    "'agentleak[otlp]' on the server, or export with "
                    "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL=http/json."
                ),
            ) from exc
        try:
            message = ExportTraceServiceRequest.FromString(raw)
        except Exception as exc:  # noqa: BLE001 - DecodeError and friends
            raise HTTPException(status_code=400, detail="Body is not an OTLP trace request.") from exc
        return MessageToDict(message)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Body is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Expected an OTLP ExportTraceServiceRequest object.")
    return data


def _service_name(resource: Any) -> str:
    if not isinstance(resource, dict):
        return ""
    for item in resource.get("attributes") or []:
        if isinstance(item, dict) and item.get("key") == "service.name":
            value = item.get("value") or {}
            return str(value.get("stringValue") or "") if isinstance(value, dict) else ""
    return ""


def _group_spans(payload: dict[str, Any]) -> dict[str, tuple[str, list[dict[str, Any]]]]:
    """trace id -> (service name, spans), in document order."""
    groups: dict[str, tuple[str, list[dict[str, Any]]]] = {}
    resource_spans = payload.get("resourceSpans")
    if not isinstance(resource_spans, list):
        raise HTTPException(status_code=400, detail="Missing 'resourceSpans'.")
    for rs in resource_spans:
        if not isinstance(rs, dict):
            continue
        service = _service_name(rs.get("resource"))
        for ss in rs.get("scopeSpans") or rs.get("instrumentationLibrarySpans") or []:
            if not isinstance(ss, dict):
                continue
            for span in ss.get("spans") or []:
                if not isinstance(span, dict):
                    continue
                trace_id = str(span.get("traceId") or "")
                if not trace_id:
                    continue
                groups.setdefault(trace_id, (service, []))[1].append(span)
    return groups


class OtlpIngest:
    """Buffers spans and turns each completed trace into a stored run."""

    def __init__(
        self,
        *,
        db: Store,
        analyze: Callable[..., Any],
        record_fingerprints: Callable[..., None],
        buffer: SpanBuffer | None = None,
        analysis_timeout: float = 0.0,
    ) -> None:
        self.db = db
        self.analyze = analyze
        #: Seconds one trace may spend in analysis; 0 = no budget.
        self.analysis_timeout = analysis_timeout
        self.record_fingerprints = record_fingerprints
        self.buffer = buffer or SpanBuffer()
        self._timer: threading.Timer | None = None
        self._timer_lock = threading.Lock()
        self._skipped_lock = threading.Lock()
        self._skipped: dict[str, dict[str, int]] = {}

    def build_trace(self, entry: _Pending) -> Trace:
        return trace_from_spans(
            {"resourceSpans": [{"scopeSpans": [{"spans": entry.spans}]}]},
            run_id=f"otlp_{entry.trace_id}"[:80],
            agent_name=entry.service or "otel_agent",
        )

    def skipped_counts(self, project_id: str) -> dict[str, int]:
        """Skipped trace counts for one project, by exception class name."""
        with self._skipped_lock:
            return dict(self._skipped.get(project_id, {}))

    def _record_skip(
        self,
        project_id: str,
        exc: BaseException,
        batch_skipped: dict[str, dict[str, int]] | None,
    ) -> None:
        reason = type(exc).__name__
        log.warning("OTLP trace skipped for project %s: %s", project_id, reason)
        with self._skipped_lock:
            counts = self._skipped.setdefault(project_id, {})
            counts[reason] = counts.get(reason, 0) + 1
        if batch_skipped is not None:
            batch_counts = batch_skipped.setdefault(project_id, {})
            batch_counts[reason] = batch_counts.get(reason, 0) + 1

    def finalize(
        self,
        *,
        everything: bool = False,
        skipped: dict[str, dict[str, int]] | None = None,
    ) -> list[dict[str, Any]]:
        """Analyse and store every trace that is ready; return the runs."""
        runs: list[dict[str, Any]] = []
        for entry in self.buffer.take_complete(everything=everything):
            project = self.db.get_project(entry.project_id)
            if not project:
                continue  # the project was deleted while its spans were held
            try:
                trace = self.build_trace(entry)
                if not trace.events:
                    continue  # spans with nothing an agent emitted (HTTP, DB spans)
                owner_id = str(project.get("owner_id") or "")
                payload = {**(project.get("config") or {}), "trace": trace.to_dict()}
                # A budget per trace, not per request: the traces finalized by
                # one request may belong to several projects, and one of them
                # running long must not use up the time of the others.
                with analysis_budget(self.analysis_timeout):
                    result = self.analyze(
                        payload, project_name=project["name"], store=self.db, owner_id=owner_id
                    )
            except Exception as exc:  # noqa: BLE001 - one bad trace must not block the others
                self._record_skip(entry.project_id, exc, skipped)
                continue
            self.db.record_api_usage(project["id"], "/v1/traces")
            self.db.meter_usage(owner_id, "/v1/traces")
            run = self.db.create_run(
                project["id"], result.to_dict(), source="otlp", label=entry.trace_id[:16]
            )
            self.record_fingerprints(self.db, run, result.findings)
            runs.append(run)
        return runs

    def arm_timer(self) -> None:
        """Make sure traces with no root span are still analysed once idle."""
        with self._timer_lock:
            if self._timer is not None and self._timer.is_alive():
                return
            if not len(self.buffer):
                return
            timer = threading.Timer(max(self.buffer.idle_seconds, 0.05) + 0.05, self._on_timer)
            timer.daemon = True
            self._timer = timer
            timer.start()

    def _on_timer(self) -> None:
        try:
            self.finalize()
        finally:
            with self._timer_lock:
                self._timer = None
            self.arm_timer()


def register_otlp_routes(
    app: Any,
    *,
    db: Store,
    analyze: Callable[..., Any],
    enforce_quota: Callable[[str], None],
    record_fingerprints: Callable[..., None],
    buffer: SpanBuffer | None = None,
    max_decoded_bytes: int = 0,
    too_large_detail: str = "",
    analysis_timeout: float = 0.0,
) -> OtlpIngest:
    """``max_decoded_bytes`` is the analysis size cap, applied to the body
    after decompression (0 = only :data:`MAX_DECODED_BYTES`)."""
    ingest = OtlpIngest(
        db=db, analyze=analyze, record_fingerprints=record_fingerprints, buffer=buffer,
        analysis_timeout=analysis_timeout,
    )
    max_decoded = min(max_decoded_bytes, MAX_DECODED_BYTES) if max_decoded_bytes > 0 \
        else MAX_DECODED_BYTES
    # Exporters send many small batches; this guards the pipeline against a
    # runaway one without throttling a normal agent.
    limiter = RateLimiter(max_attempts=1200, window=60.0)

    @app.post("/v1/traces", include_in_schema=True, tags=["otlp"])
    async def otlp_traces(request: Request) -> Response:
        """Receive OTLP/HTTP spans; store one privacy run per completed trace."""
        api_key = request.headers.get("x-agentleak-key", "").strip()
        if not api_key:
            auth = request.headers.get("authorization", "")
            if auth.lower().startswith("bearer "):
                api_key = auth[7:].strip()
        if not api_key:
            raise HTTPException(
                status_code=401,
                detail="Send the project key in the x-agentleak-key header (or Authorization: Bearer).",
            )
        if not limiter.hit(api_key):
            raise HTTPException(status_code=429, detail="Too many OTLP requests for this API key.")
        project = db.get_project_by_apikey(api_key)
        if not project:
            raise HTTPException(status_code=401, detail="Invalid API key.")
        enforce_quota(str(project.get("owner_id") or ""))

        content_type = request.headers.get("content-type", "application/json")
        payload = _decode_body(
            await request.body(), content_type, request.headers.get("content-encoding", ""),
            max_decoded=max_decoded,
            too_large_detail=too_large_detail or "Decompressed body is too large.",
        )
        rejected = 0
        for trace_id, (service, spans) in _group_spans(payload).items():
            rejected += ingest.buffer.add(project["id"], trace_id, spans, service)
        # The analysis is CPU work: off the event loop, so that other requests
        # are served while it runs.
        skipped: dict[str, dict[str, int]] = {}
        await run_in_threadpool(ingest.finalize, skipped=skipped)
        ingest.arm_timer()

        if content_type.split(";")[0].strip().lower() in PROTOBUF_TYPES:
            # An empty ExportTraceServiceResponse is zero bytes on the wire.
            # (A partial success cannot be expressed without building the
            # message; refused spans are reported to JSON clients below.)
            return Response(content=b"", media_type="application/x-protobuf")
        body: dict[str, Any] = {}
        reasons = skipped.get(project["id"], {})
        n_skipped = sum(reasons.values())
        messages: list[str] = []
        partial: dict[str, Any] = {}
        if rejected:
            partial["rejectedSpans"] = rejected
            messages.append("span buffer full for this trace or this server")
        if n_skipped > 0:
            detail = ", ".join(f"{name}={count}" for name, count in sorted(reasons.items()))
            messages.append(f"{n_skipped} trace(s) skipped: {detail}")
        if messages:
            partial["errorMessage"] = "; ".join(messages)
            body["partialSuccess"] = partial
        return JSONResponse(body)

    return ingest


__all__ = ["OtlpIngest", "SpanBuffer", "register_otlp_routes"]
