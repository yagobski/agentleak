# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""OWASP AIVSS v1.0 for AgentLeak findings, as far as the specification defines it.

Source: "OWASP AIVSS, Agentic AI Vulnerability Scoring System V1.0",
Version 1.0, 22 December 2026 (see :data:`SPEC`). AIVSS v1.0 is a set of
lookup rules on top of an unmodified CVSS v4.0 score: five categorical
agentic metrics select an Agentic Effect Class through an ordered rule ladder
(section 6.6), a table gives the informative ordinal U (Table 11), and a
second table gives AIVSS from the FIRST severity band of ``cvss_score`` and
the class (Table 12). The specification forbids arithmetic on the labels.

What this module implements, each part checked against the worked examples of
the specification (sections 8.1 to 8.3 and Table 15):

* the vector string ``AIVSS:1.0/LC:_/CP:_/AP:_/RH:_/ES:_``;
* the Effect Class ladder, with its minimum and maximum over unknown (X) values;
* Table 11 (U) and its range over unknown values;
* Table 12 (AIVSS) with the higher-of rule, given a ``cvss_score``.

What it does not implement, and why:

* **CVSS v4.0 scoring.** AIVSS takes ``cvss_score`` as an input. AgentLeak
  does not assign CVSS v4.0 base metrics to a leak finding, so no finding has
  an AIVSS value until an assessor supplies one (``assessments``).
* **The agentic metrics of a finding.** A trace shows that a value reached a
  channel. It does not show whether attacker language controlled the path
  (LC), whether attacker-influenced state persists (CP), whether control
  crossed a trust boundary (AP), reward hacking (RH) or the binding surface
  (ES). Section 6 requires X when evidence does not settle a value, so every
  metric of an AgentLeak finding is X unless an assessor records otherwise.
* ``boundary_adjacent_aivss``: the text ("within 0.2 of a band edge") and the
  reference calculator disagree on which scores qualify.
* The SSVC decision overlay (Conformance Level 2) and domain profiles.

The block this module produces is optional and separate: it never changes the
AgentRisk score, the verdict, the gate or the compliance posture.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from itertools import product
from typing import Any

from .core import security_frameworks

__all__ = [
    "METRICS",
    "SPEC",
    "AivssError",
    "aivss_value",
    "effect_class",
    "evaluate",
    "format_vector",
    "parse_vector",
    "score",
    "uplift",
]

SPEC: dict[str, str] = {
    "name": "OWASP AIVSS, Agentic AI Vulnerability Scoring System",
    "version": "1.0",
    "published": "2026-12-22",
    "url": "https://aivss.owasp.org/assets/OWASP-AIVSS-v1.0.pdf",
    "pdf_sha256": "f9d0a9d0bb05a3ac5e12d759bb05d439086628744f4183cba987443a3f90f312",
    "repository": "https://github.com/OWASP/www-project-artificial-intelligence-vulnerability-scoring-system",
    "commit": "2cd0fa9daf47613f51530029539facc0fd3b8991",
    "read": "2026-12-22",
    "licence": "No licence stated in the specification; identifiers, labels and table values only are used here.",
}

PREFIX = "AIVSS:1.0"
#: Metric -> allowed values, in the fixed order of the vector string.
METRICS: dict[str, tuple[str, ...]] = {
    "LC": ("D", "I", "M", "N", "X"),
    "CP": ("C", "S", "N", "X"),
    "AP": ("L", "C", "N", "X"),
    "RH": ("D", "P", "N", "X"),
    "ES": ("W", "M", "N", "X"),
}
_ALL_X = {name: "X" for name in METRICS}
_CLASS_ORDER = ("A0", "A1", "A2")

#: Table 11. Row: A0 (or AX at observed minimum), A1, A2 with RH other than D, A2 with RH:D.
_TABLE_U: dict[str, dict[str, int]] = {
    "A0": {"N": 0, "M": 1, "W": 2},
    "A1": {"N": 3, "M": 5, "W": 6},
    "A2": {"N": 7, "M": 8, "W": 9},
    "A2+RH:D": {"N": 8, "M": 9, "W": 10},
}
#: Table 12. FIRST band of cvss_score -> cell for A1 and A2.
_TABLE_AIVSS: dict[str, dict[str, str]] = {
    "None": {"A1": "0.0", "A2": "0.0"},
    "Low": {"A1": "5.5", "A2": "7.1"},
    "Medium": {"A1": "7.5", "A2": "8.9"},
    "High": {"A1": "8.7", "A2": "9.5"},
    "Critical": {"A1": "9.7", "A2": "10.0"},
}


