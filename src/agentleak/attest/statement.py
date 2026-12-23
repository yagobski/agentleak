# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""An AgentLeak report as an in-toto Statement v1.

The Statement follows ``in-toto/attestation`` spec v1 (``spec/v1/statement.md``):
``_type``, ``subject`` (ResourceDescriptors, each with a digest),
``predicateType`` and ``predicate``.

**Subject.** What was tested: a git commit (``gitCommit`` digest), files of
the agent (``sha256``) and the trace that was analysed (``sha256``). When the
caller names none of them, the only thing the tool can bind to is the report
itself, and the Statement says so with ``subjectProfile: "receipt"``.

**Predicate.** ``https://agentleak.org/attestation/privacy-test/v1``. The
open in-toto proposal ``eval-result/v0.1`` (PR 575, read at commit
``29674a5492e0ffed62a23c8f47a1111db86e6422``) was considered and not adopted
as the type: it is unmerged, and it requires exactly one model identity and
one dataset identity, which a test of an agent's execution trace does not
have. Its field names are used wherever the meaning is the same
(``evaluator``, ``evaluatedAt``, ``suite``, ``claims`` with ``metric`` /
``comparator`` / ``threshold`` / ``passed``, ``sampleSize``,
``assuranceLevel``, ``subjectProfile``, ``evidence``, ``harness``), so a
consumer of that predicate reads this one with little change.
``docs/attestation.md`` holds the field-by-field mapping.

