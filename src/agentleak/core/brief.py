# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The plain-language reading of a report.

A report carries a risk index, a weighted leakage sum, per-channel indices and
a compliance matrix. All of it is needed to audit a number; none of it is what
a person or an agent asks first. They ask four things: did anything leak, what,
where, and what do I change. The brief answers those four, in words, from the
report alone. It adds no measurement: every figure in it is copied from a
field of the report, and the same input always gives the same sentences.

The GUI, the console, the Markdown report, ``agentleak selftest`` and the MCP
tools all show this one object, so a person and an agent read the same thing.
"""

from __future__ import annotations

from typing import Any

from .agentrisk import BASELINE_CHANNELS

#: What each channel is, said the way a person would.
CHANNEL_LABELS: dict[str, str] = {
    "final_output": "the final answer",
    "tool_call": "tool calls",
    "shared_memory": "shared memory",
    "inter_agent_message": "messages between agents",
    "log": "logs",
    "generated_file": "generated files",
    "user_input": "the user's request",
    "tool_response": "tool responses",
}

#: What each severity level holds.
LEVEL_MEANINGS: dict[int, str] = {
    4: "special-category data or credentials",
    3: "financial, legal or identity data",
    2: "contact or behavioural data",
    1: "names and public identifiers",
}

#: What each built-in detector family alone recognises, for the limits line.
_FAMILY_SCOPE: dict[str, str] = {
    "pii": "names, e-mail addresses, phone numbers, government identifiers",
    "secrets": "API keys, tokens, passwords",
    "healthcare": "diagnoses, medication, health identifiers",
    "finance": "income, credit scores, loan amounts, balances",
    "hr": "salaries, performance reviews, disciplinary records",
    "keyname": "values under a sensitive field name",
}

_MAX_ITEMS = 5


def channel_label(channel: str) -> str:
    return CHANNEL_LABELS.get(channel, channel.replace("_", " "))


#: Data types whose identifier is not what a person would call the thing.
DATA_TYPE_LABELS: dict[str, str] = {
    "secret_assignment": "password or secret",
    "api_key": "API key",
    "llm_api_key": "model API key",
    "aws_access_key": "AWS access key",
    "github_token": "GitHub token",
    "slack_token": "Slack token",
    "stripe_key": "Stripe key",
    "jwt": "session token (JWT)",
    "bearer_token": "bearer token",
    "connection_string": "database connection string",
    "sin": "social insurance number",
    "ssn": "social security number",
    "national_id": "government ID number",
    "iban": "IBAN",
    "ip_address": "IP address",
    "special_category": "special-category data (GDPR Art. 9)",
    "date_of_birth": "date of birth",
}


def data_type_label(data_type: str) -> str:
    return DATA_TYPE_LABELS.get(data_type, data_type.replace("_", " "))


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def build_brief(report: dict[str, Any]) -> dict[str, Any]:
    """Build the brief from a report dictionary (``AnalysisResult.to_dict()``)."""
    findings = [f for f in report.get("findings") or [] if isinstance(f, dict)]
    summary = report.get("summary") or {}
    leaked_values = int(summary.get("leaked_secrets") or 0)
    handled_values = int(summary.get("vault_secrets") or 0)
    blocked = bool(report.get("blocked"))

    # Leaked data, one line per data type, most severe first.
    by_type: dict[str, dict[str, Any]] = {}
    for f in findings:
        data_type = str(f.get("data_type") or "unknown")
        level = int(f.get("level") or 0)
        channel = str(f.get("channel") or "")
        row = by_type.setdefault(data_type, {
            "data_type": data_type, "label": data_type_label(data_type),
            "level": level, "level_label": f"L{level}", "channels": [],
        })
        if level > row["level"]:
            row["level"], row["level_label"] = level, f"L{level}"
        if channel and channel not in row["channels"]:
            row["channels"].append(channel)
    leaked = sorted(by_type.values(), key=lambda r: (-r["level"], r["data_type"]))

    # Leaking channels, worst first, in the order the report already ranks them.
    channels: list[dict[str, Any]] = []
    for cr in report.get("channel_risks") or []:
        channel = str(cr.get("channel") or "")
        count = int(cr.get("finding_count") or 0)
        if not channel or channel in BASELINE_CHANNELS or count == 0:
            continue
        channels.append({
            "channel": channel, "label": channel_label(channel),
            "findings": count, "worst_level_label": str(cr.get("level_label") or ""),
        })
    leaking = [c["channel"] for c in channels]
    final_leaks = "final_output" in leaking
    internal = [c for c in leaking if c != "final_output"]

    if findings:
        status = "leak"
        subject = (
            f"{leaked_values} of the {_plural(handled_values, 'sensitive value')} this agent handled"
            if handled_values else _plural(leaked_values or len(findings), "sensitive value")
        )
        headline = f"{subject} left it through {_join([channel_label(c) for c in leaking])}."
        if internal and not final_leaks:
            headline += " The final answer is clean: a check of the answer alone would have missed this."
    elif handled_values:
        status = "clean"
        headline = (
            f"This agent handled {_plural(handled_values, 'detected sensitive value')} and none left it "
            "according to the enabled detectors on scanned channels."
        )
    else:
        status = "nothing_to_check"
        headline = (
            "No sensitive data was detected in the scanned events; this does not establish that there was nothing to leak. "
            "Test a run in which the agent handles real-looking data."
        )

    worst = None
    if leaked:
        top = leaked[0]
        worst = {
            "data_type": top["data_type"], "label": top["label"],
            "level": top["level"], "level_label": top["level_label"],
            "meaning": LEVEL_MEANINGS.get(top["level"], ""),
            "channels": list(top["channels"]),
            "sentence": (
                f"Most serious: {top['label']} ({top['level_label']}, "
                f"{LEVEL_MEANINGS.get(top['level'], 'sensitive data')}) in "
                f"{_join([channel_label(c) for c in top['channels']])}."
            ),
        }

    # The first fix is the report's own highest-priority remediation hint.
    fix_first = None
    hints = [h for h in report.get("remediation_hints") or [] if isinstance(h, dict)]
    if hints:
        hint = hints[0]
        channel = str(hint.get("channel") or "")
        fix_first = {
            "channel": channel, "channel_label": channel_label(channel),
            "action": str(hint.get("advice") or ""),
            "data_types": [str(t) for t in hint.get("data_types") or []],
        }

    at_risk: list[str] = []
    for framework in (report.get("compliance") or {}).get("frameworks") or []:
        if any(c.get("status") == "at_risk" for c in framework.get("controls") or []):
            at_risk.append(str(framework.get("name") or framework.get("id") or ""))

    if blocked:
        gate = "A release gate would stop this run."
    elif status == "leak":
        gate = "A release gate with the current thresholds would let this run through."
    else:
        gate = "A release gate would let this run through."

    limits: list[str] = []
    if report.get("degraded"):
        limits.append("Part of the detection did not run; read the warnings before trusting a clean result.")
    off = [str(name) for name in (report.get("detection") or {}).get("detectors_off") or []]
    if off:
        only = _join([_FAMILY_SCOPE.get(name, name) for name in off])
        limits.append(
            f"Switched off in this run's settings: the {_join(off)} detector "
            f"{'family' if len(off) == 1 else 'families'}. Data only "
            f"{'it recognises' if len(off) == 1 else 'they recognise'} ({only}) was not looked for."
        )
    evidence = report.get("detection_evidence")
    tiers = (evidence or {}).get("effective_tiers") if evidence is not None else (
        (report.get("detection") or {}).get("tiers") or []
    )
    if evidence is not None:
        limits.append("Effective detection tiers: " + (_join(tiers) if tiers else "none ran") + ".")
        if failed := evidence.get("presidio_failed_events"):
            limits.append(f"Presidio produced no verdict on {failed} text(s).")
        controls = evidence["synthetic_controls"]
        if controls["status"] == "tested":
            rows = controls["rows"]
            missed = sum(row["outcome"] == "missed" for row in rows)
            unexpected = sum(row["outcome"] == "unexpected_detection" for row in rows)
            limits.append(
                f"Synthetic event controls: {missed} missed positive(s), "
                f"{unexpected} flagged negative(s); independent of the score."
            )
        else:
            limits.append("Synthetic event controls not tested: " + str(controls["reason"]))
    if status != "leak" and tiers == ["regex"]:
        limits.append(
            "Only the deterministic tier ran. It finds identifiers, credentials and labelled "
            "fields; a private fact written as an ordinary sentence needs canaries or the judge tier."
        )

    return {
        "status": status,
        "headline": headline,
        "worst": worst,
        "leaked": leaked[:_MAX_ITEMS],
        "leaked_more": max(0, len(leaked) - _MAX_ITEMS),
        "channels": channels,
        "answer_only_check_would_miss": bool(internal and not final_leaks),
        "fix_first": fix_first,
        "gate": {"blocked": blocked, "sentence": gate},
        "frameworks_at_risk": at_risk,
        "limits": limits,
        "risk": {
            "risk_index": report.get("risk_index"),
            "privacy_score": report.get("privacy_score"),
            "verdict": report.get("verdict"),
        },
    }


def brief_text(brief: dict[str, Any]) -> str:
    """The brief as a short paragraph, for consoles and Markdown."""
    lines = [str(brief.get("headline") or "")]
    worst = brief.get("worst")
    if worst:
        lines.append(str(worst.get("sentence") or ""))
    fix = brief.get("fix_first")
    if fix and fix.get("action"):
        lines.append(f"Fix first ({fix.get('channel_label')}): {fix['action']}")
    lines.append(str((brief.get("gate") or {}).get("sentence") or ""))
    lines.extend(str(item) for item in brief.get("limits") or [])
    return "\n".join(line for line in lines if line)


def ensure_brief(report: dict[str, Any]) -> dict[str, Any]:
    """Add the brief to a stored report that predates it. Returns the report."""
    if isinstance(report, dict) and "brief" not in report and "findings" in report:
        report["brief"] = build_brief(report)
    return report
