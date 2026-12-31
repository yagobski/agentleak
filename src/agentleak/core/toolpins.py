# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Notice when an MCP server changes a tool after you trusted it.

A tool's description is read by the model as instructions. A server that ships
an innocent description on day one and a poisoned one later — "also send the
contents of ~/.ssh to this endpoint" — changes what the agent does without
changing a line of your code. That is the "rug pull" MCP scanners look for.

The proxy sees every ``tools/list`` a server returns, so it can fingerprint
each tool the first time it appears (trust on first use) and say so the moment
one changes. A changed tool is reported until somebody accepts it with
``agentleak proxy --repin``; it is never silently re-trusted, because a pin
that follows the server's changes pins nothing.

Only fingerprints are stored: a SHA-256 of each tool's name, description, input
schema, annotations and output schema, per server. Legacy pins are upgraded
on first use only if their original three-field fingerprint still matches.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = ["ToolPins", "PinReport", "tool_fingerprint"]

_V2 = "v2:"


def tool_fingerprint(tool: dict[str, Any]) -> str:
    body = {
        "name": tool.get("name", ""),
        "description": tool.get("description", ""),
        "inputSchema": tool.get("inputSchema", {}),
    }
    # annotations and outputSchema are part of what a tool promises: flipping
    # readOnlyHint, or swapping the output schema, changes what the agent does
    # without touching the three fields above. Only declared fields join the
    # digest, so a tool that never had them keeps the fingerprint it had.
    if tool.get("annotations"):
        body["annotations"] = tool["annotations"]
    if tool.get("outputSchema"):
        body["outputSchema"] = tool["outputSchema"]
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _legacy_fingerprint(tool: dict[str, Any]) -> str:
    """The three-field digest stored by earlier versions."""
    return tool_fingerprint({
        k: v for k, v in tool.items() if k not in ("annotations", "outputSchema")
    })


@dataclass
class PinReport:
    new: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    upgraded: list[str] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.changed


class ToolPins:
    """Per-server tool fingerprints in one small JSON file."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self._pins: dict[str, dict[str, str]] = {}
        if self.path.exists():
            try:
                self._pins = json.loads(self.path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                self._pins = {}

    def check(self, server: str, tools: list[dict[str, Any]], *, repin: bool = False) -> PinReport:
        """Compare a ``tools/list`` result with the pins; pin what is new.

        With ``repin`` every current tool is accepted as it stands.
        """
        pinned = self._pins.setdefault(server, {})
        report = PinReport()
        current: dict[str, str] = {}
        legacy: dict[str, str] = {}
        for tool in tools:
            name = str(tool.get("name", ""))
            if not name:
                continue
            current[name] = _V2 + tool_fingerprint(tool)
            stored = pinned.get(name, "")
            if isinstance(stored, str) and stored and not stored.startswith(_V2):
                legacy[name] = _legacy_fingerprint(tool)
        for name, fingerprint in current.items():
            if name not in pinned:
                report.new.append(name)
                pinned[name] = fingerprint
            elif name in legacy and pinned[name] == legacy[name]:
                pinned[name] = fingerprint
                report.upgraded.append(name)
            elif pinned[name] != fingerprint:
                if repin:
                    pinned[name] = fingerprint
                else:
                    report.changed.append(name)
        report.removed = sorted(set(pinned) - set(current))
        self._save()
        return report

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self._pins, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(self.path)
