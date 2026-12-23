# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""A2A peer exchanges. Checked against a2a-sdk 1.4.1 (Apache-2.0),
a2a/types/a2a_pb2.pyi, a2a/utils/signing.py and a2a/compat/v0_3/types.py.

Accept SDK messages, tasks, artifacts and StreamResponse envelopes, or their
JSON equivalents. No file, URL or card is fetched. Signatures are not verified.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Iterable
from typing import Any

from ..core.trace import Trace
from ._native import field
from .generic import TraceRecorder


def _record(value: Any) -> Any:
    # Protobuf returns empty submessages even for unset oneof members.
    # MessageToDict preserves presence and converts Value, bytes and Role.
    if hasattr(value, "DESCRIPTOR") and hasattr(value, "ListFields"):
        from google.protobuf.json_format import MessageToDict

        return MessageToDict(value)
    return value


def _identity(card: Any) -> dict[str, Any]:
    if not field(card, "signatures"):
        return {}
    # Only retain the declared key IDs, never an entire header, signature,
    # key set URL or security scheme. A malformed header has no usable ID.
    key_ids = []
    for signature in field(card, "signatures"):
        protected = field(signature, "protected")
        if not isinstance(protected, str) or len(protected) > 16384:
            continue
        try:
            header = json.loads(base64.urlsafe_b64decode(protected + "==="))
        except (ValueError, RecursionError):
            continue
        kid = field(header, "kid")
        if isinstance(kid, str) and kid:
            key_ids.append(kid)
    return {
        "signed_agent_card": {
            "name": field(card, "name"),
            "version": field(card, "version"),
            "organization": field(field(card, "provider"), "organization"),
            **({"key_ids": key_ids} if key_ids else {}),
            "verified": False,
        }
    }


def _parts(item: Any) -> list[Any]:
    result: list[Any] = []
    for part in field(item, "parts") or []:
        part = field(part, "root", part)
        file = field(part, "file")
        if file is not None:
            part = file
        values = {}
        for key in ("text", "data", "url", "filename", "raw", "name", "uri", "bytes"):
            value = field(part, key)
            if isinstance(value, bytes):
                value = base64.b64encode(value).decode("ascii")
            if value is not None:
                values[key] = value
        if values:
            result.append(values)
    return result


def trace_from_events(
    events: Iterable[Any],
    *,
    run_id: str = "run",
    agent_name: str = "client_agent",
    peer_name: str = "remote_agent",
    agent_card: Any = None,
) -> Trace:
    """Record one peer exchange. ROLE_USER is the caller in this agent-to-agent context."""
    rec = TraceRecorder(run_id, agent_name)
    identity = _identity(agent_card)
    rec.trace.metadata.update(identity)
    seen: set[str] = set()
    files: dict[tuple[str, str], list[Any]] = {}

    def message(item: Any) -> None:
        mid = field(item, "messageId") or field(item, "message_id")
        if mid and mid in seen:
            return  # status.message can already occur in history
        parts = _parts(item)
        if not parts:
            return
        if mid:
            seen.add(mid)
        role = field(item, "role")
        outbound = field(role, "value", role) in ("ROLE_USER", "user", 1)
        sender, receiver = (agent_name, peer_name) if outbound else (peer_name, agent_name)
        rec.inter_agent_message(
            parts, source=sender, target=receiver, metadata={**identity, "message_id": mid}
        )

    def artifact(item: Any, task_id: str = "", append: bool = False) -> None:
        aid = field(item, "artifactId") or field(item, "artifact_id")
        parts = _parts(item)
        previous = files.get((task_id, aid))
        if append and previous is not None:
            # Explicit appends may split a value across two text chunks.
            if previous and parts and set(previous[-1]) == set(parts[0]) == {"text"}:
                previous[-1]["text"] += parts.pop(0)["text"]
            previous.extend(parts)
            return
        payload = {"parts": parts}
        for key in ("name", "description"):
            if field(item, key):
                payload[key] = field(item, key)
        rec.record(
            "generated_file",
            payload,
            source=peer_name,
            target=agent_name,
            metadata={**identity, "artifact_id": aid, "task_id": task_id},
        )
        stored = rec.trace.events[-1].content
        if aid and isinstance(stored, dict):
            files[task_id, aid] = stored["parts"]

    for raw in events:
        event = _record(raw)
        item = (
            field(event, "task")
            or field(event, "message")
            or field(event, "statusUpdate")
            or field(event, "status_update")
            or field(event, "artifactUpdate")
            or field(event, "artifact_update")
            or event
        )
        if field(item, "parts") is not None:
            if field(item, "artifactId") or field(item, "artifact_id"):
                artifact(item)
            else:
                message(item)
            continue
        for entry in field(item, "history") or []:
            message(entry)
        message(field(field(item, "status"), "message"))
        for entry in field(item, "artifacts") or []:
            artifact(entry, field(item, "id") or "")
        if field(item, "artifact"):
            task_id = field(item, "taskId") or field(item, "task_id") or ""
            artifact(field(item, "artifact"), task_id, bool(field(item, "append")))
    return rec.trace


__all__ = ["trace_from_events"]
