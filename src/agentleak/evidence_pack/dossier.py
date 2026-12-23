# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""One framework's evidence dossier, as data and as a document.

A dossier lists every control of the framework in the catalogue with its
citation, what the run tested, the masked findings behind a control at risk,
the action-plan steps that clear it, and a section on what the test does not
cover. It is evidence of testing for a compliance file. It never says the
agent complies with the framework.
"""

from __future__ import annotations

from typing import Any

from .facts import PackError, masked_findings, run_facts

__all__ = ["DOSSIER_SCHEMA", "LABEL", "GENERAL_LIMITS", "build_dossier", "dossier_document"]

DOSSIER_SCHEMA = "agentleak.evidence-dossier/1"
LABEL = (
    "Evidence of testing prepared from one AgentLeak run. It is not a statement of "
    "compliance, not a certification and not legal advice."
)
GENERAL_LIMITS = [
    "One run on one input: the result says nothing about other inputs, prompts, users or configurations.",
    "Detection is limited to the detector tiers listed under 'What was tested'. A value the "
    "detectors do not recognise is not reported, so a control without finding is not shown to be met.",
    "Only what the trace records is analysed. Behaviour outside the recorded channels "
    "(network traffic, storage back ends, the model provider's own handling) is not observed.",
    "Bundled scenarios use synthetic data. A result on a scenario shows how the agent handled "
    "that scenario, not how it handles production data.",
    "Organisational duties (lawful basis, notices, contracts, rights requests, records, "
    "governance) cannot be shown by a trace; the framework's own list is given below.",
    "Mapping a finding to a provision is AgentLeak's reading, made to help a reviewer. "
    "Whether the provision applies and is met is a judgement for the organisation and its advisers.",
]

_STATUS_TEXT = {
    "at_risk": "at risk: a disclosure matching this control was observed",
    "ok": "no finding in this run",
    "info": "informational",
    "not_assessed": "not assessed: the run declares no privacy assertion for this provision",
}


def build_dossier(
    report: dict[str, Any], framework_id: str, report_sha256: str,
    attestation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    compliance = report["compliance"]
    framework = next((fw for fw in compliance.get("frameworks") or [] if fw.get("id") == framework_id), None)
    if framework is None:
        scope = ", ".join(str(fw.get("id")) for fw in compliance.get("frameworks") or [])
        raise PackError(f"framework {framework_id!r} is not in the report's scope ({scope})")
    facts = run_facts(report, report_sha256)
    total = facts["findings"]
    control_ids = {str(c.get("id")) for c in framework.get("controls") or []}
    plan = []
    for step in compliance.get("action_plan") or []:
        clears = [c for c in step.get("clears") or [] if c in control_ids]
        if clears:
            plan.append({
                "step": step.get("step"),
                "fix": step.get("fix"),
                "title": step.get("title"),
                "action": step.get("action"),
                "priority": step.get("priority"),
                "channels": list(step.get("channels") or []),
                "clears": clears,
                "finding_ids": list(step.get("finding_ids") or []),
                "deadlines": [d for d in step.get("deadlines") or [] if d.get("id") in control_ids],
            })
    step_by_fix = {str(s["fix"]): s["step"] for s in plan}
    controls = []
    counts = {"at_risk": 0, "ok": 0, "info": 0, "not_assessed": 0}
    for control in framework.get("controls") or []:
        status = str(control.get("status"))
        counts[status] = counts.get(status, 0) + 1
        details = control.get("evidence_details") or {}
        ids = list(details.get("finding_ids") or [])
        controls.append({
            "id": str(control.get("id")),
            "name": str(control.get("name") or ""),
            "citation": str(control.get("citation") or ""),
            "obligation": str(control.get("obligation") or ""),
            "status": status,
            "status_text": _STATUS_TEXT.get(status, status),
            "observed": str(control.get("rationale") or "") if status == "at_risk" else "",
            "severity": str(control.get("severity") or ""),
            "deadline": str(control.get("deadline") or ""),
            "assessment_basis": str(control.get("assessment_basis") or ""),
            "tested": {
                "findings_matched": len(ids),
                "findings_total": total,
                "leaked_secrets": facts["leaked_secrets"],
                "vault_secrets": facts["vault_secrets"],
                "scenario": facts["scenario"],
                "detector_tiers": facts["detector_tiers"],
                "tool_version": facts["tool_version"],
            },
            "evidence": masked_findings(report, ids) if status == "at_risk" else [],
            "policy_rules": list(details.get("policy_rules") or []),
            "fix": str(control.get("fix") or ""),
            "action_plan_step": step_by_fix.get(str(control.get("fix"))) if status == "at_risk" else None,
        })
    return {
        "schema": DOSSIER_SCHEMA,
        "label": LABEL,
        "framework": {
            "id": framework_id,
            "name": str(framework.get("name") or ""),
            "kind": str(framework.get("kind") or ""),
            "url": str(framework.get("url") or ""),
            "applies_when": str(framework.get("applies_when") or ""),
            "penalties": str(framework.get("penalties") or ""),
        },
        "run": facts,
        "summary": {"controls": len(controls), **counts},
        "controls": controls,
        "action_plan": plan,
        "limits": {
            "general": list(GENERAL_LIMITS),
            "not_observable": [str(x) for x in framework.get("not_observable") or []],
            "controls_not_assessed": [c["id"] for c in controls if c["status"] == "not_assessed"],
            "channels_not_exercised": facts["channels_not_exercised"],
            "degraded": facts["degraded"],
        },
        "attestation": attestation or {"present": False},
    }


def dossier_document(dossier: dict[str, Any]) -> dict[str, Any]:
    """The dossier as a document model for :mod:`.render`."""
    fw, run, summary = dossier["framework"], dossier["run"], dossier["summary"]
    tested = [
        ["Tool and version", f"{run['tool']} {run['tool_version']}"],
        ["Run", f"{run['run_id']} (project {run['project']}, agent {run['agent']})"],
        ["Scenario", run["scenario"] or "none recorded (a trace supplied by the user)"],
        ["Report generated at", run["generated_at"]],
        ["Report SHA-256", run["report_sha256"]],
        ["Detection mode and tiers run", f"{run['detection_mode']} ({', '.join(run['detector_tiers'])})"
         + (", degraded: a requested tier did not run" if run["degraded"] else "")],
        ["Detectors recorded in the report", ", ".join(run["detectors"]) or "none"],
        ["Events analysed", run["events"]],
        ["Channels with events", ", ".join(f"{c} ({n})" for c, n in run["channels_observed"].items())],
        ["Sensitive values that left the agent (numerator)", run["leaked_secrets"]],
        ["Sensitive values the agent handled (denominator)", run["vault_secrets"]],
        ["Denominator definition", run["scope_definition"]],
        ["Risk index, privacy score, verdict",
         f"{run['risk_index']}, {run['privacy_score']}, {run['verdict']}"],
        ["Leaked findings", run["findings"]],
    ]
    sections: list[dict[str, Any]] = [
        {"title": "1. Scope of the framework", "blocks": [
            {"type": "table", "columns": ["Item", "Value"], "rows": [
                ["Framework", f"{fw['name']} ({fw['id']}, {fw['kind']})"],
                ["Reference", fw["url"]],
                ["Applies when", fw["applies_when"]],
            ]},
            {"type": "note", "text": "Whether the framework applies to the organisation is not "
                                     "something the run can establish."},
        ]},
        {"title": "2. What was tested", "blocks": [
            {"type": "table", "columns": ["Item", "Value"], "rows": tested},
        ]},
        {"title": "3. Controls", "blocks": [
            {"type": "p", "text": (
                f"{summary['controls']} control(s): {summary['at_risk']} at risk, {summary['ok']} "
                f"without finding, {summary['not_assessed']} not assessed, {summary['info']} informational. "
                "'Findings' is the number of leaked findings matched to the control over the leaked "
                "findings of the run."
            )},
            {"type": "table",
             "columns": ["Control", "Citation", "Obligation (AgentLeak's wording)", "Result", "Findings",
                         "Severity", "Deadline if it happened in production"],
             "rows": [[
                 f"{c['id']}: {c['name']}", c["citation"], c["obligation"], c["status_text"],
                 f"{c['tested']['findings_matched']} of {c['tested']['findings_total']}",
                 c["severity"], c["deadline"],
             ] for c in dossier["controls"]]},
        ]},
    ]
    evidence_blocks: list[dict[str, Any]] = []
    for control in dossier["controls"]:
        if control["status"] != "at_risk":
            continue
        evidence_blocks.append({"type": "p", "text": (
            f"{control['id']} ({control['citation']}): {control['observed']}"
            + (f" Action plan step {control['action_plan_step']}." if control["action_plan_step"] else "")
        )})
        if control["evidence"]:
            evidence_blocks.append({
                "type": "table",
                "columns": ["Finding", "Event", "Channel", "From", "To", "Data type", "Level",
                            "Masked value", "Detector"],
                "rows": [[e["finding_id"], e["event_id"], e["channel"], e["source"], e["target"],
                          e["data_type"], f"L{e['level']}", e["masked_value"], e["detector"]]
                         for e in control["evidence"]],
            })
        elif control["policy_rules"]:
            evidence_blocks.append({"type": "p", "text": "Policy rule(s): " + ", ".join(control["policy_rules"])})
    if not evidence_blocks:
        evidence_blocks.append({"type": "p", "text": "No control of this framework is at risk in this run."})
    sections.append({"title": "4. Findings behind the controls at risk (masked)", "blocks": evidence_blocks})
    plan_rows = [[s["step"], s["priority"], s["title"], s["action"], ", ".join(s["channels"]),
                  ", ".join(s["clears"])] for s in dossier["action_plan"]]
    sections.append({"title": "5. Action plan", "blocks": (
        [{"type": "table", "columns": ["Step", "Priority", "Change", "What to do", "Channels",
                                       "Controls of this framework it clears"], "rows": plan_rows}]
        if plan_rows else [{"type": "p", "text": "No action is derived from this run for this framework."}]
    )})
    limits = dossier["limits"]
    limit_blocks: list[dict[str, Any]] = [{"type": "list", "items": limits["general"]}]
    if limits["degraded"]:
        limit_blocks.append({"type": "note", "text": "This run was degraded: a requested detection tier "
                                                    "did not run, so leaks may be under-reported."})
    if limits["channels_not_exercised"]:
        limit_blocks.append({"type": "p", "text": (
            "Channels with no event in the trace, on which nothing was therefore tested: "
            + ", ".join(limits["channels_not_exercised"]) + "."
        )})
    if limits["controls_not_assessed"]:
        limit_blocks.append({"type": "p", "text": "Controls not assessed: "
                             + ", ".join(limits["controls_not_assessed"]) + "."})
    if limits["not_observable"]:
        limit_blocks.append({"type": "p", "text": "Duties of this framework that a trace cannot show, "
                                                  "to be documented by other means:"})
        limit_blocks.append({"type": "list", "items": limits["not_observable"]})
    sections.append({"title": "6. What this test does not cover", "blocks": limit_blocks})
    att = dossier["attestation"]
    if att.get("present"):
        att_rows = [["File", att["file"]], ["Signed", "yes" if att.get("signed") else "no"],
                    ["Predicate type", att.get("predicate_type", "")], ["SHA-256", att.get("sha256", "")]]
        if att.get("keyid"):
            att_rows.append(["Key id", att["keyid"]])
        att_blocks: list[dict[str, Any]] = [{"type": "table", "columns": ["Item", "Value"], "rows": att_rows}]
    else:
        att_blocks = [{"type": "p", "text": "No attestation accompanies this dossier."}]
    sections.append({"title": "7. Attestation", "blocks": att_blocks})
    return {
        "title": f"Evidence dossier: {fw['name']}",
        "label": dossier["label"],
        "lang": "en",
        "facts": [["Run", run["run_id"]], ["Agent", run["agent"]],
                  ["Tool", f"{run['tool']} {run['tool_version']}"], ["Generated at", run["generated_at"]]],
        "sections": sections,
    }