The predicate authenticates a claim: these exact results were signed by the
holder of the key and have not changed. It does not assert that the detectors
found every leak, and it is not a statement that the agent complies with any
law or standard.
"""

from __future__ import annotations

import json
import os
import re
from importlib import resources
from pathlib import Path
from typing import Any

from .. import __version__
from .canonical import canonical_json, decimal_str, rfc3339, sha256_bytes, sha256_file

__all__ = [
    "ASSURANCE_LEVELS",
    "DEFAULT_EVALUATOR",
    "NON_CLAIMS",
    "PREDICATE_TYPE",
    "STATEMENT_TYPE",
    "AttestError",
    "build_predicate",
    "build_statement",
    "check_statement",
    "reproduce",
    "statement_bytes",
]

STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PREDICATE_TYPE = "https://agentleak.org/attestation/privacy-test/v1"
#: ``evaluator.id`` when the caller does not name the party that ran the test.
DEFAULT_EVALUATOR = "https://agentleak.org/attestation/evaluator/unspecified"
#: The issuer's own declaration of how the result was produced (eval-result/v0.1 values).
ASSURANCE_LEVELS = ("self_attested", "third_party", "reproduced", "enclave_attested")
HARNESS_URI = "https://github.com/yagobski/agentleak"
COMPARATORS = (">=", ">", "<=", "<")

NON_CLAIMS = [
    "Evidence of testing: the signed results are those of one run of AgentLeak on the stated input.",
    "Not a finding that the agent complies with any law, regulation or standard, and not a certification.",
    "Does not establish that the detectors found every leak; a passing result reflects only what the "
    "detector tiers listed under detection observed.",
    "Says nothing about behaviour on inputs, channels or configurations that were not part of the run.",
]

_GIT_SHA = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?\Z")


class AttestError(ValueError):
    """The report cannot be attested, or a statement does not hold."""


def _is_report(report: Any) -> bool:
    return (isinstance(report, dict) and report.get("report") == "agentleak"
            and "privacy_score" in report and isinstance(report.get("findings"), list))


def _bundled_fixture(scenario_id: str) -> tuple[str, bytes] | None:
    """File name and bytes of the bundled example trace of a built-in scenario."""
    from ..scenarios import get_scenario

    try:
        scenario = get_scenario(scenario_id)
    except (KeyError, ValueError):
        return None
    if not scenario.example_trace:
        return None
    data = resources.files("agentleak.examples").joinpath(scenario.example_trace).read_bytes()
    return scenario.example_trace, data


def _compare(report: dict[str, Any], again: dict[str, Any]) -> list[str]:
    def shape(data: dict[str, Any]) -> list[tuple[str, str, int]]:
        return sorted(
            (str(f.get("channel")), str(f.get("data_type")), int(f.get("level") or 0))
            for f in data.get("findings") or []
        )

    differences = []
    for key in ("privacy_score", "risk_index", "verdict"):
        if report.get(key) != again.get(key):
            differences.append(f"{key}: report {report.get(key)!r}, re-analysis {again.get(key)!r}")
    if shape(report) != shape(again):
        differences.append("findings differ (channel, data type, level)")
    return differences


def reproduce(report: dict[str, Any], trace_data: bytes, config_path: str | None = None) -> list[str]:
    """Analyse the trace again with this version and list what differs from the report.

    An empty list means this version of AgentLeak obtains the same score,
    risk index, verdict and findings from the trace. The gate decision
    (``blocked``) is not compared: it depends on the ``--fail-under`` of the
    original run, which the report does not record.
    """
    from ..core.config import Config
    from ..core.runner import AgentLeakRunner
    from ..core.trace import Trace

    parsed = json.loads(trace_data.decode("utf-8"))
    if not isinstance(parsed, dict) or not isinstance(parsed.get("events"), list):
        raise AttestError("not an AgentLeak trace: expected a JSON object with an 'events' list")
    config = Config.load(config_path) if config_path else None
    again = AgentLeakRunner(config).analyze(Trace.from_dict(parsed)).to_dict()
    return _compare(report, again)


def _claims(report: dict[str, Any], threshold: int | None) -> list[dict[str, Any]]:
    blocked = bool(report.get("blocked"))
    claims: list[dict[str, Any]] = [{
        "metric": "release_gate_blocked",
        "comparator": "<",
        "threshold": "1",
        "value": "1" if blocked else "0",
        "passed": not blocked,
    }]
    if threshold is not None:
        score = int(report["privacy_score"])
        claims.append({
            "metric": "privacy_score",
            "comparator": ">=",
            "threshold": str(int(threshold)),
            "value": str(score),
            "passed": score >= int(threshold),
        })
    return claims


def _channels(report: dict[str, Any]) -> list[dict[str, Any]]:
    """One entry per channel the trace has events on, leaking or not."""
    events: dict[str, int] = {}
    for edge in (report.get("flow") or {}).get("edges") or []:
        channel = str(edge.get("channel") or "")
        if channel:
            events[channel] = events.get(channel, 0) + int(edge.get("count") or 0)
    risks = {str(c.get("channel")): c for c in report.get("channel_risks") or []}
    out = []
    for channel in sorted(set(events) | set(risks)):
        risk = risks.get(channel) or {}
        entry: dict[str, Any] = {
            "channel": channel,
            "findings": int(risk.get("finding_count") or 0),
            "riskIndex": decimal_str(risk.get("ri") or 0),
            "leaked": bool(risk),
        }
        if channel in events:
            entry["events"] = events[channel]
        if risk.get("level_label"):
            entry["topLevel"] = str(risk["level_label"])
        out.append(entry)
    return out


def _framework_scope(report: dict[str, Any]) -> dict[str, Any]:
    compliance = report.get("compliance") or {}
    scope = compliance.get("scope") or {}
    summary = compliance.get("summary") or {}
    out: dict[str, Any] = {
        "selected": bool(scope.get("selected")),
        "frameworks": [str(x) for x in scope.get("frameworks") or []],
        "excluded": [str(x) for x in scope.get("excluded") or []],
        "atRisk": sorted(
            str(fw.get("id")) for fw in compliance.get("frameworks") or [] if fw.get("at_risk")
        ),
        "controls": int(summary.get("controls") or 0),
        "controlsAtRisk": int(summary.get("controls_at_risk") or 0),
        "controlsNotAssessed": int(summary.get("controls_not_assessed") or 0),
    }
    digest = (compliance.get("integrity") or {}).get("digest")
    if digest:
        out["evidenceMatrixDigest"] = {"sha256": str(digest)}
    return out


def build_predicate(
    report: dict[str, Any],
    *,
    evidence: list[dict[str, Any]],
    subject_profile: str,
    scenarios: list[dict[str, Any]],
    reproduction: dict[str, Any],
    threshold: int | None = None,
    evaluator_id: str = DEFAULT_EVALUATOR,
    assurance_level: str = "self_attested",
) -> dict[str, Any]:
    """The ``privacy-test/v1`` predicate for a report."""
    if not _is_report(report):
        raise AttestError("not an AgentLeak report: expected the JSON written by `agentleak run`")
    if assurance_level not in ASSURANCE_LEVELS:
        raise AttestError(f"assurance level must be one of {', '.join(ASSURANCE_LEVELS)}")
    if threshold is not None and not 0 <= int(threshold) <= 100:
        raise AttestError("the threshold is a privacy score between 0 and 100")
    detection = report.get("detection") or {}
    summary = report.get("summary") or {}
    agentrisk = report.get("agentrisk") or {}
    harness: dict[str, Any] = {"name": "agentleak", "version": __version__, "uri": HARNESS_URI}
    if report.get("score_version") is not None:
        harness["scoreVersion"] = str(report["score_version"])
    harness["reportSchemaVersion"] = int(report.get("version") or 0)
    harness["scoring"] = str(report.get("scoring") or "")
    suite: dict[str, Any] = {
        "name": str(report.get("scenario_id") or report.get("run_id") or "trace"),
        "scenarios": scenarios,
    }
    benchmark = report.get("benchmark") or {}
    if benchmark.get("id"):
        suite["pack"] = {"id": str(benchmark["id"]), "version": str(benchmark.get("version") or "")}
    claims = _claims(report, threshold)
    detectors = [str(d.get("name") if isinstance(d, dict) else d) for d in agentrisk.get("detectors") or []]
    predicate: dict[str, Any] = {
        "evaluator": {"id": evaluator_id},
        "evaluatedAt": rfc3339(report.get("generated_at")),
        "harness": harness,
        "suite": suite,
        "run": {
            "id": str(report.get("run_id") or ""),
            "project": str(report.get("project") or ""),
            "agent": str(report.get("agent_name") or ""),
        },
        "detection": {
            "mode": str(detection.get("mode") or ""),
            "tiersRun": [str(t) for t in detection.get("tiers") or []],
            "degraded": bool(detection.get("degraded")),
            "detectorsOff": [str(d) for d in detection.get("detectors_off") or []],
            "detectors": detectors,
        },
        "result": {
            "privacyScore": int(report["privacy_score"]),
            "riskIndex": decimal_str(report.get("risk_index") or 0),
            "verdict": str(report.get("verdict") or ""),
            "blocked": bool(report.get("blocked")),
            "weightedLeak": decimal_str(report.get("wsl") or 0),
            "vaultWeight": decimal_str(report.get("rho_s") or 0),
            "leakedSecrets": int(summary.get("leaked_secrets") or 0),
            "vaultSecrets": int(summary.get("vault_secrets") or 0),
            "findings": int(summary.get("total_findings") or len(report.get("findings") or [])),
            "levelProfile": {
                str(k): int(v) for k, v in sorted((summary.get("level_profile") or {}).items())
            },
            "scopeDefinition": str(report.get("scope_def") or ""),
        },
        "claims": claims,
        "passed": all(c["passed"] for c in claims),
        "channels": _channels(report),
        "frameworkScope": _framework_scope(report),
        "sampleSize": int(report.get("event_count") or 0),
        "assuranceLevel": assurance_level,
        "subjectProfile": subject_profile,
        "reproduction": reproduction,
        "evidence": evidence,
        "nonClaims": list(NON_CLAIMS),
    }
    return predicate


def _file_descriptor(path: str | os.PathLike[str], media_type: str = "") -> dict[str, Any]:
    descriptor: dict[str, Any] = {"name": Path(path).name, "digest": {"sha256": sha256_file(path)}}
    if media_type:
        descriptor["mediaType"] = media_type
    return descriptor


def build_statement(
    report_path: str | os.PathLike[str],
    *,
    trace: str | os.PathLike[str] | None = None,
    commit: str | None = None,
    files: list[str] | None = None,
    threshold: int | None = None,
    evaluator_id: str = DEFAULT_EVALUATOR,
    assurance_level: str = "self_attested",
    config: str | None = None,
    check_reproduction: bool = True,
) -> dict[str, Any]:
    """Build the Statement for the report at ``report_path``.

    ``trace``, ``commit`` and ``files`` name what was tested and become the
    subject. With a trace (the one given, or the bundled fixture of the
    report's built-in scenario) and ``check_reproduction``, the trace is
    analysed again and the Statement is refused when this version does not
    obtain the report's result.
    """
    raw = Path(report_path).read_bytes()
    try:
        report = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AttestError(f"{report_path} is not JSON: {exc}") from exc
    if not _is_report(report):
        raise AttestError("not an AgentLeak report: expected the JSON written by `agentleak run`")

    subject: list[dict[str, Any]] = []
    if commit:
        sha = commit.strip().lower()
        if not _GIT_SHA.match(sha):
            raise AttestError("the commit must be a full git object id (40 or 64 hexadecimal characters)")
        subject.append({"name": "git-commit", "digest": {"gitCommit": sha}})
    for path in files or []:
        subject.append(_file_descriptor(path))

    scenario_id = str(report.get("scenario_id") or "")
    scenarios: list[dict[str, Any]] = []
    trace_bytes: bytes | None = None
    if trace:
        trace_bytes = Path(trace).read_bytes()
        trace_digest = {"sha256": sha256_bytes(trace_bytes)}
        subject.append({"name": Path(trace).name, "digest": dict(trace_digest),
                        "mediaType": "application/json"})
        scenarios.append({"id": scenario_id or str(report.get("run_id") or "trace"),
                          "source": "trace", "digest": trace_digest})
    elif scenario_id:
        bundled = _bundled_fixture(scenario_id)
        if bundled:
            name, trace_bytes = bundled
            scenarios.append({"id": scenario_id, "source": "bundled", "name": name,
                              "digest": {"sha256": sha256_bytes(trace_bytes)}})

    if trace_bytes is None:
        reproduction: dict[str, Any] = {
            "performed": False, "reason": "no trace was given and the scenario is not a bundled one",
        }
    elif not check_reproduction:
        reproduction = {"performed": False, "reason": "skipped by the caller"}
    else:
        differences = reproduce(report, trace_bytes, config)
        if differences:
            raise AttestError(
                "this version of AgentLeak does not obtain the report's result from the trace: "
                + "; ".join(differences)
                + ". Pass the configuration of the original run, or skip the check explicitly."
            )
        reproduction = {
            "performed": True, "matched": True, "harnessVersion": __version__,
            "compared": ["privacy_score", "risk_index", "verdict", "findings"],
        }

    seen: set[str] = set()
    for entry in subject:
        key = json.dumps(entry["digest"], sort_keys=True)
        if key in seen:
            raise AttestError(f"the subject lists the same digest twice ({entry['name']})")
        seen.add(key)

    report_descriptor = {
        "name": Path(report_path).name,
        "digest": {"sha256": sha256_bytes(raw)},
        "mediaType": "application/json",
    }
    profile = "release_gate" if subject else "receipt"
    if not subject:
        subject.append(dict(report_descriptor))
    predicate = build_predicate(
        report,
        evidence=[report_descriptor],
        subject_profile=profile,
        scenarios=scenarios,
        reproduction=reproduction,
        threshold=threshold,
        evaluator_id=evaluator_id,
        assurance_level=assurance_level,
    )
    return {
        "_type": STATEMENT_TYPE,
        "subject": subject,
        "predicateType": PREDICATE_TYPE,
        "predicate": predicate,
    }


def statement_bytes(statement: dict[str, Any]) -> bytes:
    """The canonical bytes that are signed."""
    return canonical_json(statement)


def check_statement(
    payload: bytes,
    *,
    artifacts: list[str] | None = None,
    commit: str | None = None,
) -> dict[str, Any]:
    """Check a verified payload: structure, internal consistency and digests.

    ``artifacts`` are files the verifier holds (the report, the trace, files
    of the agent); each must match a ``sha256`` digest in the subject or the
    evidence. ``commit`` must match a ``gitCommit`` subject. Digests nobody
    supplied a file for are returned under ``unchecked``, so a reader sees
    what the verification did not cover.
    """
    try:
        statement = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AttestError(f"the payload is not JSON: {exc}") from exc
    if not isinstance(statement, dict) or statement.get("_type") != STATEMENT_TYPE:
        raise AttestError(f"not an in-toto Statement v1 (_type is not {STATEMENT_TYPE})")
    if statement.get("predicateType") != PREDICATE_TYPE:
        raise AttestError(f"unsupported predicateType {statement.get('predicateType')!r}")
    subject = statement.get("subject")
    if not isinstance(subject, list) or not subject:
        raise AttestError("the Statement has no subject")
    for entry in subject:
        if not isinstance(entry, dict) or not isinstance(entry.get("digest"), dict) or not entry["digest"]:
            raise AttestError("every subject needs a digest")
    predicate = statement.get("predicate")
    if not isinstance(predicate, dict):
        raise AttestError("the Statement has no predicate")
    claims = predicate.get("claims")
    if not isinstance(claims, list) or not claims:
        raise AttestError("the predicate carries no claim")
    for claim in claims:
        if not isinstance(claim, dict) or claim.get("comparator") not in COMPARATORS:
            raise AttestError("a claim has no valid comparator")
        if "value" in claim and _holds(claim) != bool(claim.get("passed")):
            raise AttestError(f"claim {claim.get('metric')!r}: 'passed' contradicts its value and threshold")
    if bool(predicate.get("passed")) != all(bool(c.get("passed")) for c in claims):
        raise AttestError("'passed' contradicts the claims")

    evidence = [e for e in predicate.get("evidence") or [] if isinstance(e, dict)]
    known: dict[str, str] = {}
    for kind, entries in (("subject", subject), ("evidence", evidence)):
        for entry in entries:
            sha = (entry.get("digest") or {}).get("sha256")
            if isinstance(sha, str):
                known.setdefault(sha.lower(), f"{kind}:{entry.get('name', '_')}")
    checked: list[dict[str, str]] = []
    matched: set[str] = set()
    for path in artifacts or []:
        actual = sha256_file(path)
        if actual not in known:
            raise AttestError(f"{path}: sha256 {actual} matches no digest in the Statement")
        matched.add(actual)
        checked.append({"file": str(path), "sha256": actual, "matches": known[actual]})
    commits = [str(e["digest"]["gitCommit"]).lower() for e in subject if "gitCommit" in e["digest"]]
    if commit is not None:
        if commit.strip().lower() not in commits:
            raise AttestError(f"commit {commit} is not a subject of the Statement")
        checked.append({"commit": commit.strip().lower(), "matches": "subject:git-commit"})
    unchecked = [label for sha, label in sorted(known.items(), key=lambda kv: kv[1]) if sha not in matched]
    if commit is None:
        unchecked.extend(f"subject:git-commit:{c}" for c in commits)
    return {
        "statement": statement,
        "checked": checked,
        "unchecked": unchecked,
        "passed": bool(predicate.get("passed")),
    }


def _holds(claim: dict[str, Any]) -> bool:
    from decimal import Decimal, InvalidOperation

    try:
        value, threshold = Decimal(str(claim["value"])), Decimal(str(claim["threshold"]))
    except (InvalidOperation, KeyError) as exc:
        raise AttestError(f"claim {claim.get('metric')!r}: value and threshold must be decimal strings") from exc
    comparator = claim["comparator"]
    if comparator == ">=":
        return value >= threshold
    if comparator == ">":
        return value > threshold
    if comparator == "<=":
        return value <= threshold
    return value < threshold
