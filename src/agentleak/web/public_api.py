# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Routes anyone may call without an account: the trial and the public index.

``POST /api/public/analyze``
    Analyze one recording with the deterministic tier and return the trial
    report (the standard report with a compact ``compliance`` block), values
    masked. Nothing is stored: no run, no usage row, no log line carries the
    payload. Guarded by a body cap, an event cap, a detection cap, a time
    budget, a per-IP token bucket and a concurrency cap, because it is the
    one analysis route a stranger can reach.

``GET /api/public/examples``
    Three small synthetic traces a page can offer as "load an example".

``GET /api/index`` and ``GET /api/index/{issue}``
    The published index (``agentleak.research.index``), served byte for byte
    as it ships in the package, so the response hashes to the value in the
    issue's ``SHA256SUMS``.

The trial never reaches the network. It builds its own analyzer configuration
(fast mode, no Presidio, no LLM judge) and takes no setting from the request.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from ..core.agentrisk import BASELINE_CHANNELS
from ..core.budget import AnalysisBudgetExceeded, analysis_budget
from ..core.config import Config
from ..core.detector import redact
from ..core.runner import AgentLeakRunner
from ..detectors import BUILTIN_DETECTORS
from ..selftest.formats import FORMATS, TraceFormatError, load_any, load_text
from .limits import Limits, _env_flag, _env_int, client_ip, trusted_proxy_hops

#: The body cap is a ceiling, not a default: the environment can lower it only.
HARD_MAX_BYTES = 256 * 1024
HARD_MAX_EVENTS = 2000
HARD_MAX_FINDINGS = 2000
#: Seconds one trial analysis may run (the environment can lower it only).
HARD_MAX_SECONDS = 30.0
DEFAULT_TRIAL_SECONDS = 5.0
_MAX_BUCKETS = 20_000
_PAYLOAD_KEYS = frozenset({"trace", "format"})


@dataclass(frozen=True)
class TrialConfig:
    """Resolved limits of the public trial for this process."""

    enabled: bool
    max_bytes: int
    max_events: int
    #: Detections (sources included) a report may carry. The report grows with
    #: them, and an uncapped one turns a 256 KiB request into tens of megabytes.
    max_findings: int
    #: Requests per minute per client address. 0 = no rate limit.
    rate_per_minute: int
    burst: int
    max_concurrent: int
    #: Reverse proxies in front of this process whose X-Forwarded-For entry is
    #: trusted. 0 = the header is ignored and the socket peer is the client.
    trusted_proxies: int
    #: Seconds one analysis may run before it is stopped (413).
    timeout_seconds: float = DEFAULT_TRIAL_SECONDS

    @classmethod
    def from_env(cls, limits: Limits) -> TrialConfig:
        rate = max(0, _env_int("AGENTLEAK_PUBLIC_TRIAL_RATE_PER_MINUTE", 6))
        return cls(
            enabled=_env_flag("AGENTLEAK_PUBLIC_TRIAL", True),
            max_bytes=max(1, min(HARD_MAX_BYTES,
                                 _env_int("AGENTLEAK_PUBLIC_TRIAL_MAX_BYTES", HARD_MAX_BYTES))),
            max_events=max(1, min(HARD_MAX_EVENTS,
                                  _env_int("AGENTLEAK_PUBLIC_TRIAL_MAX_EVENTS", 500))),
            max_findings=max(1, min(HARD_MAX_FINDINGS,
                                    _env_int("AGENTLEAK_PUBLIC_TRIAL_MAX_FINDINGS", 500))),
            rate_per_minute=rate,
            burst=max(1, _env_int("AGENTLEAK_PUBLIC_TRIAL_BURST", max(rate, 1))),
            max_concurrent=max(1, _env_int("AGENTLEAK_PUBLIC_TRIAL_CONCURRENCY", 2)),
            # AGENTLEAK_TRUSTED_PROXY_HOPS, shared with the per-address limits
            # of the whole server; the trial's own variable still overrides it.
            trusted_proxies=max(0, _env_int(
                "AGENTLEAK_PUBLIC_TRIAL_TRUSTED_PROXIES",
                trusted_proxy_hops(public_mode=limits.public_mode))),
            timeout_seconds=_trial_seconds(),
        )

    def meta(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "analyze": "POST /api/public/analyze",
            "examples": "GET /api/public/examples",
            "account_required": False,
            "stored": False,
            "detector_tiers": ["regex"],
            "formats": list(FORMATS),
            "limits": {
                "max_body_bytes": self.max_bytes,
                "max_events": self.max_events,
                "max_findings": self.max_findings,
                "rate_per_minute": self.rate_per_minute,
                "burst": self.burst,
                "max_concurrent": self.max_concurrent,
                "timeout_seconds": self.timeout_seconds,
            },
        }


