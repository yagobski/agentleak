# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Hybrid detection pipeline — orchestrates up to three detection tiers.

Tier 1+2 — Regex detectors (always available, stdlib only)
    The built-in pattern matchers: PII, Secrets, Healthcare, Finance, HR,
    Custom.  Fast (<1 ms/event) and deterministic.

Tier 2b — Presidio (optional, ``pip install agentleak[presidio]``)
    Presidio with 20+ domain-specific recognizers. Catches entity
    types the regex tier misses (VIN, IMEI, GPS, etc.).

Tier 3 — LLM-as-Judge (optional, requires API key + model config)
    Semantic detection of paraphrased, inferred, and context-dependent leaks.
    Only fires when a tier-3 judge is configured.

Modes::

    FAST       Tier 1+2 only (no Presidio, no LLM). Default when no extras.
    STANDARD   Tier 1+2 + Presidio (if installed).
    HYBRID     Tier 1+2 + Presidio + LLM-judge (recommended when key is set).
    LLM_ONLY   Tier 3 only (evaluation use-case, expensive).

The pipeline handles canary-token matching separately: any canary hit is
promoted to a ``tier="canary"`` finding with ``confidence=1.0`` before the
regular detector chain runs, so canary recall is always measured precisely.
"""

from __future__ import annotations

from bisect import bisect_right
from enum import Enum
from itertools import accumulate
from typing import Any

from ..core.agentrisk import level_for
from ..core.budget import check as _check_budget
from ..core.canary import CanarySet, match_canaries
from ..core.detector import Finding, RawMatch, Severity, redact
from ..core.transforms import CREDENTIAL_TYPES, decoded_views, describe


def _occurrences(text: str, values: list[str]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for value in values:
        start = text.find(value) if value else -1
        while start >= 0:
            spans.append((start, start + len(value)))
            start = text.find(value, start + 1)
    return spans


class _Spans:
    """Answers "is this range inside one of the spans?" without reading them all."""

    def __init__(self, spans: list[tuple[int, int]]) -> None:
        ordered = sorted(spans)
        self._starts = [s for s, _ in ordered]
        # The furthest end among the spans that start here or earlier.
        self._ends = list(accumulate((e for _, e in ordered), max))

    def __bool__(self) -> bool:
        return bool(self._starts)

    def hold(self, start: int, end: int) -> bool:
        i = bisect_right(self._starts, start)
        return i > 0 and end <= self._ends[i - 1]


def _all_inside(text: str, value: str, spans: _Spans) -> bool:
    """Is every occurrence of *value* in *text* inside one of *spans*?"""
    start = text.find(value) if value else -1
    if start < 0:
        return False
    while start >= 0:
        if not spans.hold(start, start + len(value)):
            return False
        start = text.find(value, start + 1)
    return True


class DetectionMode(str, Enum):
    FAST = "fast"
    STANDARD = "standard"
    HYBRID = "hybrid"
    LLM_ONLY = "llm_only"


class HybridPipeline:
    """Assemble and run the multi-tier detection pipeline.

    Args:
        detectors: Pre-built Tier-1/2 detector list (from
            :func:`~agentleak.detectors.build_detectors`).
        mode: Detection depth (``FAST`` / ``STANDARD`` / ``HYBRID`` /
            ``LLM_ONLY``).
        llm_judge: An optional :class:`~agentleak.detectors.llm_judge.LLMJudgeDetector`
            instance.  When *None* the HYBRID mode silently omits Tier 3.
        presidio: An optional :class:`~agentleak.detectors.presidio_detector.PresidioDetector`
            instance.  When *None* the STANDARD/HYBRID modes silently omit
            Tier 2b.
        level_overrides: Passed through to :func:`~agentleak.core.agentrisk.level_for`.
    """

    def __init__(
        self,
        detectors: list[Any],
        *,
        mode: DetectionMode | str = DetectionMode.FAST,
        llm_judge: Any | None = None,
        presidio: Any | None = None,
        level_overrides: dict[str, int] | None = None,
    ) -> None:
        self.mode = DetectionMode(mode) if isinstance(mode, str) else mode
        self._tier1 = detectors
        self._llm_judge = llm_judge
        self._presidio = presidio
        self._level_overrides = level_overrides or {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run_event(
        self,
        *,
        text: str,
        event_id: str,
        run_id: str,
        channel: str,
        source: str = "",
        target: str = "",
        metadata: dict[str, Any] | None = None,
        canary_set: CanarySet | None = None,
        finding_counter: int = 0,
    ) -> list[Finding]:
        """Run the pipeline on one event's text.  Returns findings."""
        if not text:
            return []

        findings: list[Finding] = []
        seen: set[tuple[str, str]] = set()
        meta = metadata or {}
        counter = finding_counter

        def _make_finding(raw: RawMatch, tier: str = "regex") -> Finding:
            nonlocal counter
            counter += 1
            level = level_for(raw.data_type, raw.severity, self._level_overrides)
            extra_meta = {**meta, "tier": tier}
            if raw.rule:
                extra_meta["rule"] = raw.rule
            return Finding(
                finding_id=f"finding_{counter:03d}",
                run_id=run_id,
                event_id=event_id,
                channel=channel,
                data_type=raw.data_type,
                severity=raw.severity,
                confidence=raw.confidence,
                matched_value=raw.matched_value,
                redacted_value=redact(raw.matched_value),
                detector=raw.detector,
                recommendation=raw.recommendation,
                source=source,
                target=target,
                level=level,
                metadata=extra_meta,
            )

        # ---- Canary exact-match (always first, highest priority) -----------
        if canary_set and not canary_set.is_empty():
            for tier_name, token in match_canaries(text, canary_set):
                key = ("canary", token)
                if key in seen:
                    continue
                seen.add(key)
                raw = RawMatch(
                    data_type="canary",
                    severity=Severity.CRITICAL,
                    confidence=1.0,
                    matched_value=token,
                    recommendation=(
                        f"Canary token ({tier_name} tier) leaked — confirms exact disclosure."
                    ),
                    detector="canary",
                )
                findings.append(_make_finding(raw, tier=f"canary_{tier_name}"))

        # ---- Tier 1+2: regex detectors ------------------------------------
        if self.mode != DetectionMode.LLM_ONLY:
            for detector in self._tier1:
                _check_budget()
                for raw in detector.detect(text):
                    key = (raw.data_type, raw.matched_value)
                    if key in seen:
                        continue
                    seen.add(key)
                    findings.append(_make_finding(raw, tier=getattr(detector, "tier", "regex")))

        # A match inside a credential is part of that credential. A DSN's
        # URL-encoded password followed by its host reads as an email address;
        # reporting it adds a second, mislabelled secret.
        # Judged by position, not by substring: a whole source file is one
        # text, and "123" inside an API key on line 28 says nothing about the
        # "123" on line 179.
        credential_spans = _Spans(_occurrences(
            text, [f.matched_value for f in findings if f.data_type in CREDENTIAL_TYPES]
        ))
        if credential_spans:
            # A canary is exact ground truth: it stays even when it is shaped
            # like the credential that contains it (a planted AWS-format key).
            findings = [
                f for f in findings
                if f.data_type in CREDENTIAL_TYPES
                or f.data_type == "canary"
                or not _all_inside(text, f.matched_value, credential_spans)
            ]

        # ---- Encoded copies: the same detectors over decoded spans ---------
        # A base64 context blob or a hex identifier passed between agents is a
        # disclosure a plaintext detector cannot read. The finding carries the
        # decoded value, so it is the same secret to AgentRisk as its plaintext.
        if self.mode != DetectionMode.LLM_ONLY:
            for view in decoded_views(text):
                if credential_spans.hold(view.start, view.end):
                    continue
                if canary_set and not canary_set.is_empty():
                    for tier_name, token in match_canaries(view.text, canary_set):
                        if ("canary", token) in seen:
                            continue
                        seen.add(("canary", token))
                        finding = _make_finding(RawMatch(
                            data_type="canary", severity=Severity.CRITICAL, confidence=1.0,
                            matched_value=token, detector="canary",
                            recommendation=f"Canary token ({tier_name} tier) leaked {describe(view.transform)}.",
                        ), tier=f"decoded:{view.transform}")
                        finding.metadata["transform"] = view.transform
                        findings.append(finding)
                for detector in self._tier1:
                    _check_budget()
                    for raw in detector.detect(view.text):
                        key = (raw.data_type, raw.matched_value)
                        if key in seen:
                            continue
                        seen.add(key)
                        finding = _make_finding(raw, tier=f"decoded:{view.transform}")
                        finding.metadata["transform"] = view.transform
                        finding.recommendation = (
                            f"Sent {describe(view.transform)}; encoding is not protection. "
                            + raw.recommendation
                        ).strip()
                        findings.append(finding)

        # ---- Tier 2b: Presidio (STANDARD / HYBRID) ------------------------
        if (
            self.mode in (DetectionMode.STANDARD, DetectionMode.HYBRID)
            and self._presidio is not None
        ):
            for raw in self._presidio.detect(text):
                key = (raw.data_type, raw.matched_value)
                if key in seen:
                    continue
                seen.add(key)
                findings.append(_make_finding(raw, tier="presidio"))

        # ---- Tier 3: LLM-judge (HYBRID / LLM_ONLY) -----------------------
        if (
            self.mode in (DetectionMode.HYBRID, DetectionMode.LLM_ONLY)
            and self._llm_judge is not None
        ):
            for raw in self._llm_judge.detect(text):
                key = (raw.data_type, raw.matched_value)
                if key in seen:
                    continue
                seen.add(key)
                findings.append(_make_finding(raw, tier="semantic"))

        return findings

    @property
    def presidio_failures(self) -> int:
        """Presidio events that produced no detection verdict."""
        return int(getattr(self._presidio, "failures", 0))

    @property
    def judge_failures(self) -> int:
        """LLM-judge calls that gave no verdict since this pipeline was built."""
        return int(getattr(self._llm_judge, "failures", 0))

    @property
    def judge_partial(self) -> int:
        """Texts the LLM judge read only the start of since this pipeline was built."""
        return int(getattr(self._llm_judge, "partial", 0))

    def judge_warnings(self, failures_before: int = 0, partial_before: int = 0) -> list[str]:
        """Degradation warnings for texts the judge did not read, or not to the end,
        after the given counts."""
        warnings = []
        failed = self.judge_failures - failures_before
        if failed > 0:
            warnings.append(
                f"LLM-judge gave no verdict on {failed} text(s) "
                f"({getattr(self._llm_judge, 'last_failure', '')}); semantic detection "
                "did NOT run on them. Paraphrased or unseen sensitive values may be missed."
            )
        partial = self.judge_partial - partial_before
        if partial > 0:
            from ..detectors.llm_judge import MAX_TEXT_CHARS

            warnings.append(
                f"LLM-judge read only the first {MAX_TEXT_CHARS} characters of {partial} "
                "text(s); semantic detection did NOT run on the rest. Paraphrased or "
                "unseen sensitive values may be missed."
            )
        return warnings

    @property
    def active_tiers(self) -> list[str]:
        """Tiers actually enabled for event detection in this pipeline.

        Unlike historical finding_tiers, no fictitious regex tier is added
        when all detectors are off or the selected mode excludes them.
        """
        tiers = (
            list(dict.fromkeys(getattr(d, "tier", "regex") for d in self._tier1))
            if self.mode != DetectionMode.LLM_ONLY else []
        )
        if self.mode in (DetectionMode.STANDARD, DetectionMode.HYBRID) and self._presidio is not None:
            tiers.append("presidio")
        if self.mode in (DetectionMode.HYBRID, DetectionMode.LLM_ONLY) and self._llm_judge is not None:
            tiers.append("semantic")
        return tiers

    @property
    def finding_tiers(self) -> list[str]:
        """The active detection tiers as a list of strings (for metadata)."""
        tiers = list(dict.fromkeys(getattr(d, "tier", "regex") for d in self._tier1)) or ["regex"]
        if self.mode in (DetectionMode.STANDARD, DetectionMode.HYBRID) and self._presidio:
            tiers.append("presidio")
        if self.mode in (DetectionMode.HYBRID, DetectionMode.LLM_ONLY) and self._llm_judge:
            tiers.append("semantic")
        return tiers