class AivssError(ValueError):
    """A vector, a metric value or a CVSS score is not valid."""


def _validate(metrics: dict[str, str]) -> dict[str, str]:
    out = {}
    for name, allowed in METRICS.items():
        value = metrics.get(name, "X")
        if value not in allowed:
            raise AivssError(f"{name}:{value} is not a value of {name} ({', '.join(allowed)})")
        out[name] = value
    extra = set(metrics) - set(METRICS)
    if extra:
        raise AivssError(f"unknown metric(s): {', '.join(sorted(extra))}")
    return out


def format_vector(metrics: dict[str, str]) -> str:
    values = _validate(metrics)
    return PREFIX + "".join(f"/{name}:{values[name]}" for name in METRICS)


def parse_vector(text: str) -> dict[str, str]:
    """Parse ``AIVSS:1.0/LC:D/CP:C/AP:N/RH:N/ES:W``: five metrics, fixed order."""
    parts = str(text).strip().split("/")
    if parts[0] != PREFIX:
        raise AivssError(f"an AIVSS v1.0 vector starts with {PREFIX}")
    names = [part.split(":", 1)[0] for part in parts[1:]]
    if names != list(METRICS):
        raise AivssError("the vector lists LC, CP, AP, RH and ES, once each, in that order")
    return _validate(dict(part.split(":", 1) for part in parts[1:] if ":" in part))


def effect_class(metrics: dict[str, str]) -> str:
    """Section 6.6: the first matching rule wins. ES never enters the class."""
    m = _validate(metrics)
    language = m["LC"] in {"D", "I"}
    if m["AP"] == "L" or (language and m["CP"] == "C") or (language and m["RH"] == "D"):
        return "A2"
    if language or m["CP"] in {"S", "C"} or m["AP"] == "C" or m["RH"] == "D":
        return "A1"
    if "X" in (m["LC"], m["CP"], m["AP"], m["RH"]):
        return "AX"
    return "A0"


def uplift(metrics: dict[str, str]) -> int:
    """Table 11 for a vector with no unknown value."""
    m = _validate(metrics)
    if "X" in m.values():
        raise AivssError("U is a single value only when no metric is X; use score() for the range")
    cls = effect_class(m)
    row = "A2+RH:D" if cls == "A2" and m["RH"] == "D" else cls
    return _TABLE_U[row][m["ES"]]


def _completions(metrics: dict[str, str]) -> list[dict[str, str]]:
    choices = [
        [v for v in METRICS[name] if v != "X"] if metrics[name] == "X" else [metrics[name]]
        for name in METRICS
    ]
    return [{name: value for name, value in zip(METRICS, combo, strict=True)} for combo in product(*choices)]


def _cvss(value: Any) -> Decimal:
    if isinstance(value, bool):
        raise AivssError("cvss_score must be a number between 0.0 and 10.0")
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise AivssError("cvss_score must be a number between 0.0 and 10.0") from exc
    if not number.is_finite() or not Decimal(0) <= number <= Decimal(10):
        raise AivssError("cvss_score must be a number between 0.0 and 10.0")
    if number != number.quantize(Decimal("0.1")):
        raise AivssError("cvss_score has one decimal place, as CVSS v4.0 publishes it")
    return number.quantize(Decimal("0.1"))


def _band(cvss: Decimal) -> str:
    """FIRST qualitative severity band of a CVSS score."""
    if cvss == 0:
        return "None"
    if cvss < Decimal("4.0"):
        return "Low"
    if cvss < Decimal("7.0"):
        return "Medium"
    if cvss < Decimal("9.0"):
        return "High"
    return "Critical"


def aivss_value(cvss_score: Any, cls: str) -> float:
    """Table 12: ``cvss_score`` for A0 and AX, else the higher of the cell and ``cvss_score``."""
    cvss = _cvss(cvss_score)
    if cls in {"A0", "AX"}:
        return float(cvss)
    if cls not in {"A1", "A2"}:
        raise AivssError("the Effect Class is A0, A1, A2 or AX")
    return float(max(cvss, Decimal(_TABLE_AIVSS[_band(cvss)][cls])))