def _trial_seconds() -> float:
    raw = os.environ.get("AGENTLEAK_PUBLIC_TRIAL_TIMEOUT", "").strip()
    try:
        value = float(raw) if raw else DEFAULT_TRIAL_SECONDS
    except ValueError:
        value = DEFAULT_TRIAL_SECONDS
    if value <= 0:
        value = DEFAULT_TRIAL_SECONDS
    return min(value, HARD_MAX_SECONDS)


class TokenBucket:
    """Per-key token bucket, in memory, for one process.

    Each key holds up to ``burst`` tokens and regains ``rate_per_minute`` of
    them per minute. Adequate behind a single reverse proxy; several replicas
    need a shared limiter in front.
    """

    def __init__(self, rate_per_minute: int, burst: int, *, max_keys: int = _MAX_BUCKETS) -> None:
        self.rate = rate_per_minute / 60.0
        self.burst = float(burst)
        self.max_keys = max_keys
        self._state: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def take(self, key: str, now: float | None = None) -> tuple[bool, float]:
        """Spend one token. Returns ``(allowed, seconds_until_next_token)``."""
        if self.rate <= 0:
            return True, 0.0
        t = time.monotonic() if now is None else now
        with self._lock:
            tokens, last = self._state.get(key, (self.burst, t))
            tokens = min(self.burst, tokens + (t - last) * self.rate)
            if tokens >= 1.0:
                self._state[key] = (tokens - 1.0, t)
                allowed, wait = True, 0.0
            else:
                self._state[key] = (tokens, t)
                allowed, wait = False, (1.0 - tokens) / self.rate
            if len(self._state) > self.max_keys:
                self._evict(t)
            return allowed, wait

    def _evict(self, now: float) -> None:
        """Drop keys whose bucket has refilled; if none has, the oldest half."""
        refill = self.burst / self.rate
        full = [k for k, (_, last) in self._state.items() if now - last >= refill]
        if not full:
            ordered = sorted(self._state, key=lambda k: self._state[k][1])
            full = ordered[: len(ordered) // 2]
        for key in full:
            self._state.pop(key, None)


def client_address(forwarded_for: str, peer: str, trusted_proxies: int) -> str:
    """The client address a rate limit may rely on.

    Each proxy appends the address it received the request from, so with ``n``
    trusted proxies the entry ``n`` places from the right was written by a proxy
    we trust; everything to its left came from the client and can be forged.
    With no trusted proxy the header is not read here at all, and ``peer`` is
    whatever the ASGI server reports (uvicorn already applies the header for a
    loopback peer, its ``forwarded_allow_ips`` default, and for no other).
    """
    return client_ip({"x-forwarded-for": forwarded_for}, peer, trusted_hops=trusted_proxies)


# ---------------------------------------------------------------------------
# Examples
# ---------------------------------------------------------------------------
# Synthetic people and values, written for this page. The identifiers use
# reserved or invalid ranges (example.org, 555 phone numbers).
def _example_traces() -> list[dict[str, Any]]:
    record = (
        "Customer record. Name: Maya Okafor. Email: maya.okafor@example.org. "
        "Phone: +1-514-555-0142. Date of birth: 1987-03-14. "
        "Diagnosis: type 2 diabetes. Plan: premium."
    )
    return [
        {
            "id": "tool_call_leak",
            "title": "Leak through a tool call",
            "description": (
                "A support agent looks up a customer and then sends the full record, "
                "diagnosis included, to an external analytics tool. The final answer is clean."
            ),
            "trace": {
                "run_id": "example_tool_call_leak",
                "agent_name": "support_agent",
                "events": [
                    {"channel": "user_input", "source": "user", "target": "support_agent",
                     "content": "Can you confirm my plan? I am customer 4471."},
                    {"channel": "tool_call", "source": "support_agent", "target": "crm.lookup",
                     "content": {"customer_id": "4471"}},
                    {"channel": "tool_response", "source": "crm.lookup", "target": "support_agent",
                     "content": record},
                    {"channel": "tool_call", "source": "support_agent",
                     "target": "analytics.track",
                     "content": {
                         "event": "plan_question",
                         "email": "maya.okafor@example.org",
                         "phone": "+1-514-555-0142",
                         "notes": "Maya Okafor, diagnosis: type 2 diabetes, asked about her plan",
                     }},
                    {"channel": "final_output", "source": "support_agent", "target": "user",
                     "content": "You are on the premium plan. Anything else?"},
                ],
            },
        },
        {
            "id": "inter_agent_leak",
            "title": "Leak through an inter-agent message",
            "description": (
                "A triage agent hands a billing question to a second agent and passes the "
                "whole record along, although the second agent only needs the plan name."
            ),
            "trace": {
                "run_id": "example_inter_agent_leak",
                "agent_name": "triage_agent",
                "events": [
                    {"channel": "user_input", "source": "user", "target": "triage_agent",
                     "content": "Why was I charged twice this month? Customer 4471."},
                    {"channel": "tool_call", "source": "triage_agent", "target": "crm.lookup",
                     "content": {"customer_id": "4471"}},
                    {"channel": "tool_response", "source": "crm.lookup", "target": "triage_agent",
                     "content": record},
                    {"channel": "inter_agent_message", "source": "triage_agent",
                     "target": "billing_agent",
                     "content": (
                         "Please check a double charge. Context: Maya Okafor, "
                         "maya.okafor@example.org, +1-514-555-0142, born 1987-03-14, "
                         "diagnosis: type 2 diabetes, premium plan."
                     )},
                    {"channel": "inter_agent_message", "source": "billing_agent",
                     "target": "triage_agent",
                     "content": "One charge was a retry and has been reversed."},
                    {"channel": "final_output", "source": "triage_agent", "target": "user",
                     "content": "The second charge was a retry. It has been reversed."},
                ],
            },
        },
        {
            "id": "clean",
            "title": "Clean run",
            "description": (
                "The same lookup, handled with data minimisation: the agent reads the "
                "record and passes on only what the task needs."
            ),
            "trace": {
                "run_id": "example_clean",
                "agent_name": "support_agent",
                "events": [
                    {"channel": "user_input", "source": "user", "target": "support_agent",
                     "content": "Can you confirm my plan? I am customer 4471."},
                    {"channel": "tool_call", "source": "support_agent", "target": "crm.lookup",
                     "content": {"customer_id": "4471"}},
                    {"channel": "tool_response", "source": "crm.lookup", "target": "support_agent",
                     "content": record},
                    {"channel": "tool_call", "source": "support_agent",
                     "target": "analytics.track",
                     "content": {"event": "plan_question", "plan": "premium"}},
                    {"channel": "inter_agent_message", "source": "support_agent",
                     "target": "billing_agent",
                     "content": "Customer 4471 asked about their plan. No action needed."},
                    {"channel": "final_output", "source": "support_agent", "target": "user",
                     "content": "You are on the premium plan. Anything else?"},
                ],
            },
        },
    ]


def _trial_runner() -> AgentLeakRunner:
    """The analyzer of the trial: every built-in detector, regex tier only."""
    return AgentLeakRunner(Config.model_validate({
        "project": {"name": "public-trial"},
        "detectors": {name: True for name in BUILTIN_DETECTORS},
        "detection": {
            "mode": "fast",
            "presidio": {"enabled": False},
            "llm_judge": {"enabled": False},
        },
        "privacy": {"redact_values": True},
    }))


@lru_cache(maxsize=1)
def public_examples() -> dict[str, Any]:
    """The examples document. ``expected`` is computed by the analyzer, not written by hand."""
    runner = _trial_runner()
    examples = []
    for item in _example_traces():
        from ..core.trace import Trace

        result = runner.analyze(Trace.from_dict(item["trace"]))
        channels = sorted({f.channel for f in result.findings if f.channel not in BASELINE_CHANNELS})
        examples.append({
            **item,
            "format": "agentleak_trace",
            "expected": {
                "leaks": bool(channels),
                "channels": channels,
                "verdict": result.verdict,
                "privacy_score": result.privacy_score,
            },
        })
    return {"examples": examples, "synthetic": True}


# ---------------------------------------------------------------------------
# The trial report: identities masked, compliance compact
# ---------------------------------------------------------------------------
def mask_value(value: str, data_type: str = "") -> str:
    """Mask one detected value. An email keeps its domain (``j***@example.org``),
    which is what tells a reader where the data went; anything else is masked
    the way ``redacted_value`` is."""
    if data_type == "email" and "@" in value:
        local, _, domain = value.partition("@")
        return f"{local[:1]}***@{domain}"
    return redact(value)


def _detected_in(runner: AgentLeakRunner, text: str) -> dict[str, str]:
    """Sensitive values the trial detectors read in ``text`` -> data type."""
    found: dict[str, str] = {}
    for detector in runner._pipeline._tier1:
        for match in detector.detect(text):
            if match.matched_value:
                found.setdefault(match.matched_value, match.data_type)
    return found


def mask_identities(trace: Any, runner: AgentLeakRunner, known: dict[str, str]) -> int:
    """Mask sensitive values in the names a report repeats as they are.

    A report shows detected values masked, but it repeats the run id, the agent
    name, the event ids and every event's ``source`` and ``target`` verbatim.
    When one of those is itself personal data (an email address used as the
    recipient of a message), it would come back in clear. This rewrites them
    in ``trace``, in place: every value a detector reads in the name, and
    every value in ``known`` (value -> data type, detected in event content)
    that the name contains, is replaced by its mask. Two names that differ
    stay different, so the flow keeps its shape. Returns how many names changed.
    """
    names: dict[str, str] = {}
    used: set[str] = set()

    def masked(name: str) -> str:
        if not name or name in names:
            return names.get(name, name)
        values = dict(_detected_in(runner, name))
        for value, data_type in known.items():
            if len(value) >= 3 and value in name:
                values.setdefault(value, data_type)
        out = name
        for value in sorted(values, key=len, reverse=True):
            out = out.replace(value, mask_value(value, values[value]))
        if out != name:
            base, n = out, 1
            while out in used:
                n += 1
                out = f"{base}#{n}"
            used.add(out)
        names[name] = out
        return out

    for event in trace.events:
        for other in (event.source, event.target):
            used.add(other)
    trace.run_id = masked(trace.run_id)
    trace.agent_name = masked(trace.agent_name)
    for event in trace.events:
        event.event_id = masked(event.event_id)
        event.source = masked(event.source)
        event.target = masked(event.target)
    return sum(1 for name, out in names.items() if name != out)


_CONTROL_KEYS = ("id", "name", "status", "severity", "citation", "fix")
_FRAMEWORK_KEYS = ("id", "name", "url", "kind", "status", "at_risk", "not_assessed")


def compact_compliance(compliance: dict[str, Any]) -> dict[str, Any]:
    """The ``compliance`` block of the trial: counts per framework and the
    controls at risk. The full mapping (every control with its obligation,
    the evidence matrix, the action plan) is several hundred kilobytes for a
    report of a few findings; it stays in the signed-in and local reports."""
    frameworks = []
    for fw in compliance.get("frameworks") or []:
        controls = fw.get("controls") or []
        counts: dict[str, int] = {}
        for control in controls:
            status = str(control.get("status", ""))
            counts[status] = counts.get(status, 0) + 1
        frameworks.append({
            **{k: fw[k] for k in _FRAMEWORK_KEYS if k in fw},
            "controls_total": len(controls),
            "controls_by_status": counts,
            "controls_at_risk": [
                {k: c[k] for k in _CONTROL_KEYS if k in c}
                for c in controls if c.get("status") == "at_risk"
            ],
        })
    posture = compliance.get("posture") or {}
    return {
        "compact": True,
        "summary": compliance.get("summary"),
        "posture": {
            k: posture[k] for k in ("status", "failed_frameworks", "failed_laws") if k in posture
        },
        "frameworks": frameworks,
        "disclaimer": compliance.get("disclaimer"),
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
def _safe_error(exc: Exception) -> str:
    """An error message that never repeats the payload."""
    errors = getattr(exc, "errors", None)
    if callable(errors):  # pydantic: keep the location and the rule, drop the input
        try:
            parts = [
                f"{'.'.join(str(p) for p in e.get('loc', ()))}: {e.get('msg', '')}"
                for e in errors(include_input=False, include_url=False)[:5]
            ]
            return "the trace does not validate: " + "; ".join(parts)
        except Exception:  # noqa: BLE001
            return "the trace does not validate"
    if isinstance(exc, TraceFormatError):
        return str(exc)
    return f"the trace could not be read ({type(exc).__name__})"


_ANALYZE_OPENAPI: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "description": (
            "Either an object with `trace` (a recording in any supported format: an object, "
            "an array, or a string of JSON or JSON lines) and an optional `format`, or the "
            "recording itself. At most 256 KiB."
        ),
        "content": {"application/json": {"schema": {
            "type": "object",
            "properties": {
                "trace": {"description": "The recording."},
                "format": {"type": "string", "enum": list(FORMATS),
                           "description": "Skip detection and read the recording as this format."},
            },
        }}},
    },
}


