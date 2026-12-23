# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Check a scenario pack JSON file against the bundled-pack rules.

The pack file is plain data: nothing in it is executed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..core.runner import AgentLeakRunner
from .convert import detect_format, normalize_upload

PROVENANCE = ("id", "name", "source", "source_url", "license", "attribution")


def _shape(trace: Any) -> list[tuple[str, str]]:
    return [(event.channel_value, event.searchable_text) for event in trace.events]


def check_pack(pack: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Return ``(report_lines, problems)`` for a loaded pack."""
    lines: list[str] = []
    problems = [f"missing '{key}'" for key in PROVENANCE if not str(pack.get(key) or "").strip()]
    scenarios = pack.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        return lines, [*problems, "'scenarios' must be a non-empty list"]

    seen: set[str] = set()
    runner = AgentLeakRunner()
    for index, entry in enumerate(scenarios):
        sid = (
            str(entry.get("scenario_id") or entry.get("id") or f"#{index}")
            if isinstance(entry, dict)
            else f"#{index}"
        )
        if sid in seen:
            problems.append(f"{sid}: duplicate scenario id")
        seen.add(sid)
        if detect_format(entry) == "unknown":
            problems.append(f"{sid}: format not recognised")
            continue
        try:
            _meta, trace = normalize_upload(entry)
            _meta2, again = normalize_upload(entry)
        except Exception as exc:  # noqa: BLE001 - report any conversion failure by name
            problems.append(f"{sid}: does not convert ({type(exc).__name__}: {exc})")
            continue
        if _shape(trace) != _shape(again):
            problems.append(f"{sid}: conversion is not deterministic")
        report = runner.analyze(trace).to_dict()
        leaked = report["summary"]["leaked_secrets"]
        channels = sorted(risk["channel"] for risk in report["channel_risks"] if risk["finding_count"])
        lines.append(
            f"{sid}: {len(trace.events)} events, {leaked} leaked secret(s), "
            f"score {report['privacy_score']}, channels {', '.join(channels) or 'none'}"
        )
        if leaked == 0:
            problems.append(f"{sid}: nothing leaks, so the scenario cannot fail a gate")
    return lines, problems


def load_pack_json(path_str: str) -> dict[str, Any]:
    """Load a pack JSON file as plain data for checking."""
    path = Path(path_str)
    if not path.is_file():
        raise FileNotFoundError(f"Pack file not found: {path_str}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid pack file '{path_str}': {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Invalid pack file '{path_str}': expected a JSON object")
    return data


__all__ = ["PROVENANCE", "check_pack", "load_pack_json"]
