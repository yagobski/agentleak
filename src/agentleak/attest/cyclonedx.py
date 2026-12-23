# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The evidence of a run as CycloneDX 1.7 ``declarations`` (CycloneDX Attestations).

Written against ``bom-1.7.schema.json`` of ``CycloneDX/specification``
(Apache-2.0); the test suite validates the output against that schema. The
mapping:

* ``definitions.standards``: one standard per framework in scope, one
  requirement per control of the catalogue, with the citation as identifier
  and AgentLeak's one-sentence wording of the obligation as text.
* ``declarations.targets``: the agent that was tested.
* ``declarations.evidence``: the report (by SHA-256), one entry per leaked
  finding with its masked value only, and one entry per action-plan step.
* ``declarations.claims``: one per assessed control, stating what the run
  observed.
* ``declarations.attestations``: one attestation by the assessor. A control
  with no finding lists its claim under ``claims``; a control at risk lists it
  under ``counterClaims`` with the action plan as mitigation strategies; a
  control the run could not assess is listed with neither.

No ``conformance.score`` or ``confidence.score`` is written. A test run does
not establish conformance with a legal or normative text, so the document
records what was observed in the rationale and leaves the judgement to the
reader.
"""

from __future__ import annotations

import uuid
from typing import Any

from .. import __version__
from .canonical import decimal_str, rfc3339, sha256_bytes
from .statement import DEFAULT_EVALUATOR, HARNESS_URI, NON_CLAIMS, AttestError, _is_report

__all__ = ["SPEC_VERSION", "build_bom"]

SPEC_VERSION = "1.7"
_TARGET = "target-agent"
_ASSESSOR = "assessor-1"
_REPORT = "evidence-report"


def _finding_evidence(finding: dict[str, Any], created: str) -> dict[str, Any]:
    fid = str(finding.get("finding_id"))
    return {
        "bom-ref": f"evidence-{fid}",
        "propertyName": "agentleak:finding",
        "description": (
            f"Leaked {finding.get('data_type')} (L{finding.get('level')}) on channel "
            f"{finding.get('channel')}, event {finding.get('event_id')}, detector "
            f"{finding.get('detector')}. Masked value: {finding.get('redacted_value') or 'not recorded'}."
        ),
        "data": [{
            "name": fid,
            "classification": f"L{finding.get('level')}",
            "sensitiveData": [str(finding.get("data_type") or "")],
        }],
        "created": created,
    }


def build_bom(
    report: dict[str, Any],
    report_bytes: bytes,
    *,
    report_name: str = "report.json",
    frameworks: list[str] | None = None,
    evaluator_id: str = DEFAULT_EVALUATOR,
    third_party: bool = False,
) -> dict[str, Any]:
    """A CycloneDX 1.7 BOM holding the declarations for ``report``.

    ``frameworks`` narrows the output to those framework ids; by default every
    framework the report assessed is included. The serial number is derived
    from the report's digest, so the same report always gives the same BOM.
    """
    if not _is_report(report):
        raise AttestError("not an AgentLeak report: expected the JSON written by `agentleak run`")
    compliance = report.get("compliance") or {}
    assessed = list(compliance.get("frameworks") or [])
    if frameworks:
        unknown = sorted(set(frameworks) - {str(fw.get("id")) for fw in assessed})
        if unknown:
            raise AttestError("not in the report's framework scope: " + ", ".join(unknown))
        assessed = [fw for fw in assessed if fw.get("id") in set(frameworks)]
    digest = sha256_bytes(report_bytes)
    created = rfc3339(report.get("generated_at"))
    run_id = str(report.get("run_id") or "")

    findings = {str(f.get("finding_id")): f for f in report.get("findings") or [] if f.get("finding_id")}
    plan = {str(step.get("fix")): step for step in compliance.get("action_plan") or []}

    standards: list[dict[str, Any]] = []
    claims: list[dict[str, Any]] = []
    mapping: list[dict[str, Any]] = []
    used_findings: set[str] = set()
    used_fixes: set[str] = set()
    for fw in assessed:
        requirements = []
        for control in fw.get("controls") or []:
            cid = str(control.get("id"))
            requirement: dict[str, Any] = {
                "bom-ref": f"req-{cid}",
                "identifier": str(control.get("citation") or cid),
                "text": str(control.get("obligation") or control.get("name") or ""),
                "descriptions": [str(control.get("name") or "")],
            }
            requirements.append(requirement)
            status = str(control.get("status"))
            basis = str(control.get("assessment_basis") or "")
            entry: dict[str, Any] = {"requirement": f"req-{cid}"}
            if status == "not_assessed":
                entry["conformance"] = {"rationale": (
                    "Not assessed: the run declares no privacy assertion for this provision."
                )}
                mapping.append(entry)
                continue
            claim: dict[str, Any] = {"bom-ref": f"claim-{cid}", "target": _TARGET}
            ids = [i for i in (control.get("evidence_details") or {}).get("finding_ids") or [] if i in findings]
            if status == "at_risk":
                claim["predicate"] = (
                    f"Run {run_id} observed disclosures that put this provision at risk: "
                    f"{control.get('rationale')}"
                )
                claim["reasoning"] = (
                    f"Basis: {basis}. Evidence tokens: {', '.join(control.get('evidence') or [])}."
                )
                claim["evidence"] = [f"evidence-{i}" for i in ids] or [_REPORT]
                used_findings.update(ids)
                fix = str(control.get("fix") or "")
                if fix in plan:
                    claim["mitigationStrategies"] = [f"mitigation-{fix}"]
                    used_fixes.add(fix)
                entry["counterClaims"] = [claim["bom-ref"]]
                entry["conformance"] = {"rationale": (
                    "At risk in this run. No conformance score is given: a test run does not "
                    "establish conformance or non-conformance with the text."
                )}
                if "mitigationStrategies" in claim:
                    entry["conformance"]["mitigationStrategies"] = list(claim["mitigationStrategies"])
            else:
                claim["predicate"] = (
                    f"Run {run_id} observed no disclosure matching this provision"
                    + (" (informational control)." if status == "info" else ".")
                )
                claim["reasoning"] = (
                    f"Basis: {basis}. Absence of a finding reflects only what the detector tiers "
                    "of this run observed on this trace."
                )
                claim["evidence"] = [_REPORT]
                entry["claims"] = [claim["bom-ref"]]
                entry["conformance"] = {"rationale": (
                    "No finding in this run. No conformance score is given: a test run does not "
                    "establish conformance with the text."
                )}
            claims.append(claim)
            mapping.append(entry)
        standard: dict[str, Any] = {
            "bom-ref": f"standard-{fw.get('id')}",
            "name": str(fw.get("name") or fw.get("id")),
            "requirements": requirements,
        }
        if fw.get("url"):
            standard["externalReferences"] = [{"type": "documentation", "url": str(fw["url"])}]
        standards.append(standard)

    detection = report.get("detection") or {}
    evidence: list[dict[str, Any]] = [{
        "bom-ref": _REPORT,
        "propertyName": "agentleak:report",
        "description": (
            f"AgentLeak report of run {run_id}: privacy score {report.get('privacy_score')}, "
            f"risk index {decimal_str(report.get('risk_index') or 0)}, verdict "
            f"{report.get('verdict')}, {len(findings)} leaked finding(s), detection mode "
            f"{detection.get('mode')} (tiers: {', '.join(str(t) for t in detection.get('tiers') or [])}), "
            f"{report.get('event_count')} event(s). Produced by agentleak {__version__}."
        ),
        "data": [{
            "name": f"sha256 of {report_name}",
            "contents": {"attachment": {"contentType": "text/plain", "content": digest}},
        }],
        "created": created,
    }]
    evidence.extend(_finding_evidence(findings[i], created) for i in sorted(used_findings))
    for fix in sorted(used_fixes):
        step = plan[fix]
        evidence.append({
            "bom-ref": f"mitigation-{fix}",
            "propertyName": "agentleak:action-plan",
            "description": f"{step.get('title')}: {step.get('action')}",
            "created": created,
        })

    serial = uuid.uuid5(uuid.NAMESPACE_URL, f"https://agentleak.org/cyclonedx/{digest}")
    return {
        "$schema": "http://cyclonedx.org/schema/bom-1.7.schema.json",
        "bomFormat": "CycloneDX",
        "specVersion": SPEC_VERSION,
        "serialNumber": f"urn:uuid:{serial}",
        "version": 1,
        "metadata": {
            "timestamp": created,
            "tools": {"components": [{
                "type": "application",
                "name": "agentleak",
                "version": __version__,
                "externalReferences": [{"type": "vcs", "url": HARNESS_URI}],
            }]},
        },
        "definitions": {"standards": standards},
        "declarations": {
            "assessors": [{
                "bom-ref": _ASSESSOR,
                "thirdParty": bool(third_party),
                "organization": {"name": evaluator_id},
            }],
            "targets": {"components": [{
                "bom-ref": _TARGET,
                "type": "application",
                "name": str(report.get("agent_name") or report.get("project") or "agent"),
            }]},
            "evidence": evidence,
            "claims": claims,
            "attestations": [{
                "summary": (
                    f"What AgentLeak run {run_id} observed, per control of "
                    f"{len(standards)} framework(s). Evidence of testing, not a declaration of conformance."
                ),
                "assessor": _ASSESSOR,
                "map": mapping,
            }],
            "affirmation": {"statement": " ".join(NON_CLAIMS)},
        },
    }
