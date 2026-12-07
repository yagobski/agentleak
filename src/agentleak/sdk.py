# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Lightweight Python SDK: a ``capture()`` context manager and a ``@monitor``
decorator for recording function calls into a trace without wiring a full
framework integration.

Example::

    from agentleak import capture, monitor

    @monitor(channel="tool_call")
    def call_crm(customer_id):
        return {"customer_email": "test@example.com", "account_id": "ACC-12345"}

    with capture(run_id="demo") as cap:
        call_crm(42)

    result = cap.analyze()
    print(result.privacy_score, result.verdict)
"""

from __future__ import annotations

import contextvars
import functools
import inspect
import uuid
from collections.abc import Callable
from typing import Any, TypeVar

from .core.config import Config
from .core.report import AnalysisResult
from .core.runner import AgentLeakRunner
from .core.trace import Channel, Trace

# The active capture is held in a context variable, not a thread-local: two
# agents awaited concurrently on one event loop share a thread, and a
# thread-local handed the events of one run to the other (a leaking run scored
# "Pass"). A context variable is per asyncio task and per thread, and a task
# started inside a ``with`` block inherits the capture it was started under.
_ACTIVE: contextvars.ContextVar[Any | None] = contextvars.ContextVar(
    "agentleak_active_capture", default=None
)
F = TypeVar("F", bound=Callable[..., Any])


def new_run_id() -> str:
    """A run id that does not collide with the next run's."""
    return f"run_{uuid.uuid4().hex[:12]}"


def _activate(obj: Any) -> tuple[contextvars.Token[Any | None], Any | None]:
    previous = _ACTIVE.get()
    return _ACTIVE.set(obj), previous


def _deactivate(state: tuple[contextvars.Token[Any | None], Any | None] | None) -> None:
    if state is None:
        return
    token, previous = state
    try:
        _ACTIVE.reset(token)
    except ValueError:
        # Entered in one context and left in another (a generator, a callback
        # scheduled elsewhere). Restoring the previous value is the best that
        # can be done from here.
        _ACTIVE.set(previous)


class Capture:
    """An active recording session backed by a :class:`Trace`."""

    def __init__(
        self,
        run_id: str | None = None,
        agent_name: str = "agent",
        config: Config | None = None,
    ) -> None:
        self.trace = Trace(run_id=run_id or new_run_id(), agent_name=agent_name)
        self.config = config
        self._state: tuple[contextvars.Token[Any | None], Any | None] | None = None

    def __enter__(self) -> Capture:
        self._state = _activate(self)
        return self

    def __exit__(self, *exc: object) -> None:
        _deactivate(self._state)
        self._state = None

    async def __aenter__(self) -> Capture:
        return self.__enter__()

    async def __aexit__(self, *exc: object) -> None:
        self.__exit__(*exc)

    def analyze(self) -> AnalysisResult:
        return AgentLeakRunner(self.config).analyze(self.trace)


def capture(
    run_id: str | None = None,
    agent_name: str = "agent",
    config: Config | None = None,
) -> Capture:
    """Start a capture session (use as a ``with`` block)."""
    return Capture(run_id=run_id, agent_name=agent_name, config=config)


def active_capture() -> Any | None:
    """The capture (or :class:`~agentleak.track.Run`) open in this context."""
    return _ACTIVE.get()


def record(
    channel: str | Channel,
    content: Any,
    *,
    source: str = "sdk",
    target: str = "unknown",
    metadata: dict[str, Any] | None = None,
) -> None:
    """Manually record an event into the active capture, if any."""
    cap = active_capture()
    if cap is not None:
        cap.trace.add_event(
            channel=channel, content=content, source=source, target=target,
            metadata=metadata or {},
        )


def monitor(
    channel: str | Channel = "tool_call",
    *,
    capture_args: bool = True,
    capture_result: bool = True,
    source: str | None = None,
    target: str = "tool",
) -> Callable[[F], F]:
    """Decorator that records each call of the wrapped function as an event.

    Only records while a :func:`capture` session is active, so decorating
    production functions is safe and a no-op outside of tests.
    """

    def decorator(fn: F) -> F:
        def _record(args: tuple[Any, ...], kwargs: dict[str, Any], result: Any) -> None:
            cap = active_capture()
            if cap is None:
                return
            payload: dict[str, Any] = {"function": fn.__name__}
            if capture_args:
                if args:
                    payload["args"] = list(args)
                if kwargs:
                    payload["kwargs"] = dict(kwargs)
            if capture_result:
                payload["result"] = result
            cap.trace.add_event(
                channel=channel,
                content=payload,
                source=source or fn.__name__,
                target=target,
                metadata={"function": fn.__qualname__},
            )

        if inspect.iscoroutinefunction(fn):
            # An ``async def`` returns a coroutine: recording that object would
            # record nothing of what the call returned. Await it, then record.
            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                result = await fn(*args, **kwargs)
                _record(args, kwargs, result)
                return result

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            result = fn(*args, **kwargs)
            if inspect.isawaitable(result):
                # A plain function that hands back an awaitable (a partial of
                # an async function, a framework wrapper): record its value.
                async def _await_then_record() -> Any:
                    value = await result
                    _record(args, kwargs, value)
                    return value

                return _await_then_record()
            _record(args, kwargs, result)
            return result

        return wrapper  # type: ignore[return-value]

    return decorator


__all__ = ["Capture", "capture", "active_capture", "record", "monitor", "new_run_id"]
