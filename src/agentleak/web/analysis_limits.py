# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Cost limits for the endpoints that analyze content sent by a client.

The global request limit (``AGENTLEAK_MAX_BODY_BYTES``, 32 MiB) is sized for a
source archive upload. Analysis time grows with the size of the text, so the
analysis endpoints get two limits of their own on a shared server:

* a body size cap, ``AGENTLEAK_MAX_ANALYSIS_BYTES`` (default 2 MiB);
* a time budget for the analysis of one request,
  ``AGENTLEAK_ANALYSIS_TIMEOUT`` in seconds (default 30).

Both answer HTTP 413 with a message that names the limit and points to the
CLI, which has neither. Local mode (``agentleak serve --local``) turns both
off unless the variables are set. ``0`` turns a limit off.

Three groups of routes are bounded here (``docs/platform.md`` lists them):

* :data:`ANALYSIS_PATHS`: size cap and one time budget for the request;
* :data:`CAPPED_PATHS`: size cap only. Their body is a small instruction, and
  the analyses they start each get their own budget (:meth:`AnalysisLimits.budgeted`);
* :data:`SCAN_PATHS`: source scans. They keep the global size limit (an
  archive is larger than a trace) and get a time budget of their own,
  ``AGENTLEAK_CODE_SCAN_TIMEOUT`` (default 120).

A request stopped by a budget is answered 413 whatever the endpoint catches,
and a body nested too deeply to read is answered 400, by the two exception
handlers :func:`install_analysis_limits` registers.

The time budget is cooperative (:mod:`agentleak.core.budget`): the analysis
stops itself between two units of work, in its own thread, so nothing keeps
running after the response. It can overrun by the unit in progress, which the
size cap keeps short.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..core.budget import (
    AnalysisBudgetExceeded,
    analysis_budget,
    close_budget,
    current_budget,
    open_budget,
)

MAX_BYTES_ENV = "AGENTLEAK_MAX_ANALYSIS_BYTES"
TIMEOUT_ENV = "AGENTLEAK_ANALYSIS_TIMEOUT"
SCAN_TIMEOUT_ENV = "AGENTLEAK_CODE_SCAN_TIMEOUT"

DEFAULT_MAX_BYTES = 2 * 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_SCAN_TIMEOUT_SECONDS = 120.0

_LOCAL_HINT = (
    "To analyze it without this limit, run AgentLeak on your own machine: "
    "`pip install agentleak`, then `agentleak run --trace FILE`."
)

#: Endpoints whose cost is the analysis of a client-supplied trace, scenario
#: or record set. Source-archive uploads (code scans) are not in this list:
#: they keep the global limit, and the scanner bounds its own input.
ANALYSIS_PATHS = re.compile(
    r"^(?:"
    r"/api/analyze"
    r"|/api/trace/read"
    r"|/api/report/[^/]+"
    r"|/api/selftest(?:-header)?"
    r"|/api/agent/(?:selftest|improve)"
    r"|/api/projects/[^/]+/runs"
    r"|/api/scenarios"
    r"|/api/benchmarks/[^/]+/evaluate"
    r"|/v1/traces"
    r")/?$"
)
#: Endpoints that start work from a short instruction (which scenario, which
#: decision). The size cap applies; the analyses they run are budgeted one by
#: one, because a model call between two of them may take minutes.
CAPPED_PATHS = re.compile(
    r"^(?:"
    r"/api/projects/[^/]+/(?:redteam|execute)"
    r"|/api/benchmarks/live/.+"
    r"|/api/scenario-packs/[^/]+/import"
    r"|/api/runs/[^/]+/triage"
    r")/?$"
)
#: Source scans: global size limit, their own time budget.
SCAN_PATHS = re.compile(r"^(?:/api/projects/[^/]+/code-scan|/api/agent/code)/?$")
_BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})


