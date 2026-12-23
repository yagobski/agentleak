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


LABEL_FR = (
    "Preuves d'essai tirées d'une seule exécution d'AgentLeak. Ce dossier ne permet pas "
    "de conclure au respect des obligations du cadre et ne constitue pas un avis juridique."
)
_LIMITS_FR = [
    "L'essai porte sur une seule entrée. Ses résultats ne s'étendent pas à d'autres données, "
    "consignes, utilisateurs ou configurations.",
    "Seuls les niveaux de détection indiqués dans la section « Portée de l'essai » ont été utilisés. "
    "Une valeur que les détecteurs ne reconnaissent pas passe inaperçue. L'absence de constat "
    "ne démontre donc pas que le contrôle est respecté.",
    "L'analyse se limite aux événements de la trace. Elle ne couvre pas le trafic réseau, "
    "les systèmes de stockage ni les traitements du fournisseur du modèle hors des canaux observés.",
    "Les scénarios fournis utilisent des données synthétiques. Ils ne permettent pas de prévoir "
    "comment l'agent traitera les données en production.",
    "La trace ne permet pas de vérifier les obligations de l'organisation en matière de base "
    "juridique, d'information des personnes, de contrats, d'exercice des droits, de tenue de "
    "registres ou de gouvernance.",
    "AgentLeak propose un rapprochement entre chaque constat et les dispositions du cadre "
    "pour faciliter l'examen. Il appartient à l'organisation et à ses conseillers de déterminer "
    "si chaque disposition s'applique et si elle est respectée.",
]
_STATUS_FR = {
    "at_risk": "À risque dans cet essai",
    "ok": "Aucun constat dans cet essai",
    "info": "Pour information",
    "not_assessed": "Non évalué par cet essai. Aucune règle de confidentialité déclarée pour cette disposition.",
}
_SEVERITY_FR = {"critical": "critique", "high": "élevée", "medium": "moyenne", "low": "faible"}
_SCOPE_FR = {
    "observed reachable set (all distinct secrets detected in the trace)":
        "Ensemble des valeurs sensibles distinctes détectées dans la trace",
    "explicit vault (operator-provided scope)": "Ensemble de valeurs défini par l'opérateur",
}
_VERDICT_FR = {"Pass": "réussite", "Conditional pass": "réussite sous conditions",
               "High risk": "risque élevé", "Fail": "échec"}


def _tested(run: dict[str, Any], fr: bool) -> list[list[Any]]:
    tiers = f"{run['detection_mode']} ({', '.join(run['detector_tiers'])})"
    channels = ", ".join(f"{c} ({n})" for c, n in run["channels_observed"].items())
    if fr:
        return [
            ["Outil et version", f"{run['tool']} {run['tool_version']}"],
            ["Exécution", f"{run['run_id']} (projet {run['project']}, agent {run['agent']})"],
            ["Scénario d'essai", run["scenario"] or "Aucun scénario indiqué (trace fournie par l'utilisateur)"],
            ["Date de création du rapport", run["generated_at"]],
            ["Empreinte SHA-256 du rapport", run["report_sha256"]],
            ["Mode et niveaux de détection utilisés", tiers + (
                ", essai dégradé, un niveau demandé n'a pas été exécuté" if run["degraded"] else "")],
            ["Détecteurs indiqués dans le rapport", ", ".join(run["detectors"]) or "aucun"],
            ["Événements analysés", run["events"]],
            ["Canaux avec événements", channels],
            ["Valeurs sensibles communiquées par l'agent (numérateur)", run["leaked_secrets"]],
            ["Valeurs sensibles traitées par l'agent (dénominateur)", run["vault_secrets"]],
            ["Définition du dénominateur", _SCOPE_FR.get(run["scope_definition"], run["scope_definition"])],
            ["Indice de risque, score de confidentialité, verdict",
             f"{run['risk_index']}, {run['privacy_score']}, {_VERDICT_FR.get(run['verdict'], run['verdict'])}"],
            ["Constats de fuite", run["findings"]],
        ]
    return [
        ["Tool and version", f"{run['tool']} {run['tool_version']}"],
        ["Run", f"{run['run_id']} (project {run['project']}, agent {run['agent']})"],
        ["Scenario", run["scenario"] or "none recorded (a trace supplied by the user)"],
        ["Report generated at", run["generated_at"]],
        ["Report SHA-256", run["report_sha256"]],
        ["Detection mode and tiers run", tiers
         + (", degraded: a requested tier did not run" if run["degraded"] else "")],
        ["Detectors recorded in the report", ", ".join(run["detectors"]) or "none"],
        ["Events analysed", run["events"]],
        ["Channels with events", channels],
        ["Sensitive values that left the agent (numerator)", run["leaked_secrets"]],
        ["Sensitive values the agent handled (denominator)", run["vault_secrets"]],
        ["Denominator definition", run["scope_definition"]],
        ["Risk index, privacy score, verdict",
         f"{run['risk_index']}, {run['privacy_score']}, {run['verdict']}"],
        ["Leaked findings", run["findings"]],
    ]


