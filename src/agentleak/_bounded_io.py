# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Line reading with an upper bound on the length of one line.

``for line in stream`` buffers until it sees a newline, so a peer that never
sends one makes the reader hold everything it has written. The helpers here
read at most ``limit`` characters per line and raise :class:`LineTooLong`
instead of growing without bound.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import TextIO

#: Default bound for one newline-delimited JSON-RPC message, in characters.
#: Large enough for a base64 image or file in a tool result.
DEFAULT_MAX_LINE = 32 * 1024 * 1024

MAX_LINE_ENV = "AGENTLEAK_PROXY_MAX_LINE"


class LineTooLong(ValueError):
    """A line exceeded the bound before its newline arrived."""

    def __init__(self, limit: int) -> None:
        super().__init__(
            f"line longer than {limit} characters without a newline "
            f"(raise the bound with {MAX_LINE_ENV})"
        )
        self.limit = limit


def max_line_from_env(default: int = DEFAULT_MAX_LINE) -> int:
    """The configured bound; a missing, invalid or non-positive value gives the default."""
    raw = os.environ.get(MAX_LINE_ENV, "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        return default
    return value if value > 0 else default


def iter_bounded_lines(stream: TextIO, limit: int = DEFAULT_MAX_LINE) -> Iterator[str]:
    """Yield lines from ``stream`` like iteration does, reading at most
    ``limit`` characters (newline included) for each one.

    Raises :class:`LineTooLong` when ``limit`` characters arrive with no
    newline and the stream has more to give. The final line of a stream may
    lack a newline, as with normal iteration.
    """
    if limit <= 0:
        raise ValueError("limit must be positive")
    while True:
        line = stream.readline(limit)
        if not line:
            return
        if len(line) >= limit and not line.endswith("\n"):
            raise LineTooLong(limit)
        yield line
