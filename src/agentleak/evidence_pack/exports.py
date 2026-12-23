# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Machine-readable evidence of testing for the frameworks in a pack."""

from __future__ import annotations

import csv
import io
import re
import uuid
from typing import Any

from .facts import PackError
from .render import _line


def _cell(value: str) -> str:
    """Keep spreadsheet formula prefixes inert, including after leading whitespace."""
    if re.match(r"[\s\x00-\x1f\ufeff\u200b]*[=+@＝＋－＠\t\r\n-]", value):
        return "'" + value
    return value


def controls_csv(dossiers: list[dict[str, Any]], engine_version: str) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["framework_id", "control_id", "citation", "status", "finding_count",
                     "evidence_file", "run_id", "report_sha256", "engine_version", "date"])
    for dossier in dossiers:
        framework_id = dossier["framework"]["id"]
        run = dossier["run"]
        for control in dossier["controls"]:
            row = [
                framework_id, control["id"], control["citation"], control["status"],
                str(control["tested"]["findings_matched"]), f"frameworks/{framework_id}.html",
                run["run_id"], run["report_sha256"], engine_version, run["generated_at"],
            ]
            writer.writerow(_cell(value) for value in row)
    return buf.getvalue().encode("utf-8")


#: The OSCAL release whose assessment-results schema the document follows.
OSCAL_VERSION = "1.2.3"
_OSCAL_NS = "https://agentleak.org/ns/oscal"
_TOKEN_RE = re.compile(r"[^\W\d][\w.\-]*")


def oscal_assessment_results(dossiers: list[dict[str, Any]], report_sha: str) -> dict[str, Any]:
    """The dossiers as one OSCAL assessment-results document, one result per framework.

    An OSCAL finding says an objective is ``satisfied`` or ``not-satisfied``;
    there is no value for "nothing was found". So a control at risk gets a
    finding, against AgentLeak's own test objective and not against the
    provision, and a control without finding gets an observation only. A
    control the run did not assess is listed as excluded.

    Identifiers are derived from the report digest: the same report gives the
    same document.
    """
    def ident(*parts: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, "|".join((_OSCAL_NS, report_sha, *parts))))

    def prop(name: str, value: Any) -> dict[str, str]:
        return {"name": name, "ns": _OSCAL_NS, "value": " ".join(str(value).split()) or "none"}

    def token(value: str) -> str:
        if not _TOKEN_RE.fullmatch(value):
            raise PackError(f"control id {value!r} cannot be written as an OSCAL token")
        return value

    plan = ident("plan")
    results = []
    for dossier in dossiers:
        framework, run = dossier["framework"], dossier["run"]
        observations, findings, reviewed, excluded = [], [], [], []
        for control in dossier["controls"]:
            control_id = token(control["id"])
            if control["status"] not in ("at_risk", "ok"):
                excluded.append({"control-id": control_id})
                continue
            reviewed.append({"control-id": control_id})
            matched = control["tested"]["findings_matched"]
            observation = ident("observation", framework["id"], control_id)
            observations.append({
                "uuid": observation,
                "title": _line(f"Test of {control_id}"),
                "description": _line(
                    f"{matched} finding(s) of the run relate to this control. "
                    + ("" if matched else "No finding means that the detectors listed for the run "
                       "reported none. It does not show that the provision is met.")
                ).strip(),
                "props": [prop("status", control["status"]), prop("citation", control["citation"])],
                "methods": ["TEST"],
                "relevant-evidence": [{
                    "href": f"frameworks/{framework['id']}.html",
                    "description": "The dossier of this framework, with masked values.",
                }],
                "collected": run["generated_at"],
            })
            if control["status"] == "at_risk":
                findings.append({
                    "uuid": ident("finding", framework["id"], control_id),
                    "title": _line(f"Disclosure related to {control_id}"),
                    "description": _line(
                        f"{matched} finding(s) of the run relate to {control['citation']}. Whether "
                        "the provision applies and is met is for the organisation to decide."),
                    "target": {
                        "type": "objective-id",
                        "target-id": f"{control_id}.agentleak-no-disclosure",
                        "description": "AgentLeak test objective: the run shows no disclosure "
                                       "related to this control.",
                        "status": {"state": "not-satisfied", "reason": "fail"},
                    },
                    "related-observations": [{"observation-uuid": observation}],
                })
        if not reviewed:
            # OSCAL requires reviewed controls; a framework where none was
            # assessed has no result to report.
            continue
        selection: dict[str, Any] = {"include-controls": reviewed}
        if excluded:
            selection["exclude-controls"] = excluded
            selection["remarks"] = "Excluded controls were not assessed by this run, or are informational."
        result: dict[str, Any] = {
            "uuid": ident("result", framework["id"]),
            "title": _line(f"AgentLeak test against {framework['name']}"),
            "description": _line(dossier["label"]),
            "start": run["generated_at"],
            "end": run["generated_at"],
            "props": [
                prop("framework-id", framework["id"]), prop("run-id", run["run_id"]),
                prop("report-sha256", report_sha), prop("detection-mode", run["detection_mode"]),
                prop("detector-tiers", ", ".join(run["detector_tiers"])),
                prop("degraded", str(run["degraded"]).lower()),
                prop("risk-index", run["risk_index"]), prop("privacy-score", run["privacy_score"]),
            ],
            "reviewed-controls": {"control-selections": [selection]},
            "observations": observations,
            "remarks": _line(" ".join(dossier["limits"]["general"])),
        }
        if findings:
            result["findings"] = findings
        results.append(result)
    if not results:
        raise PackError("no control was assessed: there is no OSCAL result to write")
    first = dossiers[0]["run"]
    return {"assessment-results": {
        "uuid": ident("document"),
        "metadata": {
            "title": _line(f"AgentLeak evidence of testing, run {first['run_id']}"),
            "last-modified": first["generated_at"],
            "version": report_sha[:16],
            "oscal-version": OSCAL_VERSION,
            "props": [prop("tool", f"{first['tool']} {first['tool_version']}")],
        },
        "import-ap": {"href": f"#{plan}"},
        "results": results,
        "back-matter": {"resources": [{
            "uuid": plan,
            "title": "No OSCAL assessment plan",
            "description": "The run had no OSCAL assessment plan. What was tested is described "
                           "in the dossiers and in report.json.",
        }]},
    }}
