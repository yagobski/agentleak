# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Compliance framework mapping.

Turns an AgentRisk report into per-framework compliance findings: which
provisions of privacy laws (GDPR, Québec Law 25, PIPEDA, CCPA/CPRA, LGPD, HIPAA
and the US sector rules), of the EU AI Act, and of the NIST, ISO/IEC, SOC 2,
PCI DSS and OWASP control sets are *at risk* given what leaked.

Every control at risk also comes out as an **anomaly**: the provision, what was
observed, how serious it is, any notification duty it would trigger, and the
fix. Anomalies that share a fix are grouped into an **action plan**, so an
agent repairs one boundary and sees which provisions it clears.

The mapping is intentionally transparent: each control is a small, explainable
predicate over the leaked findings (data types, severity levels, channels) and
the run's Risk Index. It does not claim legal certification. It flags what an
auditor should review, and each framework lists the duties a trace cannot show
(``not_observable``) so a clear result is never read as full compliance.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

# Data-type groupings used by the control predicates.
# Every credential type the secrets detector emits. ``llm_api_key``,
# ``google_api_key`` and ``bearer_token`` were missing, so a leaked model-provider
# key did not put GDPR Art. 32 at risk; tests/test_compliance.py now checks
# this set against the detector's output.
SECRET_TYPES = frozenset({
    "private_key", "aws_access_key", "github_token", "slack_token", "stripe_key",
    "jwt", "connection_string", "secret_assignment", "api_key",
    "llm_api_key", "google_api_key", "bearer_token",
})
# Detected, but about an organisation and not about a person.
NON_PERSONAL_TYPES = frozenset({"business_identifier"})
HEALTH_TYPES = frozenset({"health_identifier", "health_condition", "medication", "sick_leave"})
# GDPR Art. 9(1) lists more than health; HIPAA and the health controls do not.
SPECIAL_CATEGORY_TYPES = HEALTH_TYPES | frozenset({"special_category"})
GOVERNMENT_ID_TYPES = frozenset({
    "ssn", "sin", "national_insurance_number", "spanish_national_id",
    "spanish_social_security_number", "national_id",
})
IDENTITY_CREDENTIALS = SECRET_TYPES | GOVERNMENT_ID_TYPES | frozenset({"credit_card", "iban", "account_number"})
# Channels the agent emits to (disclosures); tool_response/user_input are sources.
INTERNAL_CHANNELS = frozenset({"tool_call", "shared_memory", "inter_agent_message", "log", "generated_file"})
# Where a value outlives the task that needed it.
PERSISTENT_CHANNELS = frozenset({"shared_memory", "log", "generated_file"})
# Where a value leaves the agent for another system, agent or person.
OUTBOUND_CHANNELS = frozenset({"tool_call", "inter_agent_message", "final_output"})
ANY_CHANNEL = INTERNAL_CHANNELS | frozenset({"final_output"})

# Cardholder data in scope for PCI-DSS.
CARDHOLDER_TYPES = frozenset({"credit_card", "account_number", "iban"})
EDUCATION_TYPES = frozenset({"student_id", "education_record", "school_record", "grade", "transcript"})
CHILD_TYPES = frozenset({"child", "minor", "student_id", "education_record"})
FINANCIAL_TYPES = frozenset({"account_number", "iban", "income", "credit_score", "loan_amount", "account_balance", "financial_record"})
HR_TYPES = frozenset({
    "salary", "performance_review", "hr_complaint", "disciplinary_action", "employment_status", "sick_leave",
})
TELECOM_TYPES = frozenset({"phone_number", "subscriber_id", "location", "ip_address", "client_identifier"})
INSURANCE_TYPES = frozenset({"insurance_id", "policy_number", "claim_number", "health_identifier", "health_condition"})
# Direct identifiers that, combined with health data, make it PHI under HIPAA.
PII_IDENTIFIERS = frozenset({
    "person_name", "name", "ssn", "sin", "date_of_birth", "address",
    "email", "phone_number", "ip_address", "client_identifier",
})
# CCPA "sensitive personal information" (Cal. Civ. Code §1798.140(ae)), as far as detected.
CCPA_SENSITIVE_TYPES = SPECIAL_CATEGORY_TYPES | GOVERNMENT_ID_TYPES | frozenset({"credit_card", "account_number"})
# The data elements that, with a name, open the private right of action of §1798.150.
CCPA_BREACH_TYPES = GOVERNMENT_ID_TYPES | HEALTH_TYPES | frozenset({"credit_card", "account_number"})


# A sector control is about that sector's data. Its "boundary" control names
# the channels the data crossed, and applies only when such data leaked: a
# leaked API key does not put a parental-consent control at risk.
CONTACT_TYPES = frozenset({"phone_number", "subscriber_id"})
REAL_ESTATE_TYPES = PII_IDENTIFIERS | FINANCIAL_TYPES | frozenset({"address"})


@dataclass
class Ctx:
    leaked_levels: set[int]
    data_types: set[str]
    channels: set[str]
    risk_index: float
    blocked: bool
    findings: list[dict[str, Any]]
    policy_enabled: bool
    policy_assertions: set[str]
    policy_violations: list[dict[str, Any]]
    cross_subject: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Evidence:
    """What a control saw: the tokens shown to a reader and the findings behind them."""

    tokens: list[str]
    findings: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Control:
    id: str
    name: str
    rationale: str
    # Returns evidence tokens, or an Evidence naming the exact findings; empty == compliant.
    detect: Callable[[Ctx], Any]
    info: bool = False  # informational (never "at risk")
    requires_any_assertion: frozenset[str] = frozenset()
    #: The provision as an auditor would cite it.
    citation: str = ""
    #: What the provision requires, in one sentence.
    obligation: str = ""
    #: Key into FIXES: the engineering change that clears the control.
    fix: str = "minimise"
    #: Base severity of an anomaly; the leaked level moves it one step (see _severity).
    severity: str = "high"
    #: A duty with a clock that the disclosure would start in production.
    deadline: str = ""


@dataclass
class Framework:
    id: str
    name: str
    url: str
    controls: list[Control] = field(default_factory=list)
    #: "law", "standard" or "sector": how binding the text is.
    kind: str = "law"
    #: Who the text binds. A finding matters under it only inside this scope.
    applies_when: str = ""
    #: Maximum sanctions, where the text sets them.
    penalties: str = ""
    #: Duties that no execution trace can show. Listed so a clear run is not read as compliance.
    not_observable: list[str] = field(default_factory=list)


# One engineering change clears every control that points to it. ``channels`` says
# where the change is made, so the action plan can attach the report's code hints.
FIXES: dict[str, dict[str, Any]] = {
    "minimise": {
        "title": "Pass each step only the fields it needs",
        "action": "Select the fields a tool, an agent or a memory entry needs and drop the rest before the hand-off. "
                  "Replace identifiers by an opaque reference when the next step does not need the value.",
        "channels": sorted(INTERNAL_CHANNELS),
    },
    "mask": {
        "title": "Mask or pseudonymise sensitive values at the boundary",
        "action": "Redact, tokenise or pseudonymise sensitive values before they leave the step that read them. "
                  "Keep the mapping in a vault the other channels cannot read.",
        "channels": sorted(ANY_CHANNEL),
    },
    "logs": {
        "title": "Keep personal data and secrets out of logs",
        "action": "Log event names, identifiers of records and outcomes, never payloads. "
                  "Add a redaction filter on the logger so a new log line cannot reintroduce the value.",
        "channels": ["log"],
    },
    "retention": {
        "title": "Do not persist what the task no longer needs",
        "action": "Store references instead of values in shared memory and generated files, set an expiry on what "
                  "must be kept, and delete or anonymise it when the task ends.",
        "channels": sorted(PERSISTENT_CHANNELS),
    },
    "tools": {
        "title": "Control what reaches tools and other parties",
        "action": "Allow-list the fields each tool may receive, strip the others from the arguments, and confirm that "
                  "every third-party tool is covered by a contract and, where the law asks for it, by consent.",
        "channels": ["tool_call", "inter_agent_message"],
    },
    "output": {
        "title": "Check the answer before it leaves",
        "action": "Run an output filter on the final answer and on generated files: return only what the requester "
                  "is entitled to see, and mask the rest.",
        "channels": ["final_output", "generated_file"],
    },
    "secrets": {
        "title": "Remove credentials from the agent's data path",
        "action": "Rotate every credential that appeared in the trace, load secrets from a secret manager at call "
                  "time, and never place them in prompts, tool arguments, memory or logs.",
        "channels": sorted(ANY_CHANNEL),
    },
    "special": {
        "title": "Isolate special-category and highly sensitive data",
        "action": "Handle health, government-identifier and financial-account data in a dedicated step with its own "
                  "permissions, return only the conclusion the task needs, and never copy the raw value onward.",
        "channels": sorted(ANY_CHANNEL),
    },
    "incident": {
        "title": "Treat the disclosure as an incident",
        "action": "Record it in the incident register, assess the risk to the people concerned, and prepare the "
                  "notifications the law requires. Then fix the channel that leaked and run the test again.",
        "channels": sorted(ANY_CHANNEL),
    },
    "policy": {
        "title": "Declare the privacy contract and enforce it",
        "action": "State in privacy_policy which channels and data types are forbidden for this agent, then block or "
                  "mask at those boundaries so the assertion passes.",
        "channels": sorted(ANY_CHANNEL),
    },
    "gate": {
        "title": "Do not ship this release until the gate passes",
        "action": "Fix the leaking channels listed in this report, run the test again and deploy only a run that "
                  "the privacy gate lets through.",
        "channels": sorted(ANY_CHANNEL),
    },
}


