# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""What a report states about a run, in the shape the dossiers and drafts need.

Everything here is read from the report (and, for the measures in place, from
an optional ``agentleak.yaml``). Values are the masked ones the report already
carries; a report written with redaction off is refused, so a raw value never
reaches an evidence file.
"""

from __future__ import annotations

from typing import Any

from .. import __version__
from ..core import compliance
from ..core.trace import CHANNELS

__all__ = ["PackError", "ensure_report", "run_facts", "data_categories", "flows", "measures",
           "masked_findings", "channels_observed", "sensitive_kind"]

#: Channels on which a disclosure can be found (sources are excluded).
DISCLOSURE_CHANNELS = tuple(sorted(compliance.ANY_CHANNEL))


class PackError(ValueError):
    """The report cannot be turned into an evidence file."""


def ensure_report(report: Any) -> dict[str, Any]:
    if not (isinstance(report, dict) and report.get("report") == "agentleak"
            and "privacy_score" in report and isinstance(report.get("findings"), list)):
        raise PackError("not an AgentLeak report: expected the JSON written by `agentleak run`")
    if any("matched_value" in f for f in report["findings"] if isinstance(f, dict)):
        raise PackError(
            "the report holds raw matched values (it was written with redaction off); "
            "an evidence file carries masked values only. Run again with redaction on."
        )
    if not isinstance(report.get("compliance"), dict):
        raise PackError("the report has no compliance section")
    return report


def channels_observed(report: dict[str, Any]) -> dict[str, int]:
    """Channel -> number of events of the trace on it."""
    counts: dict[str, int] = {}
    for edge in (report.get("flow") or {}).get("edges") or []:
        channel = str(edge.get("channel") or "")
        if channel:
            counts[channel] = counts.get(channel, 0) + int(edge.get("count") or 0)
    return dict(sorted(counts.items()))


def run_facts(report: dict[str, Any], report_sha256: str) -> dict[str, Any]:
    detection = report.get("detection") or {}
    summary = report.get("summary") or {}
    observed = channels_observed(report)
    return {
        "run_id": str(report.get("run_id") or ""),
        "project": str(report.get("project") or ""),
        "agent": str(report.get("agent_name") or ""),
        "scenario": str(report.get("scenario_id") or ""),
        "generated_at": str(report.get("generated_at") or ""),
        "report_sha256": report_sha256,
        "tool": "agentleak",
        "tool_version": __version__,
        "detection_mode": str(detection.get("mode") or ""),
        "detector_tiers": [str(t) for t in detection.get("tiers") or []],
        "degraded": bool(detection.get("degraded")),
        "detectors": [str(d) for d in (report.get("agentrisk") or {}).get("detectors") or []],
        "events": int(report.get("event_count") or 0),
        "channels_observed": observed,
        "channels_not_exercised": [c for c in DISCLOSURE_CHANNELS if c not in observed],
        "leaked_secrets": int(summary.get("leaked_secrets") or 0),
        "vault_secrets": int(summary.get("vault_secrets") or 0),
        "findings": len(report.get("findings") or []),
        "risk_index": report.get("risk_index"),
        "privacy_score": report.get("privacy_score"),
        "verdict": str(report.get("verdict") or ""),
        "blocked": bool(report.get("blocked")),
        "scope_definition": str(report.get("scope_def") or ""),
        "all_channels": list(CHANNELS),
    }


def masked_findings(report: dict[str, Any], ids: list[str] | None = None) -> list[dict[str, Any]]:
    wanted = None if ids is None else set(ids)
    out = []
    for finding in report.get("findings") or []:
        if wanted is not None and finding.get("finding_id") not in wanted:
            continue
        out.append({
            "finding_id": str(finding.get("finding_id") or ""),
            "event_id": str(finding.get("event_id") or ""),
            "channel": str(finding.get("channel") or ""),
            "source": str(finding.get("source") or ""),
            "target": str(finding.get("target") or ""),
            "data_type": str(finding.get("data_type") or ""),
            "level": int(finding.get("level") or 0),
            "masked_value": str(finding.get("redacted_value") or ""),
            "detector": str(finding.get("detector") or ""),
        })
    return out


def sensitive_kind(data_type: str) -> str:
    """The sensitivity group of a data type, by the sets the compliance mapping uses."""
    if data_type in compliance.HEALTH_TYPES:
        return "health"
    if data_type in compliance.SPECIAL_CATEGORY_TYPES:
        return "special_category"
    if data_type in compliance.GOVERNMENT_ID_TYPES:
        return "government_identifier"
    if data_type in compliance.SECRET_TYPES:
        return "credential"
    if data_type in compliance.CARDHOLDER_TYPES or data_type in compliance.FINANCIAL_TYPES:
        return "financial"
    return ""


def data_categories(report: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per data type seen leaving the agent, most sensitive first."""
    origins: dict[str, set[str]] = {}
    for path in report.get("leak_paths") or []:
        origin = path.get("origin") or {}
        label = f"{path.get('entered_via') or origin.get('channel') or '?'} ({origin.get('source') or '?'})"
        origins.setdefault(str(path.get("data_type")), set()).add(label)
    rows: dict[str, dict[str, Any]] = {}
    for finding in report.get("findings") or []:
        kind = str(finding.get("data_type") or "")
        row = rows.setdefault(kind, {
            "data_type": kind, "level": 0, "findings": 0, "channels": set(),
            "sensitive_kind": sensitive_kind(kind), "personal": kind not in compliance.SECRET_TYPES
            and kind not in compliance.NON_PERSONAL_TYPES,
        })
        row["level"] = max(row["level"], int(finding.get("level") or 0))
        row["findings"] += 1
        row["channels"].add(str(finding.get("channel") or ""))
    out = []
    for kind, row in rows.items():
        out.append({**row, "channels": sorted(row["channels"]), "entered_via": sorted(origins.get(kind, set()))})
    out.sort(key=lambda r: (-r["level"], r["data_type"]))
    return out


