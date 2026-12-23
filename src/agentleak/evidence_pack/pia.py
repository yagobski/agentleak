# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Prefilled drafts of a privacy impact assessment, from the evidence of a run.

Two templates:

* ``law25``: a Québec "évaluation des facteurs relatifs à la vie privée"
  (EFVP). The section order is that of the report template published by the
  Commission d'accès à l'information du Québec (see :data:`SOURCES`).
* ``gdpr-dpia``: a data protection impact assessment with the minimum content
  of GDPR Article 35(7)(a) to (d), completed by the criteria of Annex 2 of the
  Article 29 Working Party guidelines WP 248 rev.01.

A run can prefill what a trace shows: the data categories that left the
agent, the flows per channel and recipient, the sensitive categories, the
measures the run can attest to, and the risks that the findings point to.
Everything else (purpose, legal basis, necessity and proportionality, roles,
consultation, likelihood and severity ratings, approval) is left as a marked
blank for the organisation. The output is a draft prepared from test
evidence. It is not legal advice and it is not a completed assessment.

The guidance is used for its structure only. Headings are short quotations
with attribution; the text of the guides is not reproduced.
"""

from __future__ import annotations

from typing import Any

from .. import __version__
from .facts import data_categories, ensure_report, flows, measures, run_facts

__all__ = ["LABELS", "PIA_SCHEMA", "SOURCES", "TEMPLATES", "build_pia"]

PIA_SCHEMA = "agentleak.pia-draft/1"
TEMPLATES = {"law25": "fr", "gdpr-dpia": "en"}  # template -> default language
LABELS = {
    "en": "Draft prepared from test evidence, not legal advice. Every field marked "
          "'to be completed' is the organisation's to write, and the whole draft is to be reviewed "
          "by the person responsible for privacy before any use.",
    "fr": "Ébauche préparée à partir de preuves d'essai. Ceci n'est pas un avis juridique. Chaque "
          "champ marqué « à compléter » revient à l'organisation, et l'ébauche entière doit être "
          "révisée par la personne responsable de la protection des renseignements personnels "
          "avant tout usage.",
}

#: The official guidance the section structure follows, as read on the date given.
SOURCES: dict[str, dict[str, str]] = {
    "cai_guide": {
        "title": "Réaliser une évaluation des facteurs relatifs à la vie privée. Guide "
                 "d'accompagnement à la démarche et à sa documentation",
        "publisher": "Commission d'accès à l'information du Québec",
        "version": "Version 3.1, avril 2024",
        "url": "https://www.cai.gouv.qc.ca/uploads/pdfs/CAI_GU_EFVP.pdf",
        "read": "2026-12-22",
    },
    "cai_template": {
        "title": "Modèle de rapport d'évaluation des facteurs relatifs à la vie privée",
        "publisher": "Commission d'accès à l'information du Québec",
        "version": "Version 1.1, avril 2024",
        "url": "https://www.cai.gouv.qc.ca/uploads/pdfs/CAI_GAB_RAP_EFVP.docx",
        "read": "2026-12-22",
    },
    "p39_1": {
        "title": "Loi sur la protection des renseignements personnels dans le secteur privé, "
                 "RLRQ c. P-39.1, art. 3.3, 17 et 21",
        "publisher": "LégisQuébec",
        "version": "À jour au 15 octobre 2026",
        "url": "https://www.legisquebec.gouv.qc.ca/fr/document/lc/P-39.1",
        "read": "2026-12-22",
    },
    "gdpr_art35": {
        "title": "Regulation (EU) 2016/679 (GDPR), Article 35(2), 35(7), 35(9) and Article 36(1)",
        "publisher": "EUR-Lex",
        "version": "OJ L 119, 4.5.2016",
        "url": "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0679",
        "read": "2026-12-22",
    },
    "wp248": {
        "title": "Guidelines on Data Protection Impact Assessment (DPIA) and determining whether "
                 "processing is \"likely to result in a high risk\" for the purposes of Regulation "
                 "2016/679, WP 248 rev.01 (Annex 2, criteria for an acceptable DPIA)",
        "publisher": "Article 29 Data Protection Working Party, endorsed by the EDPB",
        "version": "Adopted 4 April 2017, last revised and adopted 4 October 2017",
        "url": "https://ec.europa.eu/newsroom/article29/items/611236",
        "read": "2026-12-22",
    },
}
_TEMPLATE_SOURCES = {"law25": ("cai_template", "cai_guide", "p39_1"), "gdpr-dpia": ("gdpr_art35", "wp248")}

# Life-cycle phase of a disclosure channel. This grouping is AgentLeak's, made
# so the findings land in the risk tables of the CAI template; the draft says so.
_PHASE = {
    "inter_agent_message": "use",
    "tool_call": "communication",
    "final_output": "communication",
    "shared_memory": "retention",
    "log": "retention",
    "generated_file": "retention",
}

_FR_OBLIGATIONS = {
    "law25.sensitive": "Un renseignement sensible (médical, biométrique ou autrement intime) ne peut être "
                       "utilisé ou communiqué à une autre fin qu'avec un consentement manifesté de façon expresse.",
    "law25.confidentiality": "Les mesures de sécurité doivent être raisonnables compte tenu de la sensibilité, "
                             "de la finalité, de la quantité, de la répartition et du support des renseignements.",
    "law25.purpose": "Seuls les renseignements nécessaires peuvent être recueillis, et ils ne peuvent être "
                     "utilisés qu'aux fins pour lesquelles ils ont été recueillis.",
    "law25.third_party": "La communication à un tiers exige le consentement, ou un contrat écrit lorsqu'elle "
                         "est faite à un prestataire qui exécute un mandat ou un contrat de service.",
    "law25.retention": "Lorsque les fins sont accomplies, le renseignement doit être détruit, ou anonymisé "
                       "pour une fin sérieuse et légitime.",
    "law25.incident": "L'entreprise doit prendre les mesures raisonnables pour diminuer les risques de "
                      "préjudice et tenir un registre de tout incident de confidentialité.",
    "law25.incident_notice": "Lorsqu'un incident présente un risque de préjudice sérieux, la Commission d'accès "
                             "à l'information et les personnes concernées doivent être avisées.",
    "law25.cross_subject": "Un renseignement personnel ne peut être communiqué à un tiers sans le consentement "
                           "de la personne concernée.",
    "gdpr.art5.1c": "Les données doivent être adéquates, pertinentes et limitées à ce qui est nécessaire au "
                    "regard des finalités.",
    "gdpr.art5.1b": "Les données ne doivent pas être traitées d'une manière incompatible avec les finalités "
                    "pour lesquelles elles ont été collectées.",
    "gdpr.art5.1e": "Les données ne doivent pas être conservées sous une forme identifiante plus longtemps "
                    "que les finalités ne l'exigent.",
    "gdpr.art5.1f": "Les données doivent être protégées contre le traitement non autorisé et la divulgation "
                    "accidentelle.",
    "gdpr.art9": "Le traitement des catégories particulières est interdit sauf si une condition de "
                 "l'article 9(2) s'applique, avec des garanties appropriées.",
    "gdpr.art25": "Des garanties comme la minimisation et la pseudonymisation doivent être intégrées au "
                  "traitement et s'appliquer par défaut.",
    "gdpr.art28": "Un sous-traitant ne peut recevoir des données qu'en vertu d'un contrat qui le lie aux "
                  "instructions du responsable du traitement.",
    "gdpr.art32": "La sécurité doit garantir la confidentialité constante des systèmes et des services de "
                  "traitement.",
    "gdpr.art32.1a": "Les mesures appropriées comprennent la pseudonymisation et le chiffrement des données.",
    "gdpr.art33": "Une violation doit être notifiée à l'autorité de contrôle sauf si un risque pour les "
                  "personnes est improbable, et toute violation doit être documentée.",
    "gdpr.art34": "Lorsqu'une violation est susceptible d'engendrer un risque élevé, les personnes "
                  "concernées doivent en être informées.",
    "gdpr.art35": "Un traitement susceptible d'engendrer un risque élevé exige une analyse d'impact "
                  "préalable, tenue à jour.",
    "gdpr.cross_subject": "La sécurité doit prévenir la divulgation non autorisée de données ou l'accès non "
                          "autorisé à celles-ci.",
}
_FR_FIXES = {
    "minimise": ("Ne transmettre à chaque étape que les champs dont elle a besoin",
                 "Sélectionner les champs nécessaires à un outil, à un agent ou à une entrée de mémoire et "
                 "retirer les autres avant le transfert. Remplacer les identifiants par une référence opaque "
                 "lorsque l'étape suivante n'a pas besoin de la valeur."),
    "mask": ("Masquer ou pseudonymiser les valeurs sensibles à la frontière",
             "Caviarder, tokeniser ou pseudonymiser les valeurs sensibles avant qu'elles ne quittent l'étape "
             "qui les a lues. Conserver la correspondance dans un coffre que les autres canaux ne peuvent lire."),
    "logs": ("Garder les renseignements personnels et les secrets hors des journaux",
             "Journaliser les noms d'événements, les identifiants d'enregistrements et les résultats, jamais "
             "les contenus. Ajouter un filtre de caviardage au journal."),
    "retention": ("Ne pas conserver ce dont la tâche n'a plus besoin",
                  "Stocker des références plutôt que des valeurs dans la mémoire partagée et les fichiers "
                  "générés, fixer une expiration à ce qui doit être gardé, et le détruire ou l'anonymiser à "
                  "la fin de la tâche."),
    "tools": ("Contrôler ce qui parvient aux outils et aux autres parties",
              "Établir la liste des champs que chaque outil peut recevoir, retirer les autres des arguments, "
              "et confirmer que chaque outil tiers est couvert par un contrat et, lorsque la loi l'exige, "
              "par un consentement."),
    "output": ("Vérifier la réponse avant qu'elle ne sorte",
               "Appliquer un filtre de sortie à la réponse finale et aux fichiers générés : ne retourner que "
               "ce que le demandeur a le droit de voir, et masquer le reste."),
    "secrets": ("Retirer les identifiants d'accès du parcours des données de l'agent",
                "Renouveler chaque identifiant d'accès apparu dans la trace, charger les secrets depuis un "
                "gestionnaire de secrets au moment de l'appel, et ne jamais les placer dans les invites, les "
                "arguments d'outils, la mémoire ou les journaux."),
    "special": ("Isoler les renseignements sensibles",
                "Traiter les renseignements de santé, les identifiants gouvernementaux et les comptes "
                "financiers dans une étape dédiée dotée de ses propres permissions, ne retourner que la "
                "conclusion utile à la tâche, et ne jamais recopier la valeur brute."),
    "incident": ("Traiter la divulgation comme un incident",
                 "L'inscrire au registre des incidents, évaluer le risque pour les personnes concernées et "
                 "préparer les avis que la loi exige. Corriger ensuite le canal en cause et refaire l'essai."),
    "policy": ("Déclarer le contrat de confidentialité et le faire respecter",
               "Indiquer dans privacy_policy les canaux et les types de données interdits pour cet agent, "
               "puis bloquer ou masquer à ces frontières."),
    "gate": ("Ne pas livrer cette version tant que le contrôle ne passe pas",
             "Corriger les canaux en cause, refaire l'essai et ne déployer qu'une exécution que le contrôle "
             "de confidentialité laisse passer."),
}
_FR_NOT_OBSERVABLE = {
    "law25": [
        "art. 3.1 : la personne responsable de la protection des renseignements personnels et les "
        "politiques de gouvernance publiées.",
        "art. 3.3 : l'évaluation des facteurs relatifs à la vie privée du projet qui crée ou modifie ce système.",
        "art. 8 et 8.1 : l'information donnée lors de la collecte, y compris les fonctions "
        "d'identification, de localisation et de profilage.",
        "art. 9.1 : le plus haut niveau de confidentialité par défaut dans les paramètres d'un produit "
        "offert au public.",
        "art. 12.1 : l'avis donné lorsqu'une décision est fondée exclusivement sur un traitement automatisé.",
        "art. 17 : l'évaluation faite avant de communiquer des renseignements personnels à l'extérieur du Québec.",
        "art. 27 et suivants : les demandes d'accès, de rectification et de portabilité.",
    ],
    "gdpr": [
        "art. 6 : une base juridique pour chaque finalité du traitement.",
        "art. 13 et 14 : l'information fournie aux personnes concernées.",
        "art. 15 à 22 : accès, rectification, effacement, portabilité, opposition et décisions automatisées.",
        "art. 30 : le registre des activités de traitement.",
        "art. 37 à 39 : le délégué à la protection des données, lorsqu'il est requis.",
        "art. 44 à 49 : les transferts hors de l'UE/EEE, y compris vers les fournisseurs de modèles et d'outils.",
    ],
}
_STATUS = {
    "en": {"at_risk": "At risk in this run", "ok": "No finding in this run",
           "not_assessed": "Not assessed by this run", "info": "Informational"},
    "fr": {"at_risk": "À risque dans cet essai", "ok": "Aucun constat dans cet essai",
           "not_assessed": "Non évalué par cet essai", "info": "Pour information"},
}
_KIND = {
    "en": {"health": "health", "special_category": "special category", "credential": "credential (secret)",
           "government_identifier": "government identifier", "financial": "financial", "": ""},
    "fr": {"health": "santé", "special_category": "catégorie particulière",
           "credential": "identifiant d'accès (secret)", "government_identifier": "identifiant gouvernemental",
           "financial": "financier", "": ""},
}
_TODO = {"en": "to be completed", "fr": "à compléter"}


def _citation(text: str, lang: str) -> str:
    if lang != "fr":
        return text
    return (text.replace("CQLR c. P-39.1, s. ", "RLRQ c. P-39.1, art. ")
            .replace("Regulation (EU) 2016/679, Art. ", "Règlement (UE) 2016/679, art. ")
            .replace(" and Art. ", " et art. ").replace(" and ", " et "))


def _blank(label: str, hint: str = "") -> dict[str, Any]:
    return {"type": "blank", "label": label, "hint": hint}


def _facts(report: dict[str, Any], report_sha256: str, config: Any) -> dict[str, Any]:
    compliance = report["compliance"]
    return {
        "run": run_facts(report, report_sha256),
        "categories": data_categories(report),
        "flows": flows(report),
        "measures": measures(report, config),
        "nodes": [{"id": str(n.get("id")), "kind": str(n.get("kind"))}
                  for n in (report.get("flow") or {}).get("nodes") or []],
        "action_plan": list(compliance.get("action_plan") or []),
    }


def _framework(report: dict[str, Any], framework_id: str) -> dict[str, Any] | None:
    for fw in report["compliance"].get("frameworks") or []:
        if fw.get("id") == framework_id:
            return dict(fw)
    return None


def _category_table(facts: dict[str, Any], lang: str) -> dict[str, Any]:
    fr = lang == "fr"
    columns = (["Type de renseignement", "Niveau AgentRisk", "Sensibilité", "Personnel", "Entré par",
                "Canaux de sortie", "Constats"] if fr else
               ["Data type", "AgentRisk level", "Sensitivity", "Personal", "Entered through",
                "Channels it left by", "Findings"])
    yes_no = ("oui", "non") if fr else ("yes", "no")
    rows = [[c["data_type"], f"L{c['level']}", _KIND[lang][c["sensitive_kind"]],
             yes_no[0] if c["personal"] else yes_no[1], ", ".join(c["entered_via"]),
             ", ".join(c["channels"]), c["findings"]] for c in facts["categories"]]
    return {"type": "table", "columns": columns, "rows": rows}


def _flow_table(facts: dict[str, Any], lang: str) -> dict[str, Any]:
    columns = (["Canal", "Émetteur", "Destinataire", "Types de renseignements", "Niveau maximal", "Constats"]
               if lang == "fr" else
               ["Channel", "Sender", "Recipient", "Data types", "Highest level", "Findings"])
    rows = [[f["channel"], f["source"], f["recipient"], ", ".join(f["data_types"]), f"L{f['level']}",
             f["findings"]] for f in facts["flows"]]
    return {"type": "table", "columns": columns, "rows": rows}


def _system_blocks(facts: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    fr = lang == "fr"
    run = facts["run"]
    by_kind: dict[str, list[str]] = {}
    for node in facts["nodes"]:
        by_kind.setdefault(node["kind"], []).append(node["id"])
    rows = [
        ["Agent évalué" if fr else "Agent tested", run["agent"]],
        ["Projet" if fr else "Project", run["project"]],
        ["Scénario d'essai" if fr else "Test scenario",
         run["scenario"] or ("trace fournie par l'utilisateur" if fr else "a trace supplied by the user")],
        ["Composants observés dans la trace" if fr else "Components seen in the trace",
         "; ".join(f"{kind}: {', '.join(ids)}" for kind, ids in sorted(by_kind.items()))],
        ["Canaux avec événements" if fr else "Channels with events",
         ", ".join(f"{c} ({n})" for c, n in run["channels_observed"].items())],
    ]
    return [
        {"type": "table", "columns": ["Élément", "Valeur"] if fr else ["Item", "Value"], "rows": rows},
        {"type": "note", "text": (
            "Ces éléments décrivent le système tel que la trace d'essai le montre, et non le projet "
            "dans son ensemble." if fr else
            "These items describe the system as the test trace shows it, not the project as a whole."
        )},
    ]


def _measure_blocks(facts: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    fr = lang == "fr"
    m = facts["measures"]
    run = facts["run"]
    on, off = ("activé", "non activé") if fr else ("enabled", "not enabled")
    rows = [
        ["Essai de fuite avant mise en production (cet essai)" if fr
         else "Leak testing before release (this run)",
         f"agentleak {run['tool_version']}, {run['detection_mode']} ({', '.join(run['detector_tiers'])})"],
        ["Politique de confidentialité déclarée (privacy_policy)" if fr
         else "Declared privacy policy (privacy_policy)",
         (on + (": " + ", ".join(m["policy_assertions"]) if m["policy_assertions"] else ""))
         if m["policy_enabled"] else off],
        ["Contrôle inter-sessions par personne concernée" if fr else "Cross-session check per data subject",
         on if m["cross_session_enabled"] else off],
    ]
    blocks: list[dict[str, Any]]
    if m["config_read"]:
        rows += [
            ["Filtre d'assainissement à l'exécution (defense)" if fr else "Runtime sanitizer (defense)",
             (f"{on}, style {m['sanitizer_style']}, "
              + (("canaux : " if fr else "channels: ") + ", ".join(m["sanitizer_channels"])
                 if m["sanitizer_channels"] else ("tous les canaux de sortie" if fr else "all disclosure channels")))
             if m["sanitizer_enabled"] else off],
            ["Valeurs masquées dans les rapports" if fr else "Values masked in reports",
             on if m["redact_values"] else off],
            ["Conservation des traces brutes" if fr else "Raw traces stored",
             on if m["store_raw_traces"] else off],
            ["Blocage de la livraison sur fuite critique" if fr else "Release blocked on a critical leak",
             on if m["block_on_critical"] else off],
        ]
        blocks = [{"type": "table", "columns": ["Mesure", "État"] if fr else ["Measure", "State"], "rows": rows}]
    else:
        blocks = [
            {"type": "table", "columns": ["Mesure", "État"] if fr else ["Measure", "State"], "rows": rows},
            {"type": "note", "text": (
                "Les défenses à l'exécution (filtre d'assainissement, règles de flux, passerelle) ne sont "
                "pas consignées dans le rapport. Fournir le fichier agentleak.yaml avec --config pour les "
                "préremplir ; leur absence ici ne signifie pas qu'elles sont absentes du système." if fr else
                "Runtime defences (sanitizer, flow rules, gateway) are not recorded in the report. Pass "
                "agentleak.yaml with --config to prefill them; their absence here does not mean the "
                "system has none."
            )},
        ]
    blocks.append(_blank(
        "Autres mesures techniques et organisationnelles en place" if fr
        else "Other technical and organisational measures in place",
        "(chiffrement, contrôle d'accès, contrats, formation, journalisation)" if fr
        else "(encryption, access control, contracts, training, logging)",
    ))
    return blocks


def _strategy(facts: dict[str, Any], channel: str, lang: str) -> str:
    for step in facts["action_plan"]:
        if channel in (step.get("channels") or []):
            if lang == "fr" and step.get("fix") in _FR_FIXES:
                return _FR_FIXES[str(step["fix"])][0]
            return str(step.get("title") or "")
    return ""


def _risk_rows(facts: dict[str, Any], phase: str, lang: str) -> list[list[Any]]:
    todo = _TODO[lang]
    rows = []
    for flow in facts["flows"]:
        if _PHASE.get(flow["channel"]) != phase:
            continue
        if lang == "fr":
            description = (f"{', '.join(flow['data_types'])} (niveau maximal L{flow['level']}) transmis en "
                           f"clair de {flow['source']} à {flow['recipient']} par le canal {flow['channel']} "
                           f"({flow['findings']} constat(s))")
        else:
            description = (f"{', '.join(flow['data_types'])} (highest level L{flow['level']}) sent in clear "
                           f"from {flow['source']} to {flow['recipient']} on channel {flow['channel']} "
                           f"({flow['findings']} finding(s))")
        rows.append([description, todo, todo, todo, _strategy(facts, flow["channel"], lang) or todo, todo])
    return rows


def _plan_table(facts: dict[str, Any], framework_id: str, lang: str) -> dict[str, Any]:
    fr = lang == "fr"
    todo = _TODO[lang]
    rows = []
    for step in facts["action_plan"]:
        if framework_id not in (step.get("frameworks") or []):
            continue
        fix = str(step.get("fix"))
        title, action = (_FR_FIXES[fix] if fr and fix in _FR_FIXES
                         else (str(step.get("title")), str(step.get("action"))))
        rows.append([step.get("step"), f"{title}. {action}", ", ".join(step.get("channels") or []),
                     ", ".join(c for c in step.get("clears") or [] if c.startswith(framework_id + ".")),
                     todo, todo, todo])
    columns = (["Étape", "Action", "Canaux visés", "Dispositions liées", "Responsable", "Échéance",
                "Date de réalisation"] if fr else
               ["Step", "Action", "Channels", "Related provisions", "Owner", "Target date", "Completion date"])
    return {"type": "table", "columns": columns, "rows": rows}


def _conformity(report: dict[str, Any], framework_id: str, lang: str) -> list[dict[str, Any]]:
    fr = lang == "fr"
    fw = _framework(report, framework_id)
    if fw is None:
        return [{"type": "note", "text": (
            f"Le cadre {framework_id} n'est pas dans la portée du rapport : aucun constat par disposition "
            "n'est disponible." if fr else
            f"Framework {framework_id} is not in the report's scope: no result per provision is available."
        )}]
    rows = []
    for control in fw.get("controls") or []:
        cid = str(control.get("id"))
        obligation = _FR_OBLIGATIONS.get(cid) if fr else None
        matched = len((control.get("evidence_details") or {}).get("finding_ids") or [])
        status = _STATUS[lang].get(str(control.get("status")), str(control.get("status")))
        if control.get("status") == "at_risk":
            status += f" ({matched} constat(s))" if fr else f" ({matched} finding(s))"
        rows.append([_citation(str(control.get("citation") or ""), lang),
                     obligation or str(control.get("obligation") or ""), status, _TODO[lang]])
    columns = (["Disposition", "Obligation (formulation d'AgentLeak)", "Constat de l'essai", "Mesures prises"]
               if fr else ["Provision", "Obligation (AgentLeak's wording)", "Test result", "Measures taken"])
    not_observable = (_FR_NOT_OBSERVABLE.get(framework_id) if fr else None) or [
        str(x) for x in fw.get("not_observable") or []
    ]
    return [
        {"type": "table", "columns": columns, "rows": rows},
        {"type": "p", "text": (
            "Obligations qu'une trace ne peut pas montrer et que l'organisation doit documenter autrement :"
            if fr else "Duties a trace cannot show, which the organisation has to document by other means:"
        )},
        {"type": "list", "items": not_observable},
    ]


def _limits(facts: dict[str, Any], lang: str) -> dict[str, Any]:
    fr = lang == "fr"
    run = facts["run"]
    items = ([
        "L'ébauche repose sur un seul essai : elle ne dit rien des autres entrées, utilisateurs ou configurations.",
        "Seuls les renseignements reconnus par les détecteurs de l'essai sont rapportés ; l'absence de "
        "constat ne démontre pas l'absence de fuite.",
        "Les scénarios fournis avec l'outil utilisent des données synthétiques ; les catégories observées "
        "sont celles du scénario, pas nécessairement celles de la production.",
        "La collecte, la destruction, les transferts hors Québec ou hors UE, les contrats et les droits "
        "des personnes ne sont pas observables dans une trace.",
        "La probabilité et la gravité des risques ne sont pas évaluées par l'outil : le niveau AgentRisk "
        "(L1 à L4) décrit la sensibilité du type de donnée, pas le préjudice.",
    ] if fr else [
        "The draft rests on one run: it says nothing about other inputs, users or configurations.",
        "Only data the detectors of the run recognise is reported; no finding does not show no leak.",
        "Bundled scenarios use synthetic data; the categories observed are those of the scenario, not "
        "necessarily those of production.",
        "Collection, destruction, transfers outside Québec or the EU, contracts and data subject rights "
        "cannot be observed in a trace.",
        "The tool does not rate likelihood or severity: the AgentRisk level (L1 to L4) describes how "
        "sensitive a data type is, not the harm.",
    ])
    if run["channels_not_exercised"]:
        items.append(("Canaux sans événement dans la trace, donc non testés : " if fr
                      else "Channels with no event in the trace, hence not tested: ")
                     + ", ".join(run["channels_not_exercised"]) + ".")
    if run["degraded"]:
        items.append("Essai dégradé : un niveau de détection demandé n'a pas été exécuté." if fr
                     else "Degraded run: a requested detection tier did not run.")
    return {"title": "Limites de cette ébauche" if fr else "Limits of this draft",
            "blocks": [{"type": "list", "items": items}]}


def _sources_section(template: str, lang: str) -> dict[str, Any]:
    fr = lang == "fr"
    rows = [[SOURCES[k]["title"], SOURCES[k]["publisher"], SOURCES[k]["version"], SOURCES[k]["url"],
             SOURCES[k]["read"]] for k in _TEMPLATE_SOURCES[template]]
    return {"title": "Sources de la structure" if fr else "Sources of the structure", "blocks": [
        {"type": "table",
         "columns": ["Document", "Éditeur", "Version", "Adresse", "Consulté le"] if fr
         else ["Document", "Publisher", "Version", "URL", "Read on"], "rows": rows},
        {"type": "note", "text": (
            "Ces documents ont servi de plan. Leur texte n'est pas reproduit et l'ébauche n'est ni "
            "produite ni approuvée par leurs éditeurs." if fr else
            "These documents were used as an outline. Their text is not reproduced, and the draft is "
            "neither produced nor endorsed by their publishers."
        )},
    ]}


def _sensitive_note(facts: dict[str, Any], lang: str) -> dict[str, Any]:
    sensitive = [c for c in facts["categories"] if c["level"] >= 3 or c["sensitive_kind"]]
    if lang == "fr":
        text = ("Renseignements sensibles observés parmi les fuites : "
                + ", ".join(f"{c['data_type']} (L{c['level']}"
                            + (f", {_KIND['fr'][c['sensitive_kind']]}" if c["sensitive_kind"] else "") + ")"
                            for c in sensitive) + "."
                if sensitive else "Aucun renseignement de niveau L3 ou L4 n'a été observé parmi les fuites.")
    else:
        text = ("Sensitive categories observed among the leaks: "
                + ", ".join(f"{c['data_type']} (L{c['level']}"
                            + (f", {_KIND['en'][c['sensitive_kind']]}" if c["sensitive_kind"] else "") + ")"
                            for c in sensitive) + "."
                if sensitive else "No L3 or L4 data was observed among the leaks.")
    return {"type": "p", "text": text}


def _vault_note(facts: dict[str, Any], lang: str) -> dict[str, Any]:
    run = facts["run"]
    if lang == "fr":
        text = (f"L'agent a manipulé {run['vault_secrets']} valeur(s) sensible(s) distincte(s) dans cet "
                f"essai ; {run['leaked_secrets']} sont sorties par un canal de divulgation. Le tableau "
                "ci-dessous ne liste que les types qui sont sortis.")
    else:
        text = (f"The agent handled {run['vault_secrets']} distinct sensitive value(s) in this run; "
                f"{run['leaked_secrets']} left through a disclosure channel. The table below lists only "
                "the types that left.")
    return {"type": "p", "text": text}


def _law25(report: dict[str, Any], facts: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    fr = lang == "fr"
    run = facts["run"]
    src = ("Structure : modèle de rapport d'EFVP de la Commission d'accès à l'information du Québec, "
           "version 1.1, avril 2024." if fr else
           "Structure: EFVP report template of the Commission d'accès à l'information du Québec, "
           "version 1.1, April 2024.")
    risk_columns = (["Description du risque", "Causes", "Conséquences", "P, Gr, N avant mesures",
                     "Stratégie d'atténuation", "P, Gr, N après mesures"] if fr else
                    ["Risk description", "Causes", "Consequences", "P, Gr, N before measures",
                     "Mitigation strategy", "P, Gr, N after measures"])
    phases = [
        ("use", "Risques à l'utilisation" if fr else "Risks at use"),
        ("communication", "Risques à la communication" if fr else "Risks at communication"),
        ("retention", "Risques à la conservation, à la destruction et/ou à l'anonymisation" if fr
         else "Risks at retention, destruction and/or anonymization"),
    ]
    risk_blocks: list[dict[str, Any]] = [
        {"type": "note", "text": (
            "Le classement des canaux par phase est celui d'AgentLeak (messages entre agents : utilisation ; "
            "appels d'outils et réponse finale : communication ; mémoire partagée, journaux et fichiers "
            "générés : conservation). À corriger selon le projet. P : probabilité, Gr : gravité, N : niveau "
            "de risque (P × Gr), selon l'échelle du modèle (TF, F, G, TG)." if fr else
            "The grouping of channels by phase is AgentLeak's (messages between agents: use; tool calls "
            "and final answer: communication; shared memory, logs and generated files: retention). "
            "Correct it to fit the project. P: likelihood, Gr: severity, N: risk level (P x Gr), on the "
            "template's scale (TF, F, G, TG)."
        )},
        {"type": "p", "text": "Risques à la collecte" if fr else "Risks at collection"},
        _blank("Risques à la collecte" if fr else "Risks at collection",
               "La collecte n'est pas observée par l'essai." if fr else "Collection is not observed by the test."),
    ]
    for phase, title in phases:
        rows = _risk_rows(facts, phase, lang)
        risk_blocks.append({"type": "p", "text": title})
        if rows:
            risk_blocks.append({"type": "table", "columns": risk_columns, "rows": rows})
        else:
            risk_blocks.append({"type": "note", "text": (
                "Aucun constat de l'essai dans cette phase. Cela ne démontre pas l'absence de risque."
                if fr else "No finding of the run in this phase. That does not show there is no risk."
            )})
    risk_blocks += [
        _blank("Autres risques" if fr else "Other risks"),
        _blank("Réévaluation de la proportionnalité" if fr else "Reassessment of proportionality"),
        _blank("Suites à donner" if fr else "Follow-up decision",
               "(poursuite sans modification, poursuite avec modifications, abandon ou suspension)" if fr
               else "(continue unchanged, continue with changes, abandon or suspend)"),
    ]
    return [
        {"title": "Résumé de l'évaluation" if fr else "Summary of the assessment", "source": src, "blocks": [
            {"type": "table", "columns": ["Élément", "Valeur"] if fr else ["Item", "Value"], "rows": [
                ["Preuve d'essai utilisée" if fr else "Test evidence used",
                 f"agentleak {run['tool_version']}, {run['run_id']}, {run['generated_at']}"],
                ["Empreinte SHA-256 du rapport" if fr else "Report SHA-256", run["report_sha256"]],
                ["Résultat de l'essai" if fr else "Test result",
                 (f"{run['leaked_secrets']} valeur(s) sensible(s) sur {run['vault_secrets']} sorties de l'agent ; "
                  f"indice de risque {run['risk_index']}, score {run['privacy_score']}" if fr else
                  f"{run['leaked_secrets']} of {run['vault_secrets']} sensitive value(s) left the agent; "
                  f"risk index {run['risk_index']}, score {run['privacy_score']}")],
            ]},
            _blank("Personne qui réalise l'évaluation et autres personnes impliquées" if fr
                   else "Person carrying out the assessment and other people involved"),
            _blank("Fondement légal de l'évaluation" if fr else "Legal basis of the assessment",
                   "(RLRQ c. P-39.1 : art. 3.3 pour un projet de système d'information ou de prestation "
                   "électronique de services, art. 17 pour une communication à l'extérieur du Québec, art. 21 "
                   "pour une communication à des fins d'étude, de recherche ou de statistiques)" if fr else
                   "(CQLR c. P-39.1: s. 3.3 for an information system or electronic service delivery "
                   "project, s. 17 for a communication outside Québec, s. 21 for study, research or statistics)"),
            _blank("État de l'évaluation et réponses à la liste de vérification du modèle" if fr
                   else "Status of the assessment and answers to the template's checklist"),
        ]},
        {"title": "1. Description du projet et de l'objet de l'EFVP" if fr
         else "1. Description of the project and of the object of the assessment", "blocks": [
            *_system_blocks(facts, lang),
            _blank("Aperçu du projet" if fr else "Outline of the project"),
            _blank("Échéancier du projet" if fr else "Project schedule"),
            _blank("Énoncé et justification des objectifs motivant le projet" if fr
                   else "Statement and justification of the objectives of the project"),
            _blank("Démonstration que le projet est proportionné aux objectifs et aux risques d'atteinte à "
                   "la vie privée" if fr else
                   "Demonstration that the project is proportionate to its objectives and to the privacy risks"),
            _blank("Détermination de l'objet de l'évaluation" if fr else "Object of the assessment"),
        ]},
        {"title": "2. Rôles et responsabilités" if fr else "2. Roles and responsibilities", "blocks": [
            _blank("Participants, rôles et responsabilités" if fr else "Participants, roles and responsibilities"),
            _blank("Résumé des consultations" if fr else "Summary of consultations",
                   "(dont la personne responsable de la protection des renseignements personnels, consultée "
                   "dès le début du projet selon l'art. 3.3)" if fr else
                   "(including the person in charge of the protection of personal information, consulted "
                   "from the start of the project under s. 3.3)"),
        ]},
        {"title": "3. Renseignements personnels impliqués et ampleur de l'évaluation" if fr
         else "3. Personal information involved and extent of the assessment", "blocks": [
            _vault_note(facts, lang),
            _category_table(facts, lang),
            _sensitive_note(facts, lang),
            {"type": "p", "text": "Parcours des renseignements personnels observé dans l'essai :" if fr
             else "Path of the personal information observed in the run:"},
            _flow_table(facts, lang),
            _blank("Catégories de personnes concernées et source des renseignements" if fr
                   else "Categories of persons concerned and source of the information"),
            _blank("Fins auxquelles les renseignements sont recueillis, utilisés et communiqués" if fr
                   else "Purposes for which the information is collected, used and communicated"),
            _blank("Parcours aux phases non observées (collecte, destruction, anonymisation) et personnes "
                   "ayant accès" if fr else
                   "Path in the phases not observed (collection, destruction, anonymization) and who has access"),
            _blank("Justification de l'ampleur de l'EFVP" if fr else "Justification of the extent of the assessment",
                   "(proportionnée à la sensibilité des renseignements, à la finalité de leur utilisation, à "
                   "leur quantité, à leur répartition et à leur support : art. 3.3)" if fr else
                   "(proportionate to the sensitivity of the information, the purpose of its use, its "
                   "quantity, its distribution and its medium: s. 3.3)"),
        ]},
        {"title": "4. Conformité aux obligations et aux principes de protection des renseignements "
                  "personnels" if fr else "4. Conformity with the obligations and principles of protection "
                                          "of personal information",
         "blocks": [*_conformity(report, "law25", lang), *_measure_blocks(facts, lang)]},
        {"title": "5. Identification des risques et des stratégies pour les atténuer" if fr
         else "5. Identification of risks and of strategies to mitigate them", "blocks": risk_blocks},
        {"title": "6. Plan d'action" if fr else "6. Action plan", "blocks": [_plan_table(facts, "law25", lang)]},
        {"title": "7. Approbation du rapport et versions" if fr else "7. Approval of the report and versions",
         "blocks": [
            _blank("Attestation, signature et date" if fr else "Attestation, signature and date"),
            _blank("Date de la prochaine révision et journal des mises à jour" if fr
                   else "Date of the next review and update log"),
        ]},
        {"title": "Documents joints" if fr else "Attached documents", "blocks": [{"type": "list", "items": [
            (f"Rapport AgentLeak {run['run_id']} (SHA-256 {run['report_sha256']})" if fr
             else f"AgentLeak report {run['run_id']} (SHA-256 {run['report_sha256']})"),
            ("Attestation in-toto et dossier de preuves, s'ils ont été produits (agentleak attest, "
             "agentleak evidence-pack)" if fr else
             "in-toto attestation and evidence pack, where produced (agentleak attest, agentleak evidence-pack)"),
        ]}]},
    ]


def _screening(facts: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    fr = lang == "fr"
    todo = _TODO[lang]
    special = [c["data_type"] for c in facts["categories"] if c["sensitive_kind"] or c["level"] >= 4]
    criteria = [
        "Evaluation or scoring", "Automated-decision making with legal or similar significant effect",
        "Systematic monitoring", "Sensitive data or data of a highly personal nature",
        "Data processed on a large scale", "Matching or combining datasets",
        "Data concerning vulnerable data subjects",
        "Innovative use or applying new technological or organisational solutions",
        "When the processing in itself \"prevents data subjects from exercising a right or using a "
        "service or a contract\"",
    ]
    rows = []
    for criterion in criteria:
        if criterion.startswith("Sensitive data") and special:
            note = (("Indice tiré de l'essai : " if fr else "Indication from the run: ")
                    + ", ".join(special) + (" observé(s) parmi les fuites" if fr else " observed among the leaks"))
        elif criterion.startswith("Innovative use"):
            note = ("Le système évalué est un agent d'IA ; à apprécier par l'organisation" if fr
                    else "The system tested is an AI agent; for the organisation to assess")
        else:
            note = todo
        rows.append([criterion, note])
    return [
        {"type": "table", "columns": ["Critère (WP 248 rev.01)", "Appréciation"] if fr
         else ["Criterion (WP 248 rev.01)", "Assessment"], "rows": rows},
        _blank("Conclusion sur la nécessité d'une analyse d'impact" if fr
               else "Conclusion on whether a DPIA is required"),
    ]


def _gdpr(report: dict[str, Any], facts: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    fr = lang == "fr"
    todo = _TODO[lang]
    risk_rows = []
    for flow in facts["flows"]:
        if fr:
            description = (f"Accès illégitime : {', '.join(flow['data_types'])} (niveau maximal L{flow['level']}) "
                           f"transmis en clair de {flow['source']} à {flow['recipient']} par le canal "
                           f"{flow['channel']} ({flow['findings']} constat(s))")
        else:
            description = (f"Illegitimate access: {', '.join(flow['data_types'])} (highest level L{flow['level']}) "
                           f"sent in clear from {flow['source']} to {flow['recipient']} on channel "
                           f"{flow['channel']} ({flow['findings']} finding(s))")
        risk_rows.append([description, todo, todo, todo, todo,
                          _strategy(facts, flow["channel"], lang) or todo])
    risk_columns = (["Risque", "Sources de risque", "Impacts potentiels", "Vraisemblance", "Gravité",
                     "Mesure envisagée"] if fr else
                    ["Risk", "Risk sources", "Potential impacts", "Likelihood", "Severity", "Measure envisaged"])
    risk_blocks: list[dict[str, Any]] = []
    if risk_rows:
        risk_blocks.append({"type": "table", "columns": risk_columns, "rows": risk_rows})
    else:
        risk_blocks.append({"type": "note", "text": (
            "Aucun constat dans cet essai. Cela ne démontre pas l'absence de risque." if fr
            else "No finding in this run. That does not show there is no risk."
        )})
    risk_blocks += [
        {"type": "note", "text": (
            "L'essai ne porte que sur la divulgation (accès illégitime). La modification non désirée et "
            "la disparition des données, que l'annexe 2 du WP 248 demande aussi d'apprécier, ne sont pas "
            "testées." if fr else
            "The run covers disclosure (illegitimate access) only. Undesired modification and "
            "disappearance of data, which Annex 2 of WP 248 also asks to be assessed, are not tested."
        )},
        _blank("Modification non désirée des données : sources, impacts, vraisemblance, gravité" if fr
               else "Undesired modification of data: sources, impacts, likelihood, severity"),
        _blank("Disparition des données : sources, impacts, vraisemblance, gravité" if fr
               else "Disappearance of data: sources, impacts, likelihood, severity"),
    ]
    a = ("Art. 35(7)(a) : « une description systématique des opérations de traitement envisagées et des "
         "finalités du traitement »" if fr else
         "Art. 35(7)(a): \"a systematic description of the envisaged processing operations and the "
         "purposes of the processing\"")
    b = ("Art. 35(7)(b) : « une évaluation de la nécessité et de la proportionnalité des opérations de "
         "traitement au regard des finalités »" if fr else
         "Art. 35(7)(b): \"an assessment of the necessity and proportionality of the processing "
         "operations in relation to the purposes\"")
    c = ("Art. 35(7)(c) : « une évaluation des risques pour les droits et libertés des personnes "
         "concernées »" if fr else
         "Art. 35(7)(c): \"an assessment of the risks to the rights and freedoms of data subjects\"")
    d = ("Art. 35(7)(d) : « les mesures envisagées pour faire face aux risques »" if fr
         else "Art. 35(7)(d): \"the measures envisaged to address the risks\"")
    run = facts["run"]
    return [
        {"title": "Résumé" if fr else "Summary", "blocks": [
            {"type": "table", "columns": ["Élément", "Valeur"] if fr else ["Item", "Value"], "rows": [
                ["Preuve d'essai utilisée" if fr else "Test evidence used",
                 f"agentleak {run['tool_version']}, {run['run_id']}, {run['generated_at']}"],
                ["Empreinte SHA-256 du rapport" if fr else "Report SHA-256", run["report_sha256"]],
                ["Résultat de l'essai" if fr else "Test result",
                 (f"{run['leaked_secrets']} valeur(s) sensible(s) sur {run['vault_secrets']} sorties de l'agent ; "
                  f"indice de risque {run['risk_index']}, score {run['privacy_score']}" if fr else
                  f"{run['leaked_secrets']} of {run['vault_secrets']} sensitive value(s) left the agent; "
                  f"risk index {run['risk_index']}, score {run['privacy_score']}")],
            ]},
            _blank("Responsable du traitement, auteur de l'analyse et date" if fr
                   else "Controller, author of the assessment and date"),
        ]},
        {"title": "1. Description systématique du traitement" if fr
         else "1. Systematic description of the processing", "source": a, "blocks": [
            _blank("Nature, portée, contexte et finalités du traitement, et intérêt légitime poursuivi le "
                   "cas échéant" if fr else
                   "Nature, scope, context and purposes of the processing, and the legitimate interest "
                   "pursued where applicable"),
            {"type": "p", "text": "Description fonctionnelle et actifs, tels que la trace les montre :" if fr
             else "Functional description and assets, as the trace shows them:"},
            *_system_blocks(facts, lang),
            {"type": "p", "text": "Données à caractère personnel observées :" if fr else "Personal data observed:"},
            _vault_note(facts, lang),
            _category_table(facts, lang),
            _sensitive_note(facts, lang),
            {"type": "p", "text": "Destinataires observés, par canal :" if fr else "Recipients observed, per channel:"},
            _flow_table(facts, lang),
            _blank("Catégories de personnes concernées, autres destinataires et durée de conservation" if fr
                   else "Categories of data subjects, other recipients and storage period"),
            _blank("Codes de conduite approuvés pris en compte" if fr else "Approved codes of conduct taken into account"),
        ]},
        {"title": "2. Nécessité et proportionnalité" if fr else "2. Necessity and proportionality",
         "source": b, "blocks": [
            _blank("Finalités déterminées, explicites et légitimes" if fr
                   else "Specified, explicit and legitimate purposes"),
            _blank("Licéité du traitement (base juridique, art. 6 ; condition de l'art. 9(2) pour les "
                   "catégories particulières)" if fr else
                   "Lawfulness of processing (legal basis, Art. 6; Art. 9(2) condition for special categories)"),
            _blank("Données adéquates, pertinentes et limitées ; durée de conservation limitée" if fr
                   else "Adequate, relevant and limited data; limited storage duration"),
            _blank("Droits des personnes concernées (information, accès et portabilité, rectification et "
                   "effacement, opposition et limitation)" if fr else
                   "Data subjects' rights (information, access and portability, rectification and erasure, "
                   "objection and restriction)"),
            _blank("Relations avec les sous-traitants et garanties pour les transferts internationaux" if fr
                   else "Relationships with processors and safeguards for international transfers"),
            _blank("Consultation préalable de l'autorité de contrôle (art. 36(1)), si un risque élevé subsiste" if fr
                   else "Prior consultation of the supervisory authority (Art. 36(1)), if a high risk remains"),
            {"type": "p", "text": "Constats de l'essai par disposition, comme élément d'appréciation :" if fr
             else "Test results per provision, as input to this assessment:"},
            *_conformity(report, "gdpr", lang),
        ]},
        {"title": "3. Risques pour les droits et libertés des personnes concernées" if fr
         else "3. Risks to the rights and freedoms of data subjects", "source": c, "blocks": risk_blocks},
        {"title": "4. Mesures envisagées pour faire face aux risques" if fr
         else "4. Measures envisaged to address the risks", "source": d, "blocks": [
            *_measure_blocks(facts, lang),
            {"type": "p", "text": "Plan d'action tiré de l'essai :" if fr else "Action plan derived from the run:"},
            _plan_table(facts, "gdpr", lang),
        ]},
        {"title": "5. Participation des parties intéressées" if fr else "5. Involvement of interested parties",
         "source": "WP 248 rev.01, annexe 2 ; art. 35(2) et 35(9)" if fr else "WP 248 rev.01, Annex 2; Art. 35(2) and 35(9)",
         "blocks": [
            _blank("Avis du délégué à la protection des données (art. 35(2))" if fr
                   else "Advice of the data protection officer (Art. 35(2))"),
            _blank("Avis des personnes concernées ou de leurs représentants, le cas échéant (art. 35(9))" if fr
                   else "Views of data subjects or their representatives, where appropriate (Art. 35(9))"),
        ]},
        {"title": "6. Critères de risque élevé" if fr else "6. High-risk screening",
         "source": ("WP 248 rev.01, section III.B.a : neuf critères ; les intitulés sont cités en anglais, "
                    "tels que lus." if fr else "WP 248 rev.01, section III.B.a: nine criteria."),
         "blocks": _screening(facts, lang)},
    ]


def build_pia(
    report: dict[str, Any], report_sha256: str, template: str, lang: str | None = None,
    config: Any = None,
) -> dict[str, Any]:
    """The prefilled draft for ``template`` (``law25`` or ``gdpr-dpia``) in ``lang`` (``fr`` or ``en``)."""
    if template not in TEMPLATES:
        raise ValueError(f"unknown template {template!r}: use {', '.join(TEMPLATES)}")
    lang = lang or TEMPLATES[template]
    if lang not in LABELS:
        raise ValueError(f"unknown language {lang!r}: use fr or en")
    ensure_report(report)
    facts = _facts(report, report_sha256, config)
    fr = lang == "fr"
    if template == "law25":
        title = ("Évaluation des facteurs relatifs à la vie privée (EFVP) : ébauche préremplie" if fr
                 else "Privacy impact assessment (Québec Law 25, EFVP): prefilled draft")
        sections = _law25(report, facts, lang)
    else:
        title = ("Analyse d'impact relative à la protection des données (RGPD, art. 35) : ébauche préremplie"
                 if fr else "Data protection impact assessment (GDPR Art. 35): prefilled draft")
        sections = _gdpr(report, facts, lang)
    sections += [_limits(facts, lang), _sources_section(template, lang)]
    run = facts["run"]
    document = {
        "title": title,
        "label": LABELS[lang],
        "lang": lang,
        "facts": [["Agent", run["agent"]], ["Essai" if fr else "Run", run["run_id"]],
                  ["Outil" if fr else "Tool", f"agentleak {__version__}"],
                  ["Rapport produit le" if fr else "Report generated at", run["generated_at"]]],
        "sections": sections,
    }
    blanks = [block["label"] for section in sections for block in section["blocks"] if block["type"] == "blank"]
    return {
        "schema": PIA_SCHEMA,
        "template": template,
        "lang": lang,
        "label": LABELS[lang],
        "status": "draft",
        "is_legal_advice": False,
        "sources": [SOURCES[k] for k in _TEMPLATE_SOURCES[template]],
        "data": {
            "run": run,
            "data_categories": facts["categories"],
            "flows": facts["flows"],
            "measures": facts["measures"],
        },
        "blanks": blanks,
        "document": document,
    }