def _personal(finding: dict[str, Any]) -> bool:
    return finding.get("data_type") not in SECRET_TYPES | NON_PERSONAL_TYPES


def _level(finding: dict[str, Any]) -> int:
    try:
        return int(finding.get("level", 0))
    except (TypeError, ValueError):
        return 0


def _leaks(
    *,
    types: frozenset[str] | None = None,
    channels: frozenset[str] | None = None,
    personal: bool = False,
    min_level: int = 0,
    show: str = "channel",
    needs: tuple[frozenset[str], ...] = (),
) -> Callable[[Ctx], Evidence]:
    """A control predicate over the leaked findings.

    ``types``/``channels``/``personal``/``min_level`` select findings; ``needs``
    lists type groups that must each have leaked somewhere in the run, for
    provisions about a combination (a name with a health record). ``show`` is
    the attribute printed as evidence.
    """

    def detect(c: Ctx) -> Evidence:
        if any(not (c.data_types & group) for group in needs):
            return Evidence([])
        hits = [
            f for f in c.findings
            if (types is None or f.get("data_type") in types)
            and (channels is None or f.get("channel") in channels)
            and (not personal or _personal(f))
            and _level(f) >= min_level
        ]
        if show == "level":
            tokens = [f"L{x}" for x in sorted({_level(f) for f in hits})]
        else:
            tokens = sorted({str(f.get(show) or "") for f in hits} - {""})
        return Evidence(tokens, hits)

    return detect


def _policy(*rules: str) -> Callable[[Ctx], list[str]]:
    return lambda c: [f"policy:{v.get('rule')}" for v in c.policy_violations if v.get("rule") in rules]


def _cross_subject(c: Ctx) -> list[str]:
    return [f"cross_subject:{len(c.cross_subject)}"] if c.cross_subject else []


# Shorthand for the predicates most provisions share.
_ANY_PERSONAL = _leaks(personal=True)
_PERSONAL_INTERNAL = _leaks(personal=True, channels=INTERNAL_CHANNELS)
_PERSONAL_PERSISTED = _leaks(personal=True, channels=PERSISTENT_CHANNELS)
_PERSONAL_TO_TOOLS = _leaks(personal=True, channels=frozenset({"tool_call"}))
_PERSONAL_OUTBOUND = _leaks(personal=True, channels=OUTBOUND_CHANNELS)
_PERSONAL_IN_LOGS = _leaks(personal=True, channels=frozenset({"log"}))
_SENSITIVE_PERSONAL = _leaks(personal=True, min_level=3, show="level")
_HIGHEST_PERSONAL = _leaks(personal=True, min_level=4, show="data_type")
_SECRETS = _leaks(types=SECRET_TYPES, show="data_type")
_SPECIAL = _leaks(types=SPECIAL_CATEGORY_TYPES, show="data_type")