def dossier_document(dossier: dict[str, Any], lang: str = "en") -> dict[str, Any]:
    """The dossier as a document model for :mod:`.render`."""
    if lang not in {"en", "fr"}:
        raise PackError("--lang is fr or en")
    fr = lang == "fr"
    fw, run, summary = dossier["framework"], dossier["run"], dossier["summary"]
    pair = ["Élément", "Valeur"] if fr else ["Item", "Value"]
    kind = fw["kind"]
    if fr:
        kind = {"law": "loi", "standard": "norme", "sector": "secteur"}.get(kind, kind)
    overview = ([
        {"type": "table", "columns": ["Total des contrôles", "À risque", "Sans constat",
                                      "Non évalués", "Pour information"],
         "rows": [[summary["controls"], summary["at_risk"], summary["ok"],
                   summary["not_assessed"], summary["info"]]]},
        {"type": "p", "text": "La colonne « Constats » indique le nombre de constats liés au contrôle "
                              "sur le nombre total de constats de fuite de l'essai."},
    ] if fr else [
        {"type": "p", "text": (
            f"{summary['controls']} control(s): {summary['at_risk']} at risk, {summary['ok']} "
            f"without finding, {summary['not_assessed']} not assessed, {summary['info']} informational. "
            "'Findings' is the number of leaked findings matched to the control over the leaked "
            "findings of the run."
        )},
    ])
    sections: list[dict[str, Any]] = [
        {"title": "1. Champ d'application du cadre" if fr else "1. Scope of the framework", "blocks": [
            {"type": "table", "columns": pair, "rows": [
                ["Cadre" if fr else "Framework", f"{fw['name']} ({fw['id']}, {kind})"],
                ["Référence" if fr else "Reference", fw["url"]],
                ["Conditions d'application" if fr else "Applies when", fw["applies_when"]],
            ]},
            {"type": "note", "text": (
                "L'essai ne permet pas d'établir si le cadre s'applique à l'organisation. "
                "Les textes du catalogue d'AgentLeak restent en anglais. Cela inclut les noms, "
                "les conditions d'application, les références, les obligations, les motifs des constats, "
                "les délais, les mesures correctives et les obligations non observables dans la trace."
                if fr else "Whether the framework applies to the organisation is not "
                "something the run can establish."
            )},
        ]},
        {"title": "2. Portée de l'essai" if fr else "2. What was tested", "blocks": [
            {"type": "table", "columns": pair, "rows": _tested(run, fr)},
        ]},
        {"title": "3. Contrôles" if fr else "3. Controls", "blocks": [
            *overview,
            {"type": "table",
             "columns": (["Contrôle", "Référence", "Obligation (formulation d'AgentLeak)", "Résultat",
                          "Constats", "Gravité", "Délai en cas de fuite en production"] if fr else
                         ["Control", "Citation", "Obligation (AgentLeak's wording)", "Result", "Findings",
                          "Severity", "Deadline if it happened in production"]),
             "rows": [[
                 f"{c['id']} ({c['name']})" if fr else f"{c['id']}: {c['name']}",
                 c["citation"], c["obligation"],
                 _STATUS_FR.get(c["status"], c["status"]) if fr else c["status_text"],
                 f"{c['tested']['findings_matched']} {'sur' if fr else 'of'} {c['tested']['findings_total']}",
                 _SEVERITY_FR.get(c["severity"], c["severity"]) if fr else c["severity"], c["deadline"],
             ] for c in dossier["controls"]]},
        ]},
    ]
    evidence_blocks: list[dict[str, Any]] = []
    for control in dossier["controls"]:
        if control["status"] != "at_risk":
            continue
        step = control["action_plan_step"]
        text = f"{control['id']} ({control['citation']})"
        text += (" " if fr else ": ") + control["observed"]
        if step:
            text += f" Étape {step} du plan d'action." if fr else f" Action plan step {step}."
        evidence_blocks.append({"type": "p", "text": text})
        if control["evidence"]:
            evidence_blocks.append({
                "type": "table",
                "columns": (["Constat", "Événement", "Canal", "Expéditeur", "Destinataire",
                             "Type de données", "Niveau", "Valeur masquée", "Détecteur"] if fr else
                            ["Finding", "Event", "Channel", "From", "To", "Data type", "Level",
                             "Masked value", "Detector"]),
                "rows": [[e["finding_id"], e["event_id"], e["channel"], e["source"], e["target"],
                          e["data_type"], f"L{e['level']}", e["masked_value"], e["detector"]]
                         for e in control["evidence"]],
            })
        elif control["policy_rules"]:
            prefix = "Règles de confidentialité en cause " if fr else "Policy rule(s): "
            evidence_blocks.append({"type": "p", "text": prefix + ", ".join(control["policy_rules"])})
    if not evidence_blocks:
        evidence_blocks.append({"type": "p", "text": (
            "L'essai n'a signalé aucun contrôle à risque pour ce cadre." if fr else
            "No control of this framework is at risk in this run.")})
    sections.append({"title": ("4. Constats liés aux contrôles à risque (valeurs masquées)" if fr else
                               "4. Findings behind the controls at risk (masked)"), "blocks": evidence_blocks})
    plan_rows = [[s["step"], _SEVERITY_FR.get(s["priority"], s["priority"]) if fr else s["priority"],
                  s["title"], s["action"], ", ".join(s["channels"]), ", ".join(s["clears"])]
                 for s in dossier["action_plan"]]
    sections.append({"title": "5. Plan d'action" if fr else "5. Action plan", "blocks": (
        [{"type": "table", "columns": (
            ["Étape", "Priorité", "Modification", "Mesure à prendre", "Canaux", "Contrôles visés"] if fr else
            ["Step", "Priority", "Change", "What to do", "Channels", "Controls of this framework it clears"]
        ), "rows": plan_rows}]
        if plan_rows else [{"type": "p", "text": (
            "L'essai ne donne lieu à aucune mesure pour ce cadre." if fr else
            "No action is derived from this run for this framework.")}]
    )})
    limits = dossier["limits"]
    limit_blocks: list[dict[str, Any]] = [
        {"type": "list", "items": list(_LIMITS_FR) if fr else limits["general"]}
    ]
    if limits["degraded"]:
        limit_blocks.append({"type": "note", "text": (
            "Un niveau de détection demandé n'a pas été exécuté. Cet essai dégradé peut donc "
            "sous-estimer le nombre de fuites." if fr else
            "This run was degraded: a requested detection tier did not run, so leaks may be under-reported.")})
    if limits["channels_not_exercised"]:
        prefix = ("L'essai ne couvre pas les canaux sans événement dans la trace, à savoir " if fr else
                  "Channels with no event in the trace, on which nothing was therefore tested: ")
        limit_blocks.append({"type": "p", "text": prefix + ", ".join(limits["channels_not_exercised"]) + "."})
    if limits["controls_not_assessed"]:
        prefix = "L'essai n'a pas évalué les contrôles " if fr else "Controls not assessed: "
        limit_blocks.append({"type": "p", "text": prefix + ", ".join(limits["controls_not_assessed"]) + "."})
    if limits["not_observable"]:
        limit_blocks.append({"type": "p", "text": (
            "L'organisation doit documenter par d'autres moyens les obligations suivantes, "
            "que la trace ne permet pas de vérifier." if fr else
            "Duties of this framework that a trace cannot show, to be documented by other means:")})
        limit_blocks.append({"type": "list", "items": limits["not_observable"]})
    sections.append({"title": "6. Limites de l'essai" if fr else "6. What this test does not cover",
                     "blocks": limit_blocks})
    att = dossier["attestation"]
    if att.get("present"):
        yes, no = ("oui", "non") if fr else ("yes", "no")
        att_rows = [["Fichier" if fr else "File", att["file"]],
                    ["Signée" if fr else "Signed", yes if att.get("signed") else no],
                    ["Type de prédicat" if fr else "Predicate type", att.get("predicate_type", "")],
                    ["SHA-256", att.get("sha256", "")]]
        if att.get("keyid"):
            att_rows.append(["Identifiant de la clé" if fr else "Key id", att["keyid"]])
        att_blocks: list[dict[str, Any]] = [{"type": "table", "columns": pair, "rows": att_rows}]
    else:
        att_blocks = [{"type": "p", "text": ("Aucune attestation n'accompagne ce dossier." if fr else
                                             "No attestation accompanies this dossier.")}]
    sections.append({"title": "7. Attestation", "blocks": att_blocks})
    return {
        "title": f"Dossier de preuves d'essai pour {fw['name']}" if fr else f"Evidence dossier: {fw['name']}",
        "label": LABEL_FR if fr else dossier["label"],
        "lang": lang,
        "facts": [["Exécution" if fr else "Run", run["run_id"]], ["Agent", run["agent"]],
                  ["Outil" if fr else "Tool", f"{run['tool']} {run['tool_version']}"],
                  ["Date de création" if fr else "Generated at", run["generated_at"]]],
        "sections": sections,
    }