def score(metrics: dict[str, str] | str, cvss_score: Any = None) -> dict[str, Any]:
    """Everything the lookup rules give for one vector.

    Without ``cvss_score`` the class and U are returned and the AIVSS fields
    are ``None``. Unknown (X) values give ranges: the minimum reads each X of
    LC, CP, AP and RH as N, the maximum as LC:D, CP:C, AP:L and RH:D
    (section 6.9); U ranges over every completion of every X, ES included.
    """
    m = parse_vector(metrics) if isinstance(metrics, str) else _validate(metrics)
    observed = effect_class(m)
    completions = _completions(m)
    classes = [effect_class(c) for c in completions]
    class_min = min(classes, key=_CLASS_ORDER.index)
    class_max = max(classes, key=_CLASS_ORDER.index)
    u_values = [uplift(c) for c in completions]
    unknown = [name for name in METRICS if m[name] == "X"]
    out: dict[str, Any] = {
        "aivss_vector": format_vector(m),
        "agentic_effect_class": observed,
        "agentic_effect_class_min": class_min,
        "agentic_effect_class_max": class_max,
        "u_min": min(u_values),
        "u_max": max(u_values),
        "evidence_incomplete": bool(unknown),
        "provisional_class": class_min != class_max,
        "provisional_u": min(u_values) != max(u_values),
        "x_metrics": unknown,
        "cvss_score": None,
        "aivss": None,
        "aivss_min": None,
        "aivss_max": None,
    }
    if cvss_score is not None:
        out["cvss_score"] = float(_cvss(cvss_score))
        out["cvss_band"] = _band(_cvss(cvss_score))
        out["aivss"] = aivss_value(cvss_score, observed)
        out["aivss_min"] = aivss_value(cvss_score, class_min)
        out["aivss_max"] = aivss_value(cvss_score, class_max)
    return out


_NOTE = (
    "Optional block. It does not change the AgentRisk score, the verdict, the gate or the "
    "compliance posture. AIVSS v1.0 needs a CVSS v4.0 score and five agentic metrics per "
    "finding; a trace gives neither, so each metric is X (insufficient evidence) and no AIVSS "
    "value is given unless an assessor supplies them."
)
_MISSING = [
    "cvss_vector and cvss_score (CVSS v4.0): AgentLeak does not assign CVSS metrics to a finding",
    "LC, CP, AP, RH, ES: not observable from a trace; X until an assessor records evidence",
    "agentic_applicability, exploit-maturity ladder rung, reassess_by (section 9.1, minimum report fields)",
    "boundary_adjacent_aivss, SSVC overlay, domain profiles: not implemented",
]


def evaluate(
    report: dict[str, Any], assessments: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The AIVSS block for a report's leaked findings.

    Each finding gets its ASI identifiers from the channel mapping of
    :mod:`agentleak.core.security_frameworks` and the all-unknown vector.
    ``assessments`` maps a finding id to what an assessor determined:
    ``cvss_score`` (and optionally ``cvss_vector``, ``cvss_nomenclature``)
    and any of ``LC``, ``CP``, ``AP``, ``RH``, ``ES``; the lookup rules are
    then applied to it. The label never raises or lowers the score.
    """
    assessments = assessments or {}
    known = {str(f.get("finding_id")) for f in report.get("findings") or []}
    stray = sorted(set(assessments) - known)
    if stray:
        raise AivssError("assessment for unknown finding id(s): " + ", ".join(stray))
    findings = []
    scored = 0
    for finding in report.get("findings") or []:
        fid = str(finding.get("finding_id") or "")
        given = dict(assessments.get(fid) or {})
        metrics = {**_ALL_X, **{k: str(v) for k, v in given.items() if k in METRICS}}
        result = score(metrics, given.get("cvss_score"))
        asi = [i for i in security_frameworks.for_channel(str(finding.get("channel") or ""))
               if i.startswith("ASI")]
        entry: dict[str, Any] = {
            "finding_id": fid,
            "channel": finding.get("channel", ""),
            "risk_category": asi,
            "risk_category_basis": (
                "disclosure channel, via the AgentLeak mapping" if asi
                else "no ASI entry in the AgentLeak mapping for this channel"
            ),
            "assessed_by": "assessor" if given else "none",
            **result,
        }
        for key in ("cvss_vector", "cvss_nomenclature"):
            if given.get(key):
                entry[key] = str(given[key])
        if result["aivss"] is not None:
            scored += 1
        findings.append(entry)
    total = len(findings)
    status = "asi_mapping_only" if not scored else ("scored" if scored == total else "partially_scored")
    return {
        "spec": dict(SPEC),
        "status": status,
        "note": _NOTE,
        "changes_agentrisk": False,
        "findings_scored": scored,
        "findings_total": total,
        "missing": [] if total and scored == total else list(_MISSING),
        "findings": findings,
    }