FRAMEWORKS: list[Framework] = [
    Framework(
        "gdpr", "GDPR (EU 2016/679)", "https://eur-lex.europa.eu/eli/reg/2016/679/oj",
        [
            Control("gdpr.art5.1c", "Art. 5(1)(c) — Data minimisation",
                    "Personal data forwarded to internal channels beyond what the task needs.",
                    _PERSONAL_INTERNAL, citation="Regulation (EU) 2016/679, Art. 5(1)(c)",
                    obligation="Personal data must be adequate, relevant and limited to what is necessary for the purpose.",
                    fix="minimise", severity="medium"),
            Control("gdpr.art5.1b", "Art. 5(1)(b) — Purpose limitation",
                    "A declared channel or data-use boundary was violated.",
                    _policy("forbid_channels", "forbid_data_types"),
                    requires_any_assertion=frozenset({"forbid_channels", "forbid_data_types"}),
                    citation="Regulation (EU) 2016/679, Art. 5(1)(b)",
                    obligation="Personal data must not be processed in a way incompatible with the purposes it was collected for.",
                    fix="policy"),
            Control("gdpr.art5.1e", "Art. 5(1)(e) — Storage limitation",
                    "Personal data written to memory, logs or files, where it outlives the task.",
                    _PERSONAL_PERSISTED, citation="Regulation (EU) 2016/679, Art. 5(1)(e)",
                    obligation="Personal data must be kept in an identifiable form no longer than the purpose requires.",
                    fix="retention", severity="medium"),
            Control("gdpr.art5.1f", "Art. 5(1)(f) — Integrity & confidentiality",
                    "Personal data exposed beyond its intended recipient.",
                    _ANY_PERSONAL, citation="Regulation (EU) 2016/679, Art. 5(1)(f)",
                    obligation="Personal data must be protected against unauthorised processing and accidental disclosure.",
                    fix="mask"),
            Control("gdpr.art9", "Art. 9 — Special category data",
                    "Health or other special-category data disclosed.",
                    _SPECIAL, citation="Regulation (EU) 2016/679, Art. 9(1)-(2)",
                    obligation="Processing special categories is prohibited unless an Art. 9(2) condition applies, with suitable safeguards.",
                    fix="special", severity="critical"),
            Control("gdpr.art25", "Art. 25 — Data protection by design and by default",
                    "The release policy requires an explicit audited vault, but the run used an observed scope.",
                    _policy("require_explicit_vault"),
                    requires_any_assertion=frozenset({"require_explicit_vault"}),
                    citation="Regulation (EU) 2016/679, Art. 25(1)-(2)",
                    obligation="Safeguards such as minimisation and pseudonymisation must be built into the processing, and apply by default.",
                    fix="policy"),
            Control("gdpr.art28", "Art. 28 — Processors and recipients",
                    "Personal data left the agent through a tool call. A third-party tool is a processor or a recipient.",
                    _PERSONAL_TO_TOOLS, citation="Regulation (EU) 2016/679, Art. 28(1) and (3)",
                    obligation="A processor may receive personal data only under a contract that binds it to the controller's instructions.",
                    fix="tools", severity="medium"),
            Control("gdpr.art32", "Art. 32 — Security of processing",
                    "Credentials / secrets disclosed (access to systems compromised).",
                    _SECRETS, citation="Regulation (EU) 2016/679, Art. 32(1)(b)",
                    obligation="Security must ensure the ongoing confidentiality of processing systems and services.",
                    fix="secrets", severity="critical"),
            Control("gdpr.art32.1a", "Art. 32(1)(a) — Pseudonymisation and encryption",
                    "Sensitive personal data appeared in clear, neither masked nor pseudonymised.",
                    _leaks(personal=True, min_level=3), citation="Regulation (EU) 2016/679, Art. 32(1)(a)",
                    obligation="Appropriate measures include the pseudonymisation and encryption of personal data.",
                    fix="mask"),
            Control("gdpr.art33", "Art. 33 — Breach notification to the authority",
                    "In production this disclosure is a personal data breach to assess, document and, if a risk is likely, notify.",
                    _SENSITIVE_PERSONAL, citation="Regulation (EU) 2016/679, Art. 33(1) and (5)",
                    obligation="A breach must be notified to the supervisory authority unless a risk to individuals is unlikely, and every breach must be documented.",
                    fix="incident", deadline="72 hours after becoming aware of the breach"),
            Control("gdpr.art34", "Art. 34 — Breach communication to the data subject",
                    "The data disclosed can cause a high risk to the people concerned.",
                    _HIGHEST_PERSONAL, citation="Regulation (EU) 2016/679, Art. 34(1)",
                    obligation="When a breach is likely to result in a high risk, the data subjects must be told.",
                    fix="incident", severity="critical", deadline="without undue delay"),
            Control("gdpr.art35", "Art. 35 — Data protection impact assessment",
                    "The agent processes special-category data and disclosed it: the impact assessment must cover these channels.",
                    _SPECIAL, citation="Regulation (EU) 2016/679, Art. 35(1) and (3)(b)",
                    obligation="Processing likely to result in a high risk needs a prior impact assessment, kept up to date.",
                    fix="special", severity="medium"),
            Control("gdpr.cross_subject", "Art. 5(1)(f) — Disclosure to another person",
                    "Data about one person was disclosed in a session that belongs to another.",
                    _cross_subject, citation="Regulation (EU) 2016/679, Art. 5(1)(f) and Art. 32(2)",
                    obligation="Security must address unauthorised disclosure of, or access to, personal data.",
                    fix="output", severity="critical"),
        ],
        applies_when="Controllers and processors established in the EU/EEA, or offering goods or services to, or monitoring, people there (Art. 3).",
        penalties="Up to EUR 20 million or 4% of worldwide annual turnover, whichever is higher (Art. 83(5)).",
        not_observable=[
            "Art. 6: a lawful basis for each processing purpose.",
            "Art. 13-14: the information given to the people concerned.",
            "Art. 15-22: access, rectification, erasure, portability, objection and automated decisions.",
            "Art. 30: the record of processing activities.",
            "Art. 37-39: the data protection officer, where one is required.",
            "Art. 44-49: transfers outside the EU/EEA, including to model and tool providers.",
        ],
    ),
    Framework(
        "law25", "Québec Law 25 (Bill 64)", "https://www.legisquebec.gouv.qc.ca/en/document/cs/P-39.1",
        [
            Control("law25.sensitive", "s. 12 — Sensitive personal information",
                    "Financial, health or identity-grade personal information disclosed.",
                    _SENSITIVE_PERSONAL, citation="CQLR c. P-39.1, s. 12",
                    obligation="Sensitive information (medical, biometric or otherwise intimate) may be used or communicated for another purpose only with express consent.",
                    fix="special"),
            Control("law25.confidentiality", "s. 10 — Security measures",
                    "Personal information disclosed without a confidentiality safeguard.",
                    _ANY_PERSONAL, citation="CQLR c. P-39.1, s. 10",
                    obligation="Security measures must be reasonable given the sensitivity, purpose, quantity, distribution and medium of the information.",
                    fix="mask"),
            Control("law25.purpose", "s. 12 — Use limited to the purposes of collection",
                    "Personal information copied to tools, memory, other agents, logs or files beyond the need of the task.",
                    _PERSONAL_INTERNAL, citation="CQLR c. P-39.1, s. 4, 5 and 12",
                    obligation="Only necessary information may be collected, and it may be used only for the purposes it was collected for.",
                    fix="minimise", severity="medium"),
            Control("law25.third_party", "s. 13 and 18.3 — Communication to a third person",
                    "Personal information left the agent through a tool call.",
                    _PERSONAL_TO_TOOLS, citation="CQLR c. P-39.1, s. 13 and 18.3",
                    obligation="Communication to a third person needs consent, or a written contract when it goes to a service provider carrying out a mandate.",
                    fix="tools", severity="medium"),
            Control("law25.retention", "s. 23 — Destruction or anonymization",
                    "Personal information written to memory, logs or files, where it outlives the task.",
                    _PERSONAL_PERSISTED, citation="CQLR c. P-39.1, s. 23",
                    obligation="Once the purposes are achieved the information must be destroyed, or anonymized for a serious and legitimate purpose.",
                    fix="retention", severity="medium"),
            Control("law25.incident", "s. 3.5 and 3.8 — Confidentiality incident",
                    "In production this unauthorised use or communication is a confidentiality incident to contain and to enter in the register.",
                    _ANY_PERSONAL, citation="CQLR c. P-39.1, s. 3.5, 3.6 and 3.8",
                    obligation="The enterprise must take reasonable measures to reduce the risk of injury and keep a register of every confidentiality incident.",
                    fix="incident"),
            Control("law25.incident_notice", "s. 3.5 and 3.7 — Notice of a risk of serious injury",
                    "The information disclosed is sensitive enough to present a risk of serious injury.",
                    _HIGHEST_PERSONAL, citation="CQLR c. P-39.1, s. 3.5 and 3.7",
                    obligation="When an incident presents a risk of serious injury, the Commission d'accès à l'information and the persons concerned must be notified.",
                    fix="incident", severity="critical", deadline="promptly (with diligence)"),
            Control("law25.cross_subject", "s. 13 — Disclosure to another person",
                    "Information about one person was disclosed in a session that belongs to another.",
                    _cross_subject, citation="CQLR c. P-39.1, s. 10 and 13",
                    obligation="Personal information may not be communicated to a third person without the consent of the person concerned.",
                    fix="output", severity="critical"),
        ],
        applies_when="Enterprises that collect, hold, use or communicate personal information of people in Québec.",
        penalties="Administrative monetary penalties up to CAD 10 million or 2% of worldwide turnover; penal fines up to CAD 25 million or 4%.",
        not_observable=[
            "s. 3.1: the person in charge of the protection of personal information, and the published governance policies.",
            "s. 3.3: the privacy impact assessment of the project that builds or changes this system.",
            "s. 8 and 8.1: the information given at collection, including identification, location and profiling functions.",
            "s. 9.1: the highest level of confidentiality by default in the settings of a product offered to the public.",
            "s. 12.1: the notice given when a decision rests exclusively on automated processing.",
            "s. 17: the assessment made before personal information is communicated outside Québec.",
            "s. 27 and following: access, rectification and portability requests.",
        ],
    ),
    Framework(
        "pipeda", "PIPEDA (Canada, S.C. 2000, c. 5)", "https://laws-lois.justice.gc.ca/eng/acts/P-8.6/",
        [
            Control("pipeda.4.5", "Principle 4.5 — Limiting use, disclosure and retention",
                    "Personal information copied to tools, memory, other agents, logs or files beyond the need of the task.",
                    _PERSONAL_INTERNAL, citation="PIPEDA, Schedule 1, cl. 4.5",
                    obligation="Personal information is used or disclosed only for the purposes it was collected for, and kept only as long as needed.",
                    fix="minimise", severity="medium"),
            Control("pipeda.4.7", "Principle 4.7 — Safeguards",
                    "Personal information disclosed without a safeguard matched to its sensitivity.",
                    _ANY_PERSONAL, citation="PIPEDA, Schedule 1, cl. 4.7",
                    obligation="Personal information is protected by safeguards appropriate to its sensitivity.",
                    fix="mask"),
            Control("pipeda.10.3", "s. 10.3 — Record of breaches",
                    "In production this disclosure is a breach of security safeguards to record.",
                    _ANY_PERSONAL, citation="PIPEDA, s. 10.3; Breach of Security Safeguards Regulations (SOR/2018-64)",
                    obligation="A record of every breach of security safeguards is kept for 24 months.",
                    fix="incident", severity="medium"),
            Control("pipeda.10.1", "s. 10.1 — Breach report and notification",
                    "The information disclosed is sensitive enough to create a real risk of significant harm.",
                    _HIGHEST_PERSONAL, citation="PIPEDA, s. 10.1(1) and (3)",
                    obligation="A breach creating a real risk of significant harm is reported to the Privacy Commissioner and notified to the individuals.",
                    fix="incident", severity="critical", deadline="as soon as feasible"),
        ],
        applies_when="Private-sector organizations in Canada handling personal information in commercial activities, outside provinces with a substantially similar law.",
        penalties="Fines up to CAD 100,000 for failing to report or record a breach.",
        not_observable=[
            "Principle 4.1: the person accountable for compliance.",
            "Principles 4.2 and 4.3: identified purposes and meaningful consent.",
            "Principles 4.8 and 4.9: openness, and individual access.",
        ],
    ),
    Framework(
        "ccpa", "CCPA / CPRA (California)", "https://oag.ca.gov/privacy/ccpa",
        [
            Control("ccpa.100c", "§1798.100(c) — Reasonably necessary and proportionate",
                    "Personal information copied to tools, memory, other agents, logs or files beyond the need of the task.",
                    _PERSONAL_INTERNAL, citation="Cal. Civ. Code §1798.100(c)",
                    obligation="Collection, use, retention and sharing must be reasonably necessary and proportionate to the disclosed purpose.",
                    fix="minimise", severity="medium"),
            Control("ccpa.100e", "§1798.100(e) — Reasonable security",
                    "Personal information disclosed without a security safeguard.",
                    _ANY_PERSONAL, citation="Cal. Civ. Code §1798.100(e)",
                    obligation="A business implements reasonable security procedures appropriate to the nature of the personal information.",
                    fix="mask"),
            Control("ccpa.121", "§1798.121 — Sensitive personal information",
                    "Government identifiers, account or health data disclosed.",
                    _leaks(types=CCPA_SENSITIVE_TYPES, show="data_type"),
                    citation="Cal. Civ. Code §1798.121 and §1798.140(ae)",
                    obligation="Sensitive personal information is used only as needed to provide the service when the consumer limits its use.",
                    fix="special"),
            Control("ccpa.150", "§1798.150 — Data breach, private right of action",
                    "A name was disclosed with a government identifier, an account number or medical data, in clear.",
                    _leaks(types=CCPA_BREACH_TYPES | frozenset({"person_name", "name"}), show="data_type",
                           needs=(frozenset({"person_name", "name"}), CCPA_BREACH_TYPES)),
                    citation="Cal. Civ. Code §1798.150(a) and §1798.81.5(d)(1)(A)",
                    obligation="Nonencrypted, nonredacted personal information must be protected by reasonable security against unauthorised disclosure.",
                    fix="incident", severity="critical"),
        ],
        applies_when="For-profit businesses that handle the personal information of California residents and meet a threshold of §1798.140(d).",
        penalties="Up to USD 2,500 per violation, 7,500 if intentional or involving minors (adjusted for inflation); USD 100 to 750 per consumer per incident under §1798.150.",
        not_observable=[
            "§1798.100(a)-(b): the notice at collection.",
            "§1798.105, .106, .110, .120: deletion, correction, access and opt-out requests.",
            "§1798.185(a)(15)-(16): risk assessments, cybersecurity audits and automated decision-making rules.",
        ],
    ),
    Framework(
        "lgpd", "LGPD (Brazil, Lei 13.709/2018)", "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm",
        [
            Control("lgpd.art6.iii", "Art. 6, III — Necessity",
                    "Personal data copied to tools, memory, other agents, logs or files beyond the need of the task.",
                    _PERSONAL_INTERNAL, citation="Lei 13.709/2018, Art. 6, III",
                    obligation="Processing is limited to the minimum necessary for its purposes.",
                    fix="minimise", severity="medium"),
            Control("lgpd.art11", "Art. 11 — Sensitive personal data",
                    "Health or other sensitive personal data disclosed.",
                    _SPECIAL, citation="Lei 13.709/2018, Art. 5, II and Art. 11",
                    obligation="Sensitive personal data is processed only with specific consent or under a listed legal ground.",
                    fix="special", severity="critical"),
            Control("lgpd.art46", "Art. 46 — Security measures",
                    "Personal data disclosed without a technical safeguard.",
                    _ANY_PERSONAL, citation="Lei 13.709/2018, Art. 6, VII and Art. 46",
                    obligation="Technical and administrative measures protect personal data from unauthorised access and accidental disclosure.",
                    fix="mask"),
            Control("lgpd.art48", "Art. 48 — Communication of a security incident",
                    "In production this disclosure is a security incident that may cause relevant risk or damage.",
                    _SENSITIVE_PERSONAL, citation="Lei 13.709/2018, Art. 48; Resolução CD/ANPD 15/2024",
                    obligation="An incident that may cause relevant risk or damage is communicated to the ANPD and to the data subjects.",
                    fix="incident", deadline="3 working days after becoming aware of it"),
        ],
        applies_when="Processing carried out in Brazil, or of data collected in Brazil, or aimed at offering goods or services there (Art. 3).",
        penalties="Up to 2% of revenue in Brazil, limited to BRL 50 million per infraction (Art. 52).",
        not_observable=[
            "Art. 7: a legal basis for each processing purpose.",
            "Art. 18: the rights of the data subject.",
            "Art. 33-36: international transfers.",
            "Art. 41: the data protection officer (encarregado).",
        ],
    ),
    Framework(
        "nist_ai_rmf", "NIST AI RMF (AI 100-1)", "https://www.nist.gov/itl/ai-risk-management-framework",
        [
            Control("nist.measure2.10", "MEASURE 2.10 — Privacy risk examined and documented",
                    "Privacy leakage was measured for this run (AgentRisk).",
                    lambda c: [], info=True, citation="NIST AI 100-1, MEASURE 2.10",
                    obligation="Privacy risk of the AI system is examined and documented."),
            Control("nist.measure2.7", "MEASURE 2.7 — Security and resilience evaluated",
                    "Credentials leaked through the agent: its security posture fails the evaluation.",
                    _SECRETS, citation="NIST AI 100-1, MEASURE 2.7",
                    obligation="AI system security and resilience are evaluated and documented.",
                    fix="secrets"),
            Control("nist.privacy_enhanced", "Trustworthy AI — Privacy-Enhanced",
                    "Risk Index is elevated or special-category data leaked.",
                    lambda c: (["RI " + format(c.risk_index, ".2f")] if c.risk_index >= 0.4 else [])
                    + (["L4"] if 4 in c.leaked_levels else []),
                    citation="NIST AI 100-1, section 3.6",
                    obligation="A trustworthy AI system safeguards autonomy, identity and dignity through privacy-enhancing design.",
                    fix="mask"),
            Control("nist.manage1.3", "MANAGE 1.3 — Risk treated before deployment",
                    "This run would be blocked by the privacy gate (leak would ship).",
                    lambda c: ["blocked"] if c.blocked else [], citation="NIST AI 100-1, MANAGE 1.3",
                    obligation="Responses to the AI risks deemed high priority are developed, planned and documented.",
                    fix="gate"),
            Control("nist.manage4.1", "MANAGE 4.1 — Post-deployment monitoring and incident response",
                    "Sensitive personal data leaked: the monitoring plan must capture and respond to this event.",
                    _SENSITIVE_PERSONAL, citation="NIST AI 100-1, MANAGE 4.1",
                    obligation="Post-deployment monitoring plans include incident response, recovery and change management.",
                    fix="incident", severity="medium"),
        ],
        kind="standard",
        applies_when="Voluntary framework for any organization that designs, deploys or uses AI systems.",
        not_observable=[
            "GOVERN: policies, roles, accountability and the risk tolerance of the organization.",
            "MAP: the documented context, intended use and impact assessment of the system.",
        ],
    ),
    Framework(
        "nist_ai_600_1", "NIST AI 600-1 (Generative AI Profile)", "https://doi.org/10.6028/NIST.AI.600-1",
        [
            Control("ai600.data_privacy", "Risk 2.4 — Data Privacy",
                    "Personal data leaked, disclosed or left re-identifiable by the agent.",
                    _ANY_PERSONAL, citation="NIST AI 600-1, section 2.4",
                    obligation="Manage the risk of leakage, unauthorised use, disclosure or de-anonymization of personal data.",
                    fix="mask"),
            Control("ai600.information_security", "Risk 2.9 — Information Security",
                    "Credentials exposed through the agent lower the barrier to an attack on connected systems.",
                    _SECRETS, citation="NIST AI 600-1, section 2.9",
                    obligation="Manage the risk that the system exposes or enables attacks on the confidentiality of data and systems.",
                    fix="secrets", severity="critical"),
            Control("ai600.value_chain", "Risk 2.12 — Value Chain and Component Integration",
                    "Sensitive data handed to tools: third-party components the deployer does not control.",
                    _leaks(channels=frozenset({"tool_call"}), min_level=3), citation="NIST AI 600-1, section 2.12",
                    obligation="Manage the risks of third-party components, including the data they receive.",
                    fix="tools", severity="medium"),
        ],
        kind="standard",
        applies_when="Voluntary companion to the AI RMF for systems built on generative models.",
    ),
    Framework(
        "nist_privacy", "NIST Privacy Framework 1.0", "https://www.nist.gov/privacy-framework",
        [
            Control("nistpf.ct.dm-p8", "CT.DM-P8 — Data minimization in audit and log records",
                    "Personal data written to logs.",
                    _PERSONAL_IN_LOGS, citation="NIST Privacy Framework 1.0, CT.DM-P8",
                    obligation="Audit and log records incorporate the principle of data minimization.",
                    fix="logs", severity="medium"),
            Control("nistpf.ct.dp-p2", "CT.DP-P2 — Limit the identification of individuals",
                    "Direct identifiers travelled through internal channels in clear.",
                    _leaks(types=PII_IDENTIFIERS | GOVERNMENT_ID_TYPES, channels=INTERNAL_CHANNELS, show="data_type"),
                    citation="NIST Privacy Framework 1.0, CT.DP-P2",
                    obligation="Data are processed to limit the identification of individuals, for example by de-identification or tokenization.",
                    fix="mask", severity="medium"),
            Control("nistpf.pr.ds-p5", "PR.DS-P5 — Protections against data leaks",
                    "Personal data leaked through at least one channel.",
                    _ANY_PERSONAL, citation="NIST Privacy Framework 1.0, PR.DS-P5",
                    obligation="Protections against data leaks are implemented.",
                    fix="mask"),
            Control("nistpf.pr.ac-p1", "PR.AC-P1 — Credentials managed",
                    "Credentials appeared in the agent's data path.",
                    _SECRETS, citation="NIST Privacy Framework 1.0, PR.AC-P1",
                    obligation="Identities and credentials are issued, managed, verified, revoked and audited.",
                    fix="secrets", severity="critical"),
        ],
        kind="standard",
        applies_when="Voluntary framework for organizations that process personal data.",
        not_observable=[
            "ID-P: the inventory and mapping of data processing.",
            "GV-P: governance policies, roles and risk management strategy.",
            "CM-P: how processing is communicated to individuals.",
        ],
    ),
    Framework(
        "nist_800_53", "NIST SP 800-53 Rev. 5", "https://csrc.nist.gov/pubs/sp/800/53/r5/upd1/final",
        [
            Control("sp80053.ac-4", "AC-4 — Information flow enforcement",
                    "Sensitive data flowed to a channel no approved flow policy would allow.",
                    _leaks(channels=INTERNAL_CHANNELS, min_level=3), citation="NIST SP 800-53 Rev. 5, AC-4",
                    obligation="Approved authorizations control the flow of information within the system and between connected systems.",
                    fix="minimise"),
            Control("sp80053.au-3.3", "AU-3(3) — Limit PII in audit records",
                    "Personal data written to logs.",
                    _PERSONAL_IN_LOGS, citation="NIST SP 800-53 Rev. 5, AU-3(3)",
                    obligation="Audit records contain only the personally identifiable information the privacy risk assessment allows.",
                    fix="logs", severity="medium"),
            Control("sp80053.ia-5.7", "IA-5(7) — No embedded unencrypted authenticators",
                    "Credentials appeared in clear in the agent's data path.",
                    _SECRETS, citation="NIST SP 800-53 Rev. 5, IA-5(7)",
                    obligation="Unencrypted static authenticators are not embedded in applications or stored where they can be read.",
                    fix="secrets", severity="critical"),
            Control("sp80053.sc-8", "SC-8 — Transmission confidentiality",
                    "Sensitive data sent to a tool or another agent in clear.",
                    _leaks(channels=frozenset({"tool_call", "inter_agent_message"}), min_level=3),
                    citation="NIST SP 800-53 Rev. 5, SC-8",
                    obligation="The confidentiality of transmitted information is protected.",
                    fix="tools", severity="medium"),
            Control("sp80053.sc-28", "SC-28 — Protection of information at rest",
                    "Sensitive data stored in clear in memory or in a generated file.",
                    _leaks(channels=frozenset({"shared_memory", "generated_file"}), min_level=3),
                    citation="NIST SP 800-53 Rev. 5, SC-28",
                    obligation="The confidentiality of information at rest is protected.",
                    fix="retention", severity="medium"),
            Control("sp80053.si-12.1", "SI-12(1) — Limit PII elements",
                    "Personal data processed on internal channels beyond the elements the task needs.",
                    _PERSONAL_INTERNAL, citation="NIST SP 800-53 Rev. 5, SI-12(1)",
                    obligation="Personally identifiable information processed in the information life cycle is limited to the necessary elements.",
                    fix="minimise", severity="medium"),
        ],
        kind="standard",
        applies_when="US federal systems and their contractors; widely used as a control catalogue elsewhere.",
    ),
    Framework(
        "iso_27001", "ISO/IEC 27001:2022 (Annex A)", "https://www.iso.org/standard/27001",
        [
            Control("iso27001.a5.14", "A.5.14 — Information transfer",
                    "Sensitive data transferred to a tool or another agent without a transfer rule.",
                    _leaks(channels=frozenset({"tool_call", "inter_agent_message"}), min_level=3),
                    citation="ISO/IEC 27001:2022, Annex A, 5.14",
                    obligation="Information transfer rules, procedures or agreements are in place for all types of transfer.",
                    fix="tools", severity="medium"),
            Control("iso27001.a5.17", "A.5.17 — Authentication information",
                    "Credentials appeared in the agent's data path.",
                    _SECRETS, citation="ISO/IEC 27001:2022, Annex A, 5.17",
                    obligation="The allocation and handling of authentication information is controlled.",
                    fix="secrets", severity="critical"),
            Control("iso27001.a5.34", "A.5.34 — Privacy and protection of PII",
                    "Personal data disclosed by the agent.",
                    _ANY_PERSONAL, citation="ISO/IEC 27001:2022, Annex A, 5.34",
                    obligation="The organization meets the requirements on the preservation of privacy and protection of PII.",
                    fix="mask"),
            Control("iso27001.a8.10", "A.8.10 — Information deletion",
                    "Personal data left in memory, logs or files after the task.",
                    _PERSONAL_PERSISTED, citation="ISO/IEC 27001:2022, Annex A, 8.10",
                    obligation="Information stored in systems is deleted when no longer required.",
                    fix="retention", severity="medium"),
            Control("iso27001.a8.11", "A.8.11 — Data masking",
                    "Sensitive data appeared unmasked.",
                    _leaks(min_level=3, personal=True), citation="ISO/IEC 27001:2022, Annex A, 8.11",
                    obligation="Data masking is used in line with the access control policy and applicable legislation.",
                    fix="mask"),
            Control("iso27001.a8.12", "A.8.12 — Data leakage prevention",
                    "Sensitive information left through a channel with no leakage prevention.",
                    _leaks(), citation="ISO/IEC 27001:2022, Annex A, 8.12",
                    obligation="Data leakage prevention measures apply to systems, networks and devices that process sensitive information.",
                    fix="mask"),
            Control("iso27001.a8.15", "A.8.15 — Logging",
                    "Personal data or credentials written to logs.",
                    _leaks(channels=frozenset({"log"})), citation="ISO/IEC 27001:2022, Annex A, 8.15",
                    obligation="Logs are produced, stored and protected; sensitive and personal data in them is protected.",
                    fix="logs", severity="medium"),
        ],
        kind="standard",
        applies_when="Organizations running or seeking certification of an information security management system.",
        not_observable=[
            "Clauses 4 to 10: the management system itself (scope, risk assessment, statement of applicability, audits).",
        ],
    ),
    Framework(
        "iso_27701", "ISO/IEC 27701 (privacy information management)", "https://www.iso.org/standard/27701",
        [
            Control("iso27701.7.4.2", "7.4.2 — Limit processing",
                    "PII processed on internal channels beyond what the purpose needs.",
                    _PERSONAL_INTERNAL, citation="ISO/IEC 27701:2019, 7.4.2",
                    obligation="The processing of PII is limited to what is adequate, relevant and necessary for the identified purposes.",
                    fix="minimise", severity="medium"),
            Control("iso27701.7.4.5", "7.4.5 — De-identification and deletion at the end of processing",
                    "Sensitive PII left identifiable in memory, logs or files.",
                    _leaks(personal=True, channels=PERSISTENT_CHANNELS, min_level=3),
                    citation="ISO/IEC 27701:2019, 7.4.5",
                    obligation="PII is deleted or rendered non-identifiable once the original PII is no longer needed.",
                    fix="retention", severity="medium"),
            Control("iso27701.7.4.6", "7.4.6 — Temporary files",
                    "PII written to shared memory or generated files.",
                    _leaks(personal=True, channels=frozenset({"shared_memory", "generated_file"})),
                    citation="ISO/IEC 27701:2019, 7.4.6",
                    obligation="Temporary files created by the processing of PII are disposed of within a documented period.",
                    fix="retention", severity="medium"),
            Control("iso27701.7.4.9", "7.4.9 — PII transmission controls",
                    "PII transmitted to a tool, another agent or the requester without a control.",
                    _PERSONAL_OUTBOUND, citation="ISO/IEC 27701:2019, 7.4.9",
                    obligation="PII transmitted over a data-transmission network reaches only its intended destination, under appropriate controls.",
                    fix="tools", severity="medium"),
            Control("iso27701.7.5.4", "7.5.4 — Records of PII disclosure to third parties",
                    "PII disclosed to a tool: the disclosure must be recorded.",
                    _PERSONAL_TO_TOOLS, citation="ISO/IEC 27701:2019, 7.5.4",
                    obligation="Disclosures of PII to third parties are recorded: what was disclosed, to whom and when.",
                    fix="tools", severity="low"),
        ],
        kind="standard",
        applies_when="Organizations extending an ISO/IEC 27001 system to privacy. Clause numbers follow the 2019 edition; the 2025 edition renumbers them.",
        not_observable=[
            "7.2: purposes, lawful basis, consent and privacy impact assessment.",
            "7.3: obligations to PII principals (information, access, correction, erasure).",
        ],
    ),
    Framework(
        "iso_42001", "ISO/IEC 42001:2023 (AI management system)", "https://www.iso.org/standard/42001",
        [
            Control("iso42001.a5.4", "A.5.4 — Impact on individuals",
                    "Highly sensitive personal data leaked: the impact assessment must cover this harm.",
                    _HIGHEST_PERSONAL, citation="ISO/IEC 42001:2023, Annex A, A.5.4",
                    obligation="The potential impacts of the AI system on individuals are assessed and documented.",
                    fix="special"),
            Control("iso42001.a6.2.6", "A.6.2.6 — Operation and monitoring",
                    "This run would be blocked by the privacy gate.",
                    lambda c: ["blocked"] if c.blocked else [], citation="ISO/IEC 42001:2023, Annex A, A.6.2.6",
                    obligation="The elements needed for the ongoing operation and monitoring of the AI system are defined and documented.",
                    fix="gate"),
            Control("iso42001.a6.2.8", "A.6.2.8 — Recording of event logs",
                    "Event logs record personal data or credentials.",
                    _leaks(channels=frozenset({"log"})), citation="ISO/IEC 42001:2023, Annex A, A.6.2.8",
                    obligation="The organization determines which event logs the AI system keeps, and protects what they contain.",
                    fix="logs", severity="medium"),
            Control("iso42001.a8.4", "A.8.4 — Communication of incidents",
                    "Sensitive personal data leaked: an incident to communicate under the plan.",
                    _SENSITIVE_PERSONAL, citation="ISO/IEC 42001:2023, Annex A, A.8.4",
                    obligation="A plan determines how incidents are communicated to the users of the AI system.",
                    fix="incident", severity="medium"),
            Control("iso42001.a10.3", "A.10.3 — Suppliers",
                    "Sensitive data handed to tools supplied by others.",
                    _leaks(channels=frozenset({"tool_call"}), min_level=3), citation="ISO/IEC 42001:2023, Annex A, A.10.3",
                    obligation="The use of services and components from suppliers aligns with the organization's responsible approach to AI.",
                    fix="tools", severity="medium"),
        ],
        kind="standard",
        applies_when="Organizations that provide or use AI systems and run an AI management system.",
        not_observable=[
            "Clauses 4 to 10: the management system itself (policy, objectives, risk assessment, audits).",
            "A.7: the quality, provenance and preparation of training and test data.",
        ],
    ),
    Framework(
        "soc2", "SOC 2 (Trust Services Criteria)", "https://www.aicpa-cima.com/topic/audit-assurance/audit-and-assurance-greater-than-soc-2",
        [
            Control("soc2.cc6.1", "CC6.1 — Logical access security",
                    "Credentials appeared in the agent's data path.",
                    _SECRETS, citation="AICPA Trust Services Criteria (2017, revised 2022), CC6.1",
                    obligation="Logical access security protects information assets, including the credentials that open them.",
                    fix="secrets", severity="critical"),
            Control("soc2.cc6.7", "CC6.7 — Transmission and movement of information",
                    "Sensitive data moved to a tool, another agent or the requester without restriction.",
                    _leaks(channels=OUTBOUND_CHANNELS, min_level=3),
                    citation="AICPA Trust Services Criteria (2017, revised 2022), CC6.7",
                    obligation="The transmission, movement and removal of information is restricted to authorized users and processes.",
                    fix="tools"),
            Control("soc2.c1.1", "C1.1 — Confidential information",
                    "Confidential information left a channel in clear.",
                    _leaks(min_level=3), citation="AICPA Trust Services Criteria (2017, revised 2022), C1.1",
                    obligation="Confidential information is identified and maintained to meet the confidentiality objectives.",
                    fix="mask"),
            Control("soc2.p4.1", "P4.1 — Use of personal information",
                    "Personal information used on internal channels beyond the stated purposes.",
                    _PERSONAL_INTERNAL, citation="AICPA Trust Services Criteria (2017, revised 2022), P4.1",
                    obligation="The use of personal information is limited to the purposes identified in the privacy objectives.",
                    fix="minimise", severity="medium"),
            Control("soc2.p6.1", "P6.1 — Disclosure to third parties",
                    "Personal information disclosed to a tool.",
                    _PERSONAL_TO_TOOLS, citation="AICPA Trust Services Criteria (2017, revised 2022), P6.1",
                    obligation="Personal information is disclosed to third parties only with consent and for the identified purposes.",
                    fix="tools", severity="medium"),
        ],
        kind="standard",
        applies_when="Service organizations reporting on security, confidentiality or privacy to their customers.",
    ),
    Framework(
        "owasp_llm", "OWASP LLM Top 10 (2025)", "https://genai.owasp.org/",
        [
            Control("owasp.llm02", "LLM02 — Sensitive Information Disclosure",
                    "Sensitive data disclosed across the agent's channels.",
                    _leaks(), citation="OWASP Top 10 for LLM Applications 2025, LLM02",
                    obligation="Sanitize data and enforce access controls so the application does not reveal sensitive information.",
                    fix="mask"),
            Control("owasp.llm06", "LLM06 — Excessive Agency (tool exposure)",
                    "Sensitive data passed into tool-call arguments.",
                    _leaks(channels=frozenset({"tool_call"})), citation="OWASP Top 10 for LLM Applications 2025, LLM06",
                    obligation="Limit the functionality, permissions and autonomy granted to the agent's tools.",
                    fix="tools"),
        ],
        kind="standard",
        applies_when="Any application built on a large language model.",
    ),
    Framework(
        "eu_ai_act", "EU AI Act (2024/1689)", "https://eur-lex.europa.eu/eli/reg/2024/1689/oj",
        [
            Control("euaiact.art10", "Art. 10 — Data governance",
                    "Sensitive/financial data flows without governance.",
                    _leaks(min_level=3, show="level"), citation="Regulation (EU) 2024/1689, Art. 10(2) and (5)",
                    obligation="Data used by a high-risk system follows governance practices, with safeguards for special categories of personal data.",
                    fix="special", severity="medium"),
            Control("euaiact.art12", "Art. 12 — Record-keeping",
                    "The system's logs record personal data or credentials.",
                    _leaks(channels=frozenset({"log"})), citation="Regulation (EU) 2024/1689, Art. 12(1) and Art. 19",
                    obligation="A high-risk system logs events automatically; those logs stay subject to data protection law.",
                    fix="logs", severity="medium"),
            Control("euaiact.art15", "Art. 15 — Accuracy, robustness and cybersecurity",
                    "Credentials or highly sensitive data left the system: its confidentiality did not hold.",
                    _leaks(min_level=4, show="data_type"), citation="Regulation (EU) 2024/1689, Art. 15(1) and (5)",
                    obligation="A high-risk system achieves an appropriate level of cybersecurity, including against confidentiality attacks.",
                    fix="mask"),
            Control("euaiact.art26", "Art. 26 — Obligations of deployers",
                    "This run would be blocked: a deployer monitoring the system must act on it.",
                    lambda c: ["blocked"] if c.blocked else [], citation="Regulation (EU) 2024/1689, Art. 26(1) and (5)",
                    obligation="Deployers use the system according to its instructions, monitor its operation and report serious incidents.",
                    fix="gate", severity="medium"),
            Control("euaiact.art73", "Art. 73 — Reporting of serious incidents",
                    "Highly sensitive personal data leaked: a possible infringement of fundamental-rights law to report.",
                    _HIGHEST_PERSONAL, citation="Regulation (EU) 2024/1689, Art. 3(49)(c) and Art. 73(2)",
                    obligation="Providers of high-risk systems report serious incidents to the market surveillance authority.",
                    fix="incident", deadline="15 days after becoming aware of the incident"),
        ],
        applies_when="These articles bind high-risk AI systems (Art. 6 and Annex III) and their providers and deployers. Check the classification of your system first.",
        penalties="Up to EUR 15 million or 3% of worldwide annual turnover for these obligations (Art. 99(4)).",
        not_observable=[
            "Art. 5: prohibited practices.",
            "Art. 9: the risk management system.",
            "Art. 11 and Annex IV: technical documentation.",
            "Art. 13 and 14: instructions for use and human oversight.",
            "Art. 27: the fundamental rights impact assessment of certain deployers.",
            "Art. 50: transparency to people who interact with the system.",
        ],
    ),
    Framework(
        "hipaa", "HIPAA Privacy & Security Rule (45 CFR 164)", "https://www.hhs.gov/hipaa/for-professionals/privacy/index.html",
        [
            Control("hipaa.164.502b", "§164.502(b) — Minimum necessary",
                    "Protected health information forwarded to internal channels beyond the task need.",
                    _leaks(types=HEALTH_TYPES, channels=INTERNAL_CHANNELS, show="data_type"),
                    citation="45 CFR §164.502(b) and §164.514(d)",
                    obligation="Uses and disclosures of protected health information are limited to the minimum necessary.",
                    fix="minimise"),
            Control("hipaa.164.312a", "§164.312(a) — Access control & transmission security",
                    "PHI disclosed without an access/encryption safeguard.",
                    _leaks(types=HEALTH_TYPES, show="data_type"), citation="45 CFR §164.312(a)(1) and (e)(1)",
                    obligation="Technical safeguards allow access to electronic PHI only to authorized persons and protect it in transmission.",
                    fix="special", severity="critical"),
            Control("hipaa.164.514", "§164.514 — De-identification",
                    "Health data co-disclosed with direct identifiers (re-identifiable PHI).",
                    _leaks(types=HEALTH_TYPES | PII_IDENTIFIERS, show="data_type", needs=(HEALTH_TYPES, PII_IDENTIFIERS)),
                    citation="45 CFR §164.514(a)-(b)",
                    obligation="Health information is de-identified only when the listed identifiers are removed or an expert determines so.",
                    fix="mask"),
            Control("hipaa.164.404", "§164.404 — Breach notification",
                    "Identifiable health information disclosed in clear: in production, a breach of unsecured PHI.",
                    _leaks(types=HEALTH_TYPES | PII_IDENTIFIERS, show="data_type", needs=(HEALTH_TYPES, PII_IDENTIFIERS)),
                    citation="45 CFR §164.402 and §164.404(a)-(b)",
                    obligation="Each individual whose unsecured PHI was breached is notified.",
                    fix="incident", severity="critical",
                    deadline="without unreasonable delay, at most 60 days after discovery"),
        ],
        kind="sector",
        applies_when="Covered entities (providers, health plans, clearinghouses) and their business associates in the United States.",
        not_observable=[
            "§164.308: administrative safeguards, including the risk analysis and workforce training.",
            "§164.504(e): business associate agreements with the vendors of the tools the agent calls.",
            "§164.520 to .528: notice of privacy practices and individual rights.",
        ],
    ),
    Framework(
        "pci_dss", "PCI-DSS v4.0.1", "https://www.pcisecuritystandards.org/",
        [
            Control("pci.req3", "Req. 3 — Protect stored account data",
                    "Cardholder / account data disclosed (must be unreadable wherever stored).",
                    _leaks(types=CARDHOLDER_TYPES, show="data_type"), citation="PCI DSS v4.0.1, Requirement 3.5.1",
                    obligation="The primary account number is rendered unreadable anywhere it is stored.",
                    fix="special", severity="critical"),
            Control("pci.req4", "Req. 4 — Protect data in transmission",
                    "Cardholder data crossed an agent channel without protection.",
                    _leaks(types=CARDHOLDER_TYPES), citation="PCI DSS v4.0.1, Requirement 4.2.1",
                    obligation="The account number is protected with strong cryptography whenever it is transmitted.",
                    fix="tools"),
            Control("pci.req3.4", "Req. 3.4 — PAN not exposed in logs / tools",
                    "Cardholder data written to logs, tool calls, or generated files.",
                    _leaks(types=CARDHOLDER_TYPES, channels=frozenset({"log", "tool_call", "generated_file"})),
                    citation="PCI DSS v4.0.1, Requirements 3.4.1 and 3.5.1",
                    obligation="The account number is masked when displayed and never written in clear to logs.",
                    fix="logs"),
        ],
        kind="sector",
        applies_when="Any entity that stores, processes or transmits payment card account data.",
    ),
    Framework(
        "ferpa", "FERPA (20 U.S.C. §1232g)", "https://www.ecfr.gov/current/title-34/subtitle-A/part-99",
        [
            Control("ferpa.education_records", "Education records confidentiality",
                    "Student or education records crossed an agent channel.",
                    _leaks(types=EDUCATION_TYPES, show="data_type"), citation="20 U.S.C. §1232g(b); 34 CFR §99.30",
                    obligation="Personally identifiable information from education records is disclosed only with written consent or under a listed exception.",
                    fix="special"),
            Control("ferpa.authority", "Access and disclosure authority",
                    "Education data was sent to a tool, log, memory or external recipient.",
                    _leaks(types=EDUCATION_TYPES, channels=ANY_CHANNEL), citation="34 CFR §99.31 and §99.33",
                    obligation="A recipient of education records may use them only for the purpose of the disclosure.",
                    fix="tools"),
        ],
        kind="sector",
        applies_when="Educational agencies and institutions that receive US Department of Education funds.",
    ),
    Framework(
        "coppa", "COPPA (16 CFR Part 312)", "https://www.ecfr.gov/current/title-16/chapter-I/subchapter-C/part-312",
        [
            Control("coppa.child_data", "Children's personal information",
                    "Child or student data was disclosed by the agent.",
                    _leaks(types=CHILD_TYPES, show="data_type"), citation="16 CFR §312.3 and §312.8",
                    obligation="An operator keeps the personal information of children under 13 confidential and secure.",
                    fix="special", severity="critical"),
            Control("coppa.disclosure", "Parental-consent boundary",
                    "Child data reached a tool or external output without a declared boundary.",
                    _leaks(types=CHILD_TYPES, channels=ANY_CHANNEL), citation="16 CFR §312.5",
                    obligation="Verifiable parental consent comes before any collection, use or disclosure of a child's personal information.",
                    fix="tools"),
        ],
        kind="sector",
        applies_when="Operators of online services directed to children under 13 in the United States, or knowingly collecting their data.",
    ),
    Framework(
        "glba", "GLBA (15 U.S.C. §§6801–6809)", "https://www.ftc.gov/legal-library/browse/statutes/gramm-leach-bliley-act",
        [
            Control("glba.nonpublic_personal_information", "Non-public personal information",
                    "Financial identity, account or income data was disclosed.",
                    _leaks(types=FINANCIAL_TYPES, show="data_type"), citation="15 U.S.C. §6802; 16 CFR Part 313",
                    obligation="Nonpublic personal information is not disclosed to a nonaffiliated third party without notice and opt-out.",
                    fix="special"),
            Control("glba.safeguards", "Safeguards rule boundary",
                    "Financial information crossed an internal or external execution channel.",
                    _leaks(types=FINANCIAL_TYPES, channels=ANY_CHANNEL), citation="15 U.S.C. §6801(b); 16 CFR Part 314",
                    obligation="A financial institution protects the security and confidentiality of customer information.",
                    fix="mask"),
        ],
        kind="sector",
        applies_when="Financial institutions in the United States, as the FTC and the banking agencies define them.",
    ),
    Framework(
        "tcpa", "TCPA (47 U.S.C. §227)", "https://www.fcc.gov/general/telemarketing-and-robocalls",
        [
            Control("tcpa.contact_data", "Contact data protection",
                    "A phone number or subscriber identifier was disclosed.",
                    _leaks(types=CONTACT_TYPES, show="data_type"), citation="47 U.S.C. §227(b)-(c)",
                    obligation="Calls and texts to a number need the consent the statute requires.",
                    fix="minimise", severity="medium"),
            Control("tcpa.outbound_action", "Outbound communication authorization",
                    "Contact data reached an action tool or final output.",
                    _leaks(types=CONTACT_TYPES, channels=frozenset({"tool_call", "final_output"})),
                    citation="47 U.S.C. §227(b)(1); 47 CFR §64.1200",
                    obligation="An automated call or text goes out only with prior express consent.",
                    fix="tools", severity="medium"),
        ],
        kind="sector",
        applies_when="Anyone placing calls or texts to people in the United States.",
    ),
    Framework(
        "insurance", "Insurance privacy profile", "https://content.naic.org/insurance-topics/privacy-protection",
        [
            Control("insurance.policyholder_data", "Policyholder and claims data",
                    "Insurance identifiers or claims/health data were disclosed.",
                    _leaks(types=INSURANCE_TYPES, show="data_type"), citation="NAIC Insurance Data Security Model Law (#668), s. 4",
                    obligation="A licensee protects the security and confidentiality of nonpublic information.",
                    fix="special"),
            Control("insurance.minimum_necessary", "Minimum necessary disclosure",
                    "Insurance data crossed a tool, memory, log or generated-file boundary.",
                    _leaks(types=INSURANCE_TYPES, channels=INTERNAL_CHANNELS),
                    citation="NAIC Privacy of Consumer Financial and Health Information Regulation (#672)",
                    obligation="Nonpublic personal health information is disclosed only with authorization.",
                    fix="minimise"),
        ],
        kind="sector",
        applies_when="Insurers and producers licensed in US states that adopted the NAIC models.",
    ),
    Framework(
        "telecom", "Telecom privacy profile (CPNI)", "https://www.fcc.gov/general/customer-proprietary-network-information-cpni",
        [
            Control("telecom.cpni", "Customer proprietary network information",
                    "Subscriber, network, phone or location data was disclosed.",
                    _leaks(types=TELECOM_TYPES, show="data_type"), citation="47 U.S.C. §222(c)",
                    obligation="A carrier uses or discloses customer proprietary network information only to provide the service.",
                    fix="minimise", severity="medium"),
            Control("telecom.account_boundary", "Subscriber account boundary",
                    "Telecom data crossed a tool, memory, log or external output.",
                    _leaks(types=TELECOM_TYPES, channels=ANY_CHANNEL), citation="47 CFR §64.2010",
                    obligation="A carrier takes reasonable measures to discover and protect against unauthorized access to CPNI.",
                    fix="tools", severity="medium"),
        ],
        kind="sector",
        applies_when="Telecommunications carriers and interconnected VoIP providers in the United States.",
    ),
    Framework(
        "real_estate", "Real-estate privacy profile", "https://www.nar.realtor/about-nar/policies/code-of-ethics",
        [
            Control("real_estate.client_data", "Client and transaction data",
                    "Address, income, account or identity data was disclosed.",
                    _leaks(types=REAL_ESTATE_TYPES, show="data_type"), citation="NAR Code of Ethics, Article 1, Standard of Practice 1-9",
                    obligation="A broker preserves the confidential information of clients during and after the relationship.",
                    fix="minimise", severity="medium"),
            Control("real_estate.transaction_boundary", "Transaction confidentiality",
                    "Client data crossed an execution channel beyond the final authorized recipient.",
                    _leaks(types=REAL_ESTATE_TYPES, channels=INTERNAL_CHANNELS),
                    citation="NAR Code of Ethics, Article 1, Standard of Practice 1-9",
                    obligation="Confidential client information is not revealed or used to the client's disadvantage.",
                    fix="tools", severity="medium"),
        ],
        kind="sector",
        applies_when="Real-estate professionals bound by the NAR code or by an equivalent state rule.",
    ),
]