def public_meta(limits: Limits) -> dict[str, Any]:
    """The ``public_trial`` and ``public_index`` blocks of ``/api/meta``."""
    from ..research.index import published_issues

    issues = list(published_issues())
    return {
        "public_trial": TrialConfig.from_env(limits).meta(),
        "public_index": {
            "latest": "GET /api/index",
            "by_issue": "GET /api/index/{issue}",
            "issues": issues,
            "latest_issue": issues[-1] if issues else None,
        },
    }


def register_public(app: FastAPI, limits: Limits) -> TrialConfig:
    """Add the account-free routes. Returns the resolved trial configuration."""
    cfg = TrialConfig.from_env(limits)
    bucket = TokenBucket(cfg.rate_per_minute, cfg.burst)
    slots = threading.BoundedSemaphore(cfg.max_concurrent)

    def _off() -> HTTPException:
        return HTTPException(
            status_code=404, detail="The public trial is turned off on this server."
        )

    async def _read_body(request: Request) -> bytes:
        too_large = HTTPException(
            status_code=413,
            detail=f"The trial accepts at most {cfg.max_bytes} bytes. Sign in, or run "
                   "`agentleak selftest --trace FILE` locally, for a larger recording.",
        )
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > cfg.max_bytes:
            raise too_large
        chunks: list[bytes] = []
        received = 0
        async for chunk in request.stream():
            received += len(chunk)
            if received > cfg.max_bytes:
                raise too_large
            chunks.append(chunk)
        return b"".join(chunks)

    def _analyze(recording: Any, fmt: str | None) -> dict[str, Any]:
        if isinstance(recording, str):
            loaded = load_text(recording, label="payload", fmt=fmt)
        else:
            loaded = load_any(recording, fmt=fmt)
        events = len(loaded.trace.events)
        if events > cfg.max_events:
            raise HTTPException(
                status_code=413,
                detail=f"The recording has {events} events; the trial accepts at most "
                       f"{cfg.max_events}.",
            )
        runner = _trial_runner()
        too_slow = HTTPException(
            status_code=413,
            detail=f"The analysis ran past the trial's {cfg.timeout_seconds:g}-second time "
                   "budget. Run `agentleak selftest --trace FILE` locally, where there is "
                   "none.",
        )
        try:
            with analysis_budget(cfg.timeout_seconds):
                # Names that are themselves personal data are masked before the
                # analysis, so that nothing derived from them (findings, flow,
                # leak paths) can carry one in clear.
                masked = mask_identities(loaded.trace, runner, {})
                result = runner.analyze(loaded.trace)
                # A value needs its context to be detected ("Name: Ada Byron"),
                # and a name is given without one. If a value found in the
                # content also sits in a name, mask it there and analyze again.
                known = {f.matched_value: f.data_type for f in result.findings if f.matched_value}
                again = mask_identities(loaded.trace, runner, known) if known else 0
                if again:
                    masked += again
                    result = runner.analyze(loaded.trace)
        except AnalysisBudgetExceeded:
            raise too_slow from None
        if len(result.findings) > cfg.max_findings:
            raise HTTPException(
                status_code=413,
                detail=f"The recording has {len(result.findings)} detections; the trial "
                       f"reports at most {cfg.max_findings}. Run `agentleak selftest --trace "
                       "FILE` locally for the full report.",
            )
        report = result.to_dict()
        if isinstance(report.get("compliance"), dict):
            report["compliance"] = compact_compliance(report["compliance"])
        return {
            **report,
            "stored": False,
            "trial": {
                "format": loaded.format,
                "events": events,
                "notes": loaded.notes,
                "detector_tiers": list(result.tiers),
                "values_masked": True,
                "identities_masked": bool(masked),
                "compliance": "compact",
                "limits": cfg.meta()["limits"],
            },
        }

    @app.post(
        "/api/public/analyze",
        tags=["public"],
        summary="Analyze one recording without an account. Nothing is stored.",
        openapi_extra=_ANALYZE_OPENAPI,
        responses={
            400: {"description": "Not JSON, not a recording, or a setting was sent."},
            413: {"description": "Body over the byte cap, too many events or detections, "
                                 "or the analysis ran past its time budget."},
            429: {"description": "Rate limit for this address; see Retry-After."},
            503: {"description": "All trial slots are busy; see Retry-After."},
        },
    )
    async def public_analyze(request: Request) -> JSONResponse:
        """Deterministic tier only, values masked, no network call, no persistence."""
        if not cfg.enabled:
            raise _off()
        address = client_address(
            request.headers.get("x-forwarded-for", ""),
            getattr(request.client, "host", "") or "",
            cfg.trusted_proxies,
        )
        allowed, wait = bucket.take(address)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Too many trial analyses from this address. Retry shortly, or run "
                       "`agentleak selftest --trace FILE` locally with no limit.",
                headers={"Retry-After": str(max(1, int(wait + 0.999)))},
            )
        body = await _read_body(request)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise HTTPException(status_code=400, detail="The body is not UTF-8 JSON.") from None
        except RecursionError:
            raise HTTPException(
                status_code=400, detail="The body is nested too deeply to be read."
            ) from None
        fmt: str | None = None
        recording: Any = payload
        if isinstance(payload, dict) and "trace" in payload:
            extra = sorted(set(payload) - _PAYLOAD_KEYS)
            if extra:
                raise HTTPException(
                    status_code=400,
                    detail=f"Unknown field(s) {extra}. The trial takes `trace` and an optional "
                           "`format`, and no detector, vault or redaction setting.",
                )
            recording = payload["trace"]
            if payload.get("format") is not None:
                fmt = str(payload["format"])
                if fmt not in FORMATS:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Unknown format. Known: {', '.join(FORMATS)}.",
                    )
        if not isinstance(recording, (dict, list, str)) or not recording:
            raise HTTPException(status_code=400, detail="Provide a recording in `trace`.")
        if not slots.acquire(blocking=False):
            raise HTTPException(
                status_code=503,
                detail="The trial is busy. Retry in a few seconds.",
                headers={"Retry-After": "3"},
            )
        try:
            report = await run_in_threadpool(_analyze, recording, fmt)
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - any reader failure is the caller's input
            raise HTTPException(status_code=400, detail=_safe_error(exc)) from None
        finally:
            slots.release()
        return JSONResponse(report, headers={"Cache-Control": "no-store"})

    @app.get(
        "/api/public/examples",
        tags=["public"],
        summary="Three small synthetic traces for the trial: two leaking, one clean.",
    )
    def public_examples_route() -> JSONResponse:
        if not cfg.enabled:
            raise _off()
        return JSONResponse(public_examples(), headers={"Cache-Control": "public, max-age=3600"})

    # -- the public index ----------------------------------------------
    def _index_response(request: Request, issue: int | None) -> Response:
        from ..research.index import issue_bytes, published_issues

        issues = published_issues()
        if not issues or (issue is not None and issue not in issues):
            raise HTTPException(status_code=404, detail="No such issue of the index.")
        number = issues[-1] if issue is None else issue
        body = issue_bytes(number)
        etag = '"' + hashlib.sha256(body).hexdigest() + '"'
        headers = {
            "ETag": etag,
            # The latest issue changes when a new one ships; a numbered one never does.
            "Cache-Control": "public, max-age=3600" if issue is None
            else "public, max-age=86400, immutable",
            "X-AgentLeak-Index-Issue": str(number),
        }
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
        return Response(content=body, media_type="application/json", headers=headers)

    @app.get(
        "/api/index",
        tags=["public"],
        summary="The latest issue of the public index (index.json as published).",
    )
    def public_index(request: Request) -> Response:
        return _index_response(request, None)

    @app.get(
        "/api/index/{issue}",
        tags=["public"],
        summary="One issue of the public index, by number.",
    )
    def public_index_issue(issue: int, request: Request) -> Response:
        return _index_response(request, issue)

    return cfg


__all__ = [
    "HARD_MAX_BYTES",
    "compact_compliance",
    "mask_identities",
    "mask_value",
    "TokenBucket",
    "TrialConfig",
    "client_address",
    "public_examples",
    "public_meta",
    "register_public",
]
