# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The web process only speaks the PAC session protocol, never the Docker API."""

from __future__ import annotations

import json
import os
import socket
from contextlib import ExitStack
from pathlib import Path
from typing import Any

DEFAULT_SOCKET = "/run/agentleak-pac/worker.sock"


def endpoint() -> Path:
    return Path(os.getenv("AGENTLEAK_PAC_SOCKET") or DEFAULT_SOCKET)


class ToolFailure(Exception):
    pass


class Session(ExitStack):
    """A fresh socket creates a new pair of containers and an empty shared volume."""

    def __init__(self) -> None:
        super().__init__()
        self.baseline: bool | None = None

    def exchange(self, agent: str, baseline: bool, packet: dict[str, Any]) -> dict[str, Any]:
        try:
            if self.baseline != baseline:
                self.close()
                sock = self.enter_context(socket.socket(socket.AF_UNIX))
                sock.settimeout(90)
                sock.connect(str(endpoint()))
                self.stream = self.enter_context(sock.makefile("rwb"))
                self.baseline = baseline
            self.stream.write(json.dumps(dict(agent=agent, packet=packet)).encode() + b"\n")
            self.stream.flush()
            reply = self.stream.readline(4 * 1024 * 1024 + 1)
            if not reply.endswith(b"\n"):
                raise ToolFailure
            return dict(json.loads(reply))
        except (OSError, ValueError, TypeError) as exc:
            raise ToolFailure from exc