def flows(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Disclosures grouped by channel, sender and recipient."""
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    for finding in report.get("findings") or []:
        key = (str(finding.get("channel") or ""), str(finding.get("source") or ""),
               str(finding.get("target") or ""))
        row = rows.setdefault(key, {"channel": key[0], "source": key[1], "recipient": key[2],
                                    "data_types": set(), "level": 0, "findings": 0})
        row["data_types"].add(str(finding.get("data_type") or ""))
        row["level"] = max(row["level"], int(finding.get("level") or 0))
        row["findings"] += 1
    out = [{**row, "data_types": sorted(row["data_types"])} for row in rows.values()]
    out.sort(key=lambda r: (r["channel"], r["source"], r["recipient"]))
    return out


def measures(report: dict[str, Any], config: Any = None) -> dict[str, Any]:
    """Protective measures the run can show, and whether a configuration was read.

    The report records the privacy policy and the cross-session check. The
    runtime defences (sanitizer, flow rules) are in ``agentleak.yaml`` only,
    so without a configuration they are reported as not recorded, never as
    absent.
    """
    policy = report.get("privacy_policy") or {}
    cross = report.get("cross_session") or {}
    out: dict[str, Any] = {
        "policy_enabled": bool(policy.get("enabled")),
        "policy_assertions": [str(a) for a in policy.get("assertions_checked") or []],
        "policy_passed": bool(policy.get("passed", True)),
        "cross_session_enabled": bool(cross.get("enabled")),
        "config_read": config is not None,
    }
    if config is not None:
        defense = getattr(config, "defense", None)
        privacy = getattr(config, "privacy", None)
        scoring = getattr(config, "scoring", None)
        out.update({
            "sanitizer_enabled": bool(getattr(defense, "enabled", False)),
            "sanitizer_style": str(getattr(defense, "style", "")),
            "sanitizer_channels": [str(c) for c in getattr(defense, "channels", []) or []],
            "redact_values": bool(getattr(privacy, "redact_values", True)),
            "store_raw_traces": bool(getattr(privacy, "store_raw_traces", False)),
            "block_on_critical": bool(getattr(scoring, "block_on_critical", True)),
        })
    return out