def is_analysis_request(method: str, path: str) -> bool:
    return method.upper() in _BODY_METHODS and bool(ANALYSIS_PATHS.match(path))


def request_bounds(method: str, path: str) -> str | None:
    """Which group a request belongs to: ``"analysis"``, ``"capped"``,
    ``"scan"`` or ``None`` (not bounded here)."""
    if method.upper() not in _BODY_METHODS:
        return None
    if ANALYSIS_PATHS.match(path):
        return "analysis"
    if CAPPED_PATHS.match(path):
        return "capped"
    if SCAN_PATHS.match(path):
        return "scan"
    return None


def _env_number(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value >= 0 else default


@dataclass(frozen=True)
class AnalysisLimits:
    """Resolved limits; ``0`` means "no limit of this kind"."""

    max_bytes: int = DEFAULT_MAX_BYTES
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    scan_timeout_seconds: float = DEFAULT_SCAN_TIMEOUT_SECONDS

    @classmethod
    def from_env(cls, *, local_mode: bool = False) -> AnalysisLimits:
        # A single-user loopback install analyzes its owner's own traces:
        # no limit unless one is asked for.
        return cls(
            max_bytes=int(_env_number(MAX_BYTES_ENV, 0 if local_mode else DEFAULT_MAX_BYTES)),
            timeout_seconds=_env_number(TIMEOUT_ENV, 0.0 if local_mode else DEFAULT_TIMEOUT_SECONDS),
            scan_timeout_seconds=_env_number(
                SCAN_TIMEOUT_ENV, 0.0 if local_mode else DEFAULT_SCAN_TIMEOUT_SECONDS
            ),
        )

    @property
    def enabled(self) -> bool:
        return self.max_bytes > 0 or self.timeout_seconds > 0 or self.scan_timeout_seconds > 0

    def too_large_detail(self) -> str:
        return (
            f"Analysis request body over the {self.max_bytes}-byte limit "
            f"({MAX_BYTES_ENV}). {_LOCAL_HINT}"
        )

    def too_slow_detail(self, seconds: float | None = None, env: str = TIMEOUT_ENV) -> str:
        seconds = self.timeout_seconds if seconds is None else seconds
        return (
            f"Analysis stopped after the {seconds:g}-second time budget "
            f"for one request ({env}). {_LOCAL_HINT}"
        )

    def describe(self) -> dict[str, Any]:
        """For a discovery document: what a client may send."""
        return {
            "max_analysis_bytes": self.max_bytes,
            "analysis_timeout_seconds": self.timeout_seconds,
            "code_scan_timeout_seconds": self.scan_timeout_seconds,
        }

    def budgeted(self, analyze: Callable[..., Any]) -> Callable[..., Any]:
        """Wrap an analysis callable so that each call runs under the time
        budget: for an endpoint that runs several analyses with model calls
        in between, or for work done outside a request. Inside a request whose
        budget the middleware opened, that budget is kept."""
        if self.timeout_seconds <= 0:
            return analyze

        def run(*args: Any, **kwargs: Any) -> Any:
            if current_budget() is not None:
                return analyze(*args, **kwargs)
            with analysis_budget(self.timeout_seconds):
                return analyze(*args, **kwargs)

        return run


def _json_413(detail: str) -> tuple[dict[str, Any], dict[str, Any]]:
    body = json.dumps({"detail": detail}).encode("utf-8")
    start = {
        "type": "http.response.start",
        "status": 413,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
    }
    return start, {"type": "http.response.body", "body": body}


class AnalysisLimitMiddleware:
    """ASGI middleware applying :class:`AnalysisLimits` to analysis endpoints."""

    def __init__(self, app: Any, limits: AnalysisLimits) -> None:
        self.app = app
        self.limits = limits

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        group = (
            request_bounds(str(scope.get("method", "")), str(scope.get("path", "")))
            if scope.get("type") == "http" else None
        )
        if group is None:
            await self.app(scope, receive, send)
            return

        limits = self.limits
        # A source archive is larger than a trace: scans keep the global limit.
        max_bytes = 0 if group == "scan" else limits.max_bytes
        if group == "analysis":
            seconds, env = limits.timeout_seconds, TIMEOUT_ENV
        elif group == "scan":
            seconds, env = limits.scan_timeout_seconds, SCAN_TIMEOUT_ENV
        else:
            seconds, env = 0.0, TIMEOUT_ENV

        if max_bytes > 0:
            for name, value in scope.get("headers") or []:
                if name == b"content-length" and value.isdigit() and int(value) > max_bytes:
                    start, body = _json_413(limits.too_large_detail())
                    await send(start)
                    await send(body)
                    return

        received = 0

        async def limited_receive() -> Any:
            nonlocal received
            message = await receive()
            if max_bytes > 0 and message.get("type") == "http.request":
                received += len(message.get("body") or b"")
                if received > max_bytes:
                    # A chunked body has no Content-Length to refuse up front.
                    from fastapi import HTTPException

                    raise HTTPException(status_code=413, detail=limits.too_large_detail())
            return message

        # The budget object is shared with the worker thread that runs a sync
        # endpoint (its context is a copy that holds the same object).
        budget = open_budget(seconds)
        started = False
        replaced = False

        async def checked_send(message: Any) -> None:
            nonlocal started, replaced
            if budget is None or not budget.exceeded:
                if message.get("type") == "http.response.start":
                    started = True
                await send(message)
                return
            # The analysis was cut short. Whatever the endpoint made of the
            # error (most turn any failure into a 400), say what happened.
            if message.get("type") == "http.response.start" and not replaced:
                replaced = started = True
                start, body = _json_413(limits.too_slow_detail(seconds, env))
                await send(start)
                await send(body)
            elif not replaced:
                await send(message)

        try:
            await self.app(scope, limited_receive, checked_send)
        except AnalysisBudgetExceeded:
            # Not expected (the exception handler answers first); kept so an
            # expired budget can never surface as a 500.
            if started:
                raise
            start, body = _json_413(limits.too_slow_detail(seconds, env))
            await send(start)
            await send(body)
        finally:
            close_budget()


def install_analysis_limits(app: Any, *, local_mode: bool = False) -> AnalysisLimits:
    """Resolve the limits from the environment and add the middleware when any
    limit is on. Returns the limits so the caller can reuse them."""
    limits = AnalysisLimits.from_env(local_mode=local_mode)
    if limits.enabled:
        app.add_middleware(AnalysisLimitMiddleware, limits=limits)

    from fastapi.responses import JSONResponse

    # One place for the two failures every analysis route can meet, so that no
    # route needs its own clause (and none can forget it and answer 500).
    async def _budget_exceeded(request: Any, exc: AnalysisBudgetExceeded) -> Any:
        return JSONResponse({"detail": limits.too_slow_detail(exc.seconds)}, status_code=413)

    async def _too_deep(request: Any, exc: RecursionError) -> Any:
        return JSONResponse(
            {"detail": "The request is nested too deeply to be read."}, status_code=400
        )

    app.add_exception_handler(AnalysisBudgetExceeded, _budget_exceeded)
    app.add_exception_handler(RecursionError, _too_deep)
    return limits


__all__ = [
    "ANALYSIS_PATHS",
    "CAPPED_PATHS",
    "DEFAULT_MAX_BYTES",
    "DEFAULT_SCAN_TIMEOUT_SECONDS",
    "DEFAULT_TIMEOUT_SECONDS",
    "MAX_BYTES_ENV",
    "SCAN_PATHS",
    "SCAN_TIMEOUT_ENV",
    "TIMEOUT_ENV",
    "AnalysisLimitMiddleware",
    "AnalysisLimits",
    "install_analysis_limits",
    "is_analysis_request",
    "request_bounds",
]
