# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Check a scenario pack file before proposing it (docs/contributing-packs.md).

    python examples/contributing/check_pack.py examples/contributing/example_pack.json

It applies the rules the test suite applies to the bundled packs: provenance
fields are present, scenario ids are unique, every entry converts to a trace,
the conversion is deterministic, and every scenario leaks under the default
detectors (a scenario that scores 100 tests nothing). It prints one line per
scenario and exits 0 when the pack passes, 1 otherwise.

The pack file is data: nothing in it is executed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from agentleak import AgentLeakRunner
from agentleak.scenarios.convert import detect_format, normalize_upload

PROVENANCE = ("id", "name", "source", "source_url", "license", "attribution")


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
        sid = str(entry.get("scenario_id") or entry.get("id") or f"#{index}") if isinstance(entry, dict) else f"#{index}"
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


def _shape(trace: Any) -> list[tuple[str, str]]:
    return [(event.channel_value, event.searchable_text) for event in trace.events]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python check_pack.py PACK.json", file=sys.stderr)
        return 2
    pack = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    lines, problems = check_pack(pack)
    for line in lines:
        print(line)
    for problem in problems:
        print(f"PROBLEM {problem}")
    print(f"{len(lines)} scenario(s) checked, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
