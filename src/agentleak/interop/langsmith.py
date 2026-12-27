# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Import a LangSmith JSON or JSONL export, preserving trace boundaries."""

from __future__ import annotations

from ..core.trace import CHANNELS
from .base import MAX_TRACES, ImportedTrace, ImportResult, InteropError, stamp
from .source import Source


def sniff(src: Source) -> tuple[bool, str]:
    from ..integrations.langsmith import is_langsmith

    if is_langsmith(src.value):
        return True, "LangSmith run_type and run payload"
    return False, "no LangSmith runs"


def convert(src: Source, reason: str) -> ImportResult:
    from ..integrations.langsmith import traces_from_runs

    result = ImportResult(
        tool="langsmith",
        tool_version=None,
        source_file=src.name,
        source_sha256=src.sha256,
        detected_because=reason,
        verification="LangSmith Python SDK 0.18.3 (offline Run objects)",
        observable_channels=[],
    )
    seen: set[str] = set()
    for index, trace in enumerate(traces_from_runs(src.value), 1):
        if index > MAX_TRACES:
            raise InteropError(f"More than {MAX_TRACES} LangSmith traces in one file.")
        record_id = trace.run_id
        trace.run_id = f"langsmith_{index}_{record_id}"
        obs = trace.metadata["observation"]
        seen.update(obs["observable_channels"])
        stamp(
            trace,
            tool=result.tool,
            tool_version=None,
            source_file=src.name,
            source_sha256=src.sha256,
            record_id=record_id,
            observation_=obs,
        )
        result.traces.append(ImportedTrace(record_id, trace))
    result.observable_channels = [c for c in CHANNELS if c in seen]
    return result
