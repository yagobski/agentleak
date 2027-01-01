# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Opt-in trace coverage checks, independent of privacy scoring."""

from __future__ import annotations

from collections.abc import Iterable

from .trace import CHANNELS


def required_channels(values: Iterable[str]) -> tuple[str, ...]:
    """Validate normalized channel names, removing duplicate requirements."""
    required = tuple(dict.fromkeys(values))
    invalid = [value for value in required if value not in CHANNELS]
    if invalid:
        raise ValueError(f"unknown --require-channel value(s): {', '.join(repr(v) for v in invalid)}; "
                         f"choose from: {', '.join(CHANNELS)}")
    return required


def missing_channels(required: Iterable[str], observed: Iterable[str]) -> list[str]:
    """A requirement is satisfied only by at least one recorded event."""
    seen = set(observed)
    return [channel for channel in required if channel not in seen]
