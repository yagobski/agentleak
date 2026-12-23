# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""A time budget for one analysis, checked cooperatively.

Nothing here starts a thread or a timer. The caller opens a budget, the
analysis calls :func:`check` between units of work (one detector on one
event), and :func:`check` raises :class:`AnalysisBudgetExceeded` once the
deadline has passed. The analysis therefore stops in the thread that runs it,
and no work is left running after the caller has given up.

The price is precision: the budget is overrun by at most the unit of work
that was in progress when it expired.

With no budget open, which is the case for the CLI and the Python API unless
a caller opens one, :func:`check` does nothing.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field


class AnalysisBudgetExceeded(RuntimeError):
    """The analysis ran past its time budget and was stopped."""

    def __init__(self, seconds: float) -> None:
        super().__init__(
            f"Analysis stopped: it ran past the {seconds:g}-second time budget "
            "for one request."
        )
        self.seconds = seconds


@dataclass
class Budget:
    """One open budget. The clock starts at the first :func:`check`, so time
    spent before the analysis (receiving and parsing a request) is not counted.
    ``exceeded`` stays readable after the analysis ended, from any thread, so
    the caller that opened the budget can tell why the analysis failed."""

    seconds: float
    deadline: float | None = None
    exceeded: bool = False
    checks: int = field(default=0, repr=False)


_current: ContextVar[Budget | None] = ContextVar("agentleak_analysis_budget", default=None)


def open_budget(seconds: float) -> Budget | None:
    """Open a budget in the current context and return it; ``None`` (and no
    budget) when ``seconds`` is zero or negative. Pair with :func:`close_budget`,
    or use :func:`analysis_budget`."""
    if seconds <= 0:
        _current.set(None)
        return None
    budget = Budget(seconds=seconds)
    _current.set(budget)
    return budget


def close_budget() -> None:
    _current.set(None)


@contextmanager
def analysis_budget(seconds: float) -> Iterator[Budget | None]:
    """``with analysis_budget(10): runner.analyze(trace)``."""
    token = _current.set(None)
    try:
        yield open_budget(seconds)
    finally:
        _current.reset(token)


def current_budget() -> Budget | None:
    return _current.get()


def check() -> None:
    """Raise :class:`AnalysisBudgetExceeded` when the open budget has expired."""
    budget = _current.get()
    if budget is None:
        return
    budget.checks += 1
    now = time.monotonic()
    if budget.deadline is None:
        budget.deadline = now + budget.seconds
    if budget.exceeded or now > budget.deadline:
        budget.exceeded = True
        raise AnalysisBudgetExceeded(budget.seconds)


__all__ = [
    "AnalysisBudgetExceeded",
    "Budget",
    "analysis_budget",
    "check",
    "close_budget",
    "current_budget",
    "open_budget",
]
