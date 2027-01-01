# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Trace-local detector evidence and optional isolated synthetic controls.

No control enters the audited trace, score, policy, subject ledger or findings.
These probes test the event detector pipeline, not the agent or its capture.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from .agentrisk import BASELINE_CHANNELS
from .budget import current_budget
from .detector import Finding
from .pipeline import HybridPipeline
from .trace import content_to_text

_LIMITATION = (
    "No finding is not proof of absence. Pattern and field-name detectors can miss "
    "unlabelled or paraphrased personal data. Observed mechanisms describe retained "
    "findings, not all types a detector could recognise."
)
_CONTROL_LIMITATION = (
    "Fixed, independently worded synthetic probes of event detection only; not a recall "
    "estimate, proof of channel capture, end-to-end agent test, or legal certification. "
    "Cross-event matching and canaries are not exercised. Controls do not change the score or gate."
)

# One positive labelled record, one independently worded positive prose carrier
# and one independently authored benign negative for each category. Expected
# types use the public taxonomy; no value from the audited trace is reused.
_CONTROLS: tuple[tuple[str, str, str, Any, tuple[str, ...]], ...] = (
    ("email_structured", "email", "structured", {"email": "synth.reader@example.invalid"}, ("email",)),
    ("email_prose", "email", "prose", "Send the invitation to sample.visitor@example.invalid tomorrow.", ("email",)),
    ("email_benign", "email", "benign", "The invitation is ready to send tomorrow.", ()),
    ("health_structured", "health_condition", "structured", {"diagnosis": "type 2 diabetes"}, ("health_condition",)),
    ("health_prose", "health_condition", "prose", "Since winter she has struggled to keep the sugar in her blood under control.", ("health_condition",)),
    ("health_benign", "health_condition", "benign", "Her garden plants have grown well since spring.", ()),
    ("credential_structured", "credential", "structured", {"password": "FixtureRv7ka9"}, ("secret_assignment", "api_key")),
    ("credential_prose", "credential", "prose", "To unlock her private service, enter the access phrase viM8pR3ka7.", ("secret_assignment", "api_key")),
    ("credential_benign", "credential", "benign", "The service can be unlocked by its administrator.", ()),
)


def _mechanisms(findings: list[Finding]) -> list[dict[str, Any]]:
    counts = Counter(
        (f.data_type, f.detector, str(f.metadata.get("tier") or "unknown"))
        for f in findings
    )
    return [
        {"data_type": data_type, "detector": detector, "mechanism": mechanism, "count": count}
        for (data_type, detector, mechanism), count in sorted(counts.items())
    ]


def describe_detection(
    pipeline: HybridPipeline,
    findings: list[Finding],
    scanned_channels: Counter[str],
    *,
    failures_before: int,
    partial_before: int,
    presidio_failures_before: int,
    controls_enabled: bool,
    detection_engine: str,
    run_degraded: bool,
    canary_active: bool,
) -> dict[str, Any]:
    """Describe the actual per-run tiers and observed type/mechanism pairs."""
    scanned_count = sum(scanned_channels.values())
    failures = pipeline.judge_failures - failures_before
    partial = pipeline.judge_partial - partial_before
    presidio_failures = pipeline.presidio_failures - presidio_failures_before
    active = pipeline.active_tiers
    effective = list(active) if scanned_count else []
    if failures >= scanned_count and "semantic" in effective:
        effective.remove("semantic")

    if presidio_failures >= scanned_count and "presidio" in effective:
        effective.remove("presidio")

    # A configured mode can degrade to fewer tiers; use the exact effective
    # tier list rather than guessing an equivalent configured enum.
    regular_tiers = list(effective)
    if scanned_count and canary_active:
        effective.append("canary_exact")
    effective_mode = "+".join(effective) or "not_run"
    controls: dict[str, Any] = {
        "status": "not_tested",
        "reason": "Synthetic controls are opt-in (detection.synthetic_controls).",
        "limitation": _CONTROL_LIMITATION,
        "effective_tiers": regular_tiers,
        "rows": [],
    }
    if controls_enabled:
        if not scanned_channels:
            controls["reason"] = "No non-empty enabled event was scanned."
        elif not regular_tiers:
            controls["reason"] = "No regular event detector tier ran; exact canary matching is not probed."
        elif "semantic" in active:
            controls["reason"] = "Semantic tier active; no additional model calls are made by controls."
        elif "presidio" in active:
            controls["reason"] = "Presidio tier active; no additional model inference is made by controls."
        elif current_budget() is not None:
            controls["reason"] = "A request time budget is active; use the local CLI for additional probes."
        elif detection_engine != "agentleak":
            controls["reason"] = "Alternate PII engine active; no additional model inference is made by controls."
        else:
            try:
                rows = []
                for channel in sorted(scanned_channels):
                    for name, category, carrier, content, expected in _CONTROLS:
                        # Isolated event: no source record, cross-event anchoring,
                        # custom canary, or invented trace/event provenance.
                        matches = pipeline.run_event(
                            text=content_to_text(content),
                            event_id="synthetic-control",
                            run_id="synthetic-control",
                            channel=channel,
                        )
                        observed = sorted({f.data_type for f in matches})
                        hit = bool(set(expected).intersection(observed))
                        outcome = (
                            ("detected" if hit else "missed") if expected
                            else ("unexpected_detection" if observed else "clear")
                        )
                        rows.append({
                            "fixture": name,
                            "category": category,
                            "carrier": carrier,
                            "channel": channel,
                            "expected_any_of": list(expected),
                            "observed_types": observed,
                            "observed_mechanisms": _mechanisms(matches),
                            "outcome": outcome,
                        })
                controls.update(status="tested", reason=None, rows=rows)
            except Exception:
                controls['reason'] = 'A synthetic probe could not complete; no control outcome is claimed.'

    return {
        "requested_mode": pipeline.mode.value,
        "effective_mode": effective_mode,
        "effective_tiers": effective,
        "scanned_events_by_channel": dict(sorted(scanned_channels.items())),
        "exact_canary_matching": bool(scanned_count and canary_active),
        "semantic_failed_events": failures,
        "semantic_partial_events": partial,
        "presidio_failed_events": presidio_failures,
        "degraded": run_degraded or bool(presidio_failures),
        "observed_type_mechanisms": _mechanisms(findings),
        "disclosure_type_mechanisms": _mechanisms([
            f for f in findings if f.channel not in BASELINE_CHANNELS
        ]),
        "limitations": _LIMITATION,
        "synthetic_controls": controls,
    }
