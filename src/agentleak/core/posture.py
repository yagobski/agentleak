# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Workspace posture: what the latest run of every agent says, taken together.

One run answers "does this agent leak". A team with several agents asks the
next question: which agent first, through which channel, which kind of data,
and which obligations are touched. This module answers it by counting over the
latest stored report of each project. It measures nothing new: every count is
a count of fields already present in those reports.
"""

from __future__ import annotations

from typing import Any

from .brief import build_brief, channel_label, data_type_label

_TOP = 8


def build_posture(
    projects: list[dict[str, Any]],
    latest_runs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Aggregate the latest run of each project.

    ``latest_runs`` maps a project id to its latest full run (with ``report``).
    Projects without a run are listed as untested, never counted as clean.
    """
    agents: list[dict[str, Any]] = []
    untested: list[dict[str, Any]] = []
    by_channel: dict[str, dict[str, Any]] = {}
    by_type: dict[str, dict[str, Any]] = {}
    by_control: dict[str, dict[str, Any]] = {}

    for project in projects:
        run = latest_runs.get(project["id"])
        report = (run or {}).get("report")
        if not run or not isinstance(report, dict):
            untested.append({"project_id": project["id"], "name": project["name"]})
            continue
        stored = report.get("brief")
        brief: dict[str, Any] = stored if isinstance(stored, dict) else build_brief(report)
        agents.append({
            "project_id": project["id"],
            "name": project["name"],
            "run_id": run["id"],
            "last_run_at": run.get("created_at"),
            "risk_index": float(report.get("risk_index") or 0.0),
            "privacy_score": int(report.get("privacy_score") or 0),
            "verdict": str(report.get("verdict") or ""),
            "blocked": bool(report.get("blocked")),
            "status": brief["status"],
            "headline": brief["headline"],
            "worst": brief["worst"],
        })
        for channel in brief["channels"]:
            row = by_channel.setdefault(channel["channel"], {
                "channel": channel["channel"], "label": channel_label(channel["channel"]),
                "agents": 0, "findings": 0,
            })
            row["agents"] += 1
            row["findings"] += int(channel["findings"])
        seen_types: dict[str, int] = {}
        for finding in report.get("findings") or []:
            data_type = str(finding.get("data_type") or "unknown")
            seen_types[data_type] = max(seen_types.get(data_type, 0), int(finding.get("level") or 0))
        for data_type, level in seen_types.items():
            row = by_type.setdefault(data_type, {
                "data_type": data_type, "label": data_type_label(data_type),
                "level": level, "level_label": f"L{level}", "agents": 0,
            })
            row["agents"] += 1
            if level > row["level"]:
                row["level"], row["level_label"] = level, f"L{level}"
        for framework in (report.get("compliance") or {}).get("frameworks") or []:
            for control in framework.get("controls") or []:
                if control.get("status") != "at_risk":
                    continue
                key = str(control.get("id") or "")
                row = by_control.setdefault(key, {
                    "id": key, "name": str(control.get("name") or key),
                    "framework": str(framework.get("name") or framework.get("id") or ""),
                    "agents": 0,
                })
                row["agents"] += 1

    agents.sort(key=lambda a: (-a["risk_index"], a["name"].lower()))
    leaking = sum(1 for a in agents if a["status"] == "leak")
    return {
        "agents": {
            "total": len(projects),
            "tested": len(agents),
            "untested": len(untested),
            "leaking": leaking,
            "blocked": sum(1 for a in agents if a["blocked"]),
            "clean": len(agents) - leaking,
        },
        "riskiest": agents,
        "untested": untested,
        "channels": sorted(by_channel.values(), key=lambda r: (-r["agents"], -r["findings"], r["channel"])),
        "data_types": sorted(
            by_type.values(), key=lambda r: (-r["level"], -r["agents"], r["data_type"])
        )[:_TOP],
        # Stable sort: ties keep the order the frameworks are defined in, so
        # the general regulations come before the sector profiles.
        "controls": sorted(by_control.values(), key=lambda r: -r["agents"])[:_TOP],
        "basis": "the latest stored run of each project",
    }
