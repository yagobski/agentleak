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

from ..core.budget import analysis_budget, close_budget, current_budget, open_budget

MAX_BYTES_ENV = "AGENTLEAK_MAX_ANALYSIS_BYTES"
TIMEOUT_ENV = "AGENTLEAK_ANALYSIS_TIMEOUT"

DEFAULT_MAX_BYTES = 2 * 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 30.0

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
    r"|/api/report/[^/]+"
    r"|/api/selftest(?:-header)?"
    r"|/api/agent/(?:selftest|improve)"
    r"|/api/projects/[^/]+/runs"
    r"|/api/scenarios"
    r"|/api/benchmarks/[^/]+/evaluate"
    r"|/v1/traces"
    r")/?$"
)
_BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})


def is_analysis_request(method: str, path: str) -> bool:
    return method.upper() in _BODY_METHODS and bool(ANALYSIS_PATHS.match(path))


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

    @classmethod
    def from_env(cls, *, local_mode: bool = False) -> AnalysisLimits:
        # A single-user loopback install analyzes its owner's own traces:
        # no limit unless one is asked for.
        return cls(
            max_bytes=int(_env_number(MAX_BYTES_ENV, 0 if local_mode else DEFAULT_MAX_BYTES)),
            timeout_seconds=_env_number(TIMEOUT_ENV, 0.0 if local_mode else DEFAULT_TIMEOUT_SECONDS),
        )

    @property
    def enabled(self) -> bool:
        return self.max_bytes > 0 or self.timeout_seconds > 0

    def too_large_detail(self) -> str:
        return (
            f"Analysis request body over the {self.max_bytes}-byte limit "
            f"({MAX_BYTES_ENV}). {_LOCAL_HINT}"
        )

    def too_slow_detail(self) -> str:
        return (
            f"Analysis stopped after the {self.timeout_seconds:g}-second time budget "
            f"for one request ({TIMEOUT_ENV}). {_LOCAL_HINT}"
        )

    def describe(self) -> dict[str, Any]:
        """For a discovery document: what a client may send."""
        return {
            "max_analysis_bytes": self.max_bytes,
            "analysis_timeout_seconds": self.timeout_seconds,
        }

    def budgeted(self, analyze: Callable[..., Any]) -> Callable[..., Any]:
        """Wrap an analysis callable used outside a request (the OTLP receiver
        analyzes when a trace completes) so that it runs under the time budget
        too. Inside a request the budget the middleware opened is kept."""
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
        if scope.get("type") != "http" or not is_analysis_request(
            str(scope.get("method", "")), str(scope.get("path", ""))
        ):
            await self.app(scope, receive, send)
            return

        limits = self.limits
        max_bytes = limits.max_bytes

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
        budget = open_budget(limits.timeout_seconds)
        replaced = False

        async def checked_send(message: Any) -> None:
            nonlocal replaced
            if budget is None or not budget.exceeded:
                await send(message)
                return
            # The analysis was cut short. Whatever the endpoint made of the
            # error (most turn any failure into a 400), say what happened.
            if message.get("type") == "http.response.start" and not replaced:
                replaced = True
                start, body = _json_413(limits.too_slow_detail())
                await send(start)
                await send(body)
            elif not replaced:
                await send(message)

        try:
            await self.app(scope, limited_receive, checked_send)
        finally:
            close_budget()


def install_analysis_limits(app: Any, *, local_mode: bool = False) -> AnalysisLimits:
    """Resolve the limits from the environment and add the middleware when any
    limit is on. Returns the limits so the caller can reuse them."""
    limits = AnalysisLimits.from_env(local_mode=local_mode)
    if limits.enabled:
        app.add_middleware(AnalysisLimitMiddleware, limits=limits)
    return limits


__all__ = [
    "ANALYSIS_PATHS",
    "DEFAULT_MAX_BYTES",
    "DEFAULT_TIMEOUT_SECONDS",
    "MAX_BYTES_ENV",
    "TIMEOUT_ENV",
    "AnalysisLimitMiddleware",
    "AnalysisLimits",
    "install_analysis_limits",
    "is_analysis_request",
]