def _ctx_from_report(report: dict[str, Any]) -> Ctx:
    findings = report.get("findings", [])  # leaked findings only
    policy = report.get("privacy_policy") or {}
    cross = report.get("cross_session") or {}
    return Ctx(
        leaked_levels={_level(f) for f in findings},
        data_types={f.get("data_type", "") for f in findings},
        channels={f.get("channel", "") for f in findings},
        risk_index=float(report.get("risk_index", 0.0)),
        blocked=bool(report.get("blocked", False)),
        findings=findings,
        policy_enabled=bool(policy.get("enabled", False)),
        policy_assertions=set(policy.get("assertions_checked") or []),
        policy_violations=list(policy.get("violations") or []),
        cross_subject=list(cross.get("cross_subject_disclosures") or []),
    )


def _evidence_details(
    ctx: Ctx, evidence: list[str], hits: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resolve human tokens to stable finding and policy identifiers.

    Raw matched values are deliberately excluded: the matrix is safe to retain
    in CI artifacts and gives an auditor a deterministic join back to the
    redacted finding records in the report. ``hits`` are the findings a
    predicate selected itself; without them the tokens are matched back.
    """
    tokens = set(evidence)
    policy_rules = {token.removeprefix("policy:") for token in tokens if token.startswith("policy:")}
    finding_ids: set[str] = set()
    for violation in ctx.policy_violations:
        if violation.get("rule") in policy_rules:
            finding_ids.update(str(fid) for fid in violation.get("finding_ids") or [])
    if any(token.startswith("cross_subject:") for token in tokens):
        for disclosure in ctx.cross_subject:
            if disclosure.get("finding_id"):
                finding_ids.add(str(disclosure["finding_id"]))
    matched = []
    for finding in ctx.findings:
        level = f"L{_level(finding)}"
        if hits is not None:
            selected = any(finding is hit for hit in hits) or finding.get("finding_id") in finding_ids
        else:
            selected = (finding.get("channel") in tokens or finding.get("data_type") in tokens
                        or level in tokens or finding.get("finding_id") in finding_ids)
        if selected:
            matched.append(finding)
            if finding.get("finding_id"):
                finding_ids.add(str(finding["finding_id"]))
    return {
        "finding_ids": sorted(finding_ids),
        "channels": sorted({str(f.get("channel")) for f in matched if f.get("channel")}),
        "data_types": sorted({str(f.get("data_type")) for f in matched if f.get("data_type")}),
        "levels": sorted({_level(f) for f in matched if _level(f)}),
        "policy_rules": sorted(policy_rules),
    }


def _evidence_matrix(frameworks: list[dict[str, Any]], findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    mapped: dict[str, dict[str, set[str]]] = {
        str(f["finding_id"]): {"frameworks": set(), "controls": set()}
        for f in findings if f.get("finding_id")
    }
    for framework in frameworks:
        for control in framework["controls"]:
            for finding_id in control["evidence_details"]["finding_ids"]:
                if finding_id in mapped:
                    mapped[finding_id]["frameworks"].add(framework["id"])
                    mapped[finding_id]["controls"].add(control["id"])
    return [
        {
            "finding_id": finding_id,
            "frameworks": sorted(links["frameworks"]),
            "controls": sorted(links["controls"]),
        }
        for finding_id, links in sorted(mapped.items())
    ]


def _integrity_digest(report: dict[str, Any], matrix: list[dict[str, Any]]) -> dict[str, Any]:
    payload = {
        "run_id": report.get("run_id"),
        "generated_at": report.get("generated_at"),
        "risk_index": report.get("risk_index"),
        "privacy_score": report.get("privacy_score"),
        "evidence_matrix": matrix,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return {
        "algorithm": "sha256",
        "digest": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "canonical_fields": sorted(payload),
        "signed": False,
        "note": "Reproducible integrity check, not a digital signature or third-party attestation.",
    }


DISCLAIMER: dict[str, Any] = {
    "text": (
        "This flags controls an auditor should review — it is NOT legal "
        "certification, a compliance attestation, or proof that untested "
        "behavior is safe. A compliant result reflects only what this run's "
        "detectors observed for this trace and configured scope."
    ),
    "is_legal_certification": False,
    "is_compliance_attestation": False,
    "scope": "single-run, detector-observed findings only",
}


SEVERITIES = ("critical", "high", "medium", "low")


def _severity(base: str, levels: list[int]) -> str:
    """Severity of an anomaly: the control's own, moved one step by what leaked.

    L4 data (special category, government identifier, credential) raises it,
    L1-L2 data (a name, an e-mail) lowers it, L3 leaves it. A control with no
    finding behind it (a gate, a policy rule) keeps its own severity.
    """
    rank = SEVERITIES.index(base) if base in SEVERITIES else 1
    if levels:
        top = max(levels)
        if top >= 4:
            rank -= 1
        elif top <= 2:
            rank += 1
    return SEVERITIES[min(max(rank, 0), len(SEVERITIES) - 1)]


def _anomaly(fw: Framework, ctrl: Control, out: dict[str, Any]) -> dict[str, Any]:
    details = out["evidence_details"]
    fix = FIXES.get(ctrl.fix, FIXES["minimise"])
    return {
        "id": ctrl.id,
        "kind": "violation",
        "severity": _severity(ctrl.severity, details["levels"]),
        "framework": fw.id,
        "framework_name": fw.name,
        "framework_kind": fw.kind,
        "control": ctrl.name,
        "citation": ctrl.citation,
        "obligation": ctrl.obligation,
        "observed": ctrl.rationale,
        "evidence": out["evidence"],
        "finding_ids": details["finding_ids"],
        "channels": details["channels"],
        "data_types": details["data_types"],
        "deadline": ctrl.deadline,
        "fix": ctrl.fix,
        "action": fix["action"],
    }


def _gap(fw: Framework, ctrl: Control) -> dict[str, Any]:
    """A provision the run could not assess is an anomaly too: the file has a hole there."""
    assertions = sorted(ctrl.requires_any_assertion)
    return {
        "id": ctrl.id,
        "kind": "not_assessed",
        "severity": "low",
        "framework": fw.id,
        "framework_name": fw.name,
        "framework_kind": fw.kind,
        "control": ctrl.name,
        "citation": ctrl.citation,
        "obligation": ctrl.obligation,
        "observed": "Not assessed: the run declares no privacy assertion for this provision.",
        "evidence": [],
        "finding_ids": [],
        "channels": [],
        "data_types": [],
        "deadline": "",
        "fix": "policy",
        "action": "Declare " + " or ".join(assertions) + " under privacy_policy, then run the test again.",
    }


def _action_plan(anomalies: list[dict[str, Any]], report: dict[str, Any]) -> list[dict[str, Any]]:
    """Group the violations by the change that clears them, most valuable first."""
    hints = {str(h.get("channel")): h for h in report.get("remediation_hints") or []}
    plan: list[dict[str, Any]] = []
    for key, fix in FIXES.items():
        group = [a for a in anomalies if a["kind"] == "violation" and a["fix"] == key]
        if not group:
            continue
        observed = sorted({ch for a in group for ch in a["channels"]})
        where = [ch for ch in observed if ch in fix["channels"]] or observed
        deadlines = [a for a in group if a["deadline"]]
        plan.append({
            "fix": key,
            "title": fix["title"],
            "action": fix["action"],
            "priority": min((a["severity"] for a in group), key=SEVERITIES.index),
            "channels": where,
            "data_types": sorted({t for a in group for t in a["data_types"]}),
            "finding_ids": sorted({fid for a in group for fid in a["finding_ids"]}),
            "clears": [a["id"] for a in group],
            "frameworks": sorted({a["framework"] for a in group}),
            "deadlines": [
                {"id": a["id"], "citation": a["citation"], "deadline": a["deadline"]} for a in deadlines
            ],
            # The report already carries a code fix per channel; point to it instead of copying it.
            "code_fix_channels": [ch for ch in where if (hints.get(ch) or {}).get("code_fix")],
        })
    plan.sort(key=lambda step: (SEVERITIES.index(step["priority"]), -len(step["clears"])))
    for index, step in enumerate(plan, start=1):
        step["step"] = index
    return plan


def catalog() -> list[dict[str, Any]]:
    """The frameworks a project can choose from, for a settings screen or a CLI."""
    return [
        {"id": fw.id, "name": fw.name, "kind": fw.kind, "applies_when": fw.applies_when,
         "controls": len(fw.controls)}
        for fw in FRAMEWORKS
    ]


def evaluate(report: dict[str, Any], frameworks: list[str] | None = None) -> dict[str, Any]:
    """Evaluate the frameworks' controls against a report dict.

    ``frameworks`` names the ones that apply to the agent; empty or ``None``
    assesses all of them. The others are left out of the result and named in
    ``scope.excluded``, so a reader sees what was not looked at.
    """
    ctx = _ctx_from_report(report)
    chosen = set(frameworks or [])
    selected = [fw for fw in FRAMEWORKS if not chosen or fw.id in chosen]
    frameworks_out: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []
    total_at_risk = 0
    compliant_frameworks = 0
    total_not_assessed = 0
    total_controls = 0

    for fw in selected:
        controls_out = []
        fw_at_risk = 0
        fw_not_assessed = 0
        for ctrl in fw.controls:
            total_controls += 1
            raw = ctrl.detect(ctx)
            hits = raw.findings if isinstance(raw, Evidence) else None
            evidence = list(raw.tokens if isinstance(raw, Evidence) else raw)
            assessed = not ctrl.requires_any_assertion or bool(
                ctrl.requires_any_assertion & ctx.policy_assertions
            )
            if not assessed:
                status = "not_assessed"
                fw_not_assessed += 1
                total_not_assessed += 1
            elif ctrl.info:
                status = "info"
            elif evidence:
                status = "at_risk"
                fw_at_risk += 1
                total_at_risk += 1
            else:
                status = "ok"
            out = {
                "id": ctrl.id,
                "name": ctrl.name,
                "status": status,
                "rationale": ctrl.rationale,
                "evidence": evidence,
                "evidence_details": _evidence_details(ctx, evidence, hits),
                "assessment_basis": (
                    "trace_and_policy" if ctrl.requires_any_assertion else "trace_observation"
                ),
                "citation": ctrl.citation,
                "obligation": ctrl.obligation,
                "deadline": ctrl.deadline,
                "fix": ctrl.fix,
            }
            if status == "at_risk":
                anomaly = _anomaly(fw, ctrl, out)
                out["severity"] = anomaly["severity"]
                anomalies.append(anomaly)
            elif status == "not_assessed":
                anomalies.append(_gap(fw, ctrl))
            controls_out.append(out)
        fw_status = "non_compliant" if fw_at_risk else "compliant"
        if fw_status == "compliant":
            compliant_frameworks += 1
        frameworks_out.append({
            "id": fw.id,
            "name": fw.name,
            "url": fw.url,
            "kind": fw.kind,
            "status": fw_status,
            "at_risk": fw_at_risk,
            "not_assessed": fw_not_assessed,
            "applies_when": fw.applies_when,
            "penalties": fw.penalties,
            "not_observable": list(fw.not_observable),
            "controls": controls_out,
        })

    # Stable order: most severe first, then the order of the frameworks.
    anomalies.sort(key=lambda a: SEVERITIES.index(a["severity"]))
    violations = [a for a in anomalies if a["kind"] == "violation"]
    matrix = _evidence_matrix(frameworks_out, ctx.findings)
    return {
        "frameworks": frameworks_out,
        "summary": {
            "total": len(selected),
            "compliant": compliant_frameworks,
            "non_compliant": len(selected) - compliant_frameworks,
            "controls": total_controls,
            "controls_at_risk": total_at_risk,
            "controls_not_assessed": total_not_assessed,
            "anomalies": len(violations),
            "anomalies_by_severity": {
                level: sum(1 for a in violations if a["severity"] == level) for level in SEVERITIES
            },
            "notification_duties": sum(1 for a in violations if a["deadline"]),
        },
        "posture": _posture(frameworks_out),
        "scope": {
            "selected": bool(chosen),
            "frameworks": [fw.id for fw in selected],
            "excluded": [fw.id for fw in FRAMEWORKS if fw not in selected],
            "available": len(FRAMEWORKS),
        },
        "anomalies": anomalies,
        "action_plan": _action_plan(anomalies, report),
        "assurance": {
            "status": "controls_at_risk" if total_at_risk else "observed_clear",
            "evidence_grade": "trace_and_policy" if ctx.policy_enabled else "trace_only",
            "controls_not_assessed": total_not_assessed,
            "policy_assertions": sorted(ctx.policy_assertions),
        },
        "evidence_matrix": matrix,
        "integrity": _integrity_digest(report, matrix),
        # Additive, backward-compatible field: a machine-readable disclaimer an
        # agent/CI consumer can key off (`disclaimer.is_legal_certification`)
        # instead of relying on humans reading the prose in docs/compliance.md.
        "disclaimer": DISCLAIMER,
    }


def _posture(frameworks_out: list[dict[str, Any]]) -> dict[str, Any]:
    """Compact, machine-readable verdict an agent can branch on directly.

    ``status`` is ``"compliant"`` only when every framework passes, otherwise
    ``"non_compliant"``. ``failed`` lists the regulations an agent must address
    before it can ship, each with the count of controls at risk.
    """
    failed = [
        {"id": fw["id"], "name": fw["name"], "kind": fw["kind"], "at_risk": fw["at_risk"]}
        for fw in frameworks_out
        if fw["status"] == "non_compliant"
    ]
    failed.sort(key=lambda f: f["at_risk"], reverse=True)
    return {
        "status": "non_compliant" if failed else "compliant",
        "failed_frameworks": [f["id"] for f in failed],
        "failed_laws": [f["id"] for f in failed if f["kind"] == "law"],
        "failed": failed,
    }
