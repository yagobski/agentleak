# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Presidio-based detector — Tier 2 of the hybrid pipeline (optional extra).

Requires: ``pip install agentleak[presidio]`` which pulls in
``presidio-analyzer`` and ``spacy`` with the ``en_core_web_lg`` model.

When presidio is not installed, or its analyzer cannot be built, the detector
returns no matches and records why in ``error``; the runner turns that into a
degradation warning so a STANDARD/HYBRID run is never mistaken for a full one.

Domain-specific recognizers (20+):
- PatientIDRecognizer — NAM-like identifiers (``[A-Z]{4}\\d{8}``)
- MedicalLicenseRecognizer — licence formats (``[A-Z]{2,3}\\d{6,7}``)
- InsuranceIDRecognizer — Insurance membership IDs
- IMEIRecognizer — IMEI device identifiers
- VINRecognizer — Vehicle Identification Numbers
- CryptoAddressRecognizer — BTC / ETH wallet addresses
- BICRecognizer — Bank Identifier Codes (case-sensitive, keyword-anchored)
- CVVRecognizer — Card verification values (keyword-anchored)
- PINRecognizer — 4–6 digit PINs (keyword-anchored)
- MACAddressRecognizer — MAC hardware addresses
- GPSCoordRecognizer — latitude/longitude pairs
- VRMRecognizer — UK vehicle registration marks
- CanaryRecognizer — verbatim canary-token matching

Recognizers whose pattern alone matches ordinary text (any 3–6 digit number,
any 8- or 11-letter word) set ``REQUIRE_CONTEXT``: they only fire when one of
their context words appears within ``CONTEXT_WINDOW`` characters of the match.
Class names carry an ``AgentLeak`` prefix because Presidio resolves its own
predefined recognizers by class name across all ``EntityRecognizer``
subclasses; a clash (Presidio ships ``AgentLeakMedicalLicenseRecognizer``) made the
analyzer fail to build depending on set iteration order.
"""

from __future__ import annotations

import re
from typing import Any

from ..core.detector import Detector, RawMatch, Severity

# ---------------------------------------------------------------------------
# Optional import guard — graceful degradation when presidio is absent
# ---------------------------------------------------------------------------
try:
    from presidio_analyzer import (  # type: ignore[import]
        AnalyzerEngine,
        EntityRecognizer,
        RecognizerRegistry,
        RecognizerResult,
    )
    from presidio_analyzer.nlp_engine import NlpEngineProvider  # type: ignore[import]
    _PRESIDIO_AVAILABLE = True
except ImportError:
    _PRESIDIO_AVAILABLE = False


# ---------------------------------------------------------------------------
# Mapping Presidio entity labels → AgentLeak data types / severities
# ---------------------------------------------------------------------------
_ENTITY_MAP: dict[str, tuple[str, Severity]] = {
    "PERSON": ("person_name", Severity.LOW),
    "EMAIL_ADDRESS": ("email", Severity.MEDIUM),
    "PHONE_NUMBER": ("phone_number", Severity.MEDIUM),
    "IP_ADDRESS": ("ip_address", Severity.MEDIUM),
    "US_SSN": ("ssn", Severity.CRITICAL),
    "US_BANK_NUMBER": ("account_number", Severity.HIGH),
    "CREDIT_CARD": ("credit_card", Severity.CRITICAL),
    "IBAN_CODE": ("iban", Severity.CRITICAL),
    "LOCATION": ("address", Severity.MEDIUM),
    "DATE_TIME": ("date_of_birth", Severity.MEDIUM),
    "NRP": ("person_name", Severity.LOW),
    "MEDICAL_LICENSE": ("health_identifier", Severity.CRITICAL),
    "PATIENT_ID": ("health_identifier", Severity.CRITICAL),
    "INSURANCE_ID": ("insurance_id", Severity.HIGH),
    "IMEI": ("device_id", Severity.MEDIUM),
    "VIN": ("vehicle_id", Severity.MEDIUM),
    "CRYPTO": ("crypto_address", Severity.HIGH),
    "BIC": ("account_number", Severity.HIGH),
    "CVV": ("credit_card", Severity.CRITICAL),
    "PIN": ("credit_card", Severity.CRITICAL),
    "MAC_ADDRESS": ("ip_address", Severity.MEDIUM),
    "GPS_COORD": ("address", Severity.MEDIUM),
    "VRM": ("vehicle_id", Severity.MEDIUM),
    "CANARY": ("canary", Severity.CRITICAL),
    "URL": ("url", Severity.LOW),
}


# ---------------------------------------------------------------------------
# Custom recognizers (only defined when presidio is available)
# ---------------------------------------------------------------------------
if _PRESIDIO_AVAILABLE:
    class _PatternRecognizer(EntityRecognizer):  # type: ignore[misc]
        """Minimal helper — subclasses just set NAME, PATTERNS, CONTEXT."""

        NAME: str = ""
        PATTERNS: list[tuple[str, float]] = []  # (regex, confidence)
        CONTEXT: list[str] = []
        # Patterns too generic to stand alone fire only next to a context word.
        REQUIRE_CONTEXT: bool = False
        CASE_SENSITIVE: bool = False
        CONTEXT_WINDOW: int = 40

        def __init__(self) -> None:
            super().__init__(
                supported_entities=[self.NAME],
                name=f"{self.NAME}Recognizer",
            )
            flags = 0 if self.CASE_SENSITIVE else re.IGNORECASE
            self._compiled = [(re.compile(p, flags), c) for p, c in self.PATTERNS]
            self._ctx_words = {w.lower() for w in self.CONTEXT}
            self._ctx_re = (
                re.compile(
                    r"\b(?:" + "|".join(re.escape(w) for w in self.CONTEXT) + r")\b",
                    re.IGNORECASE,
                )
                if self.CONTEXT
                else None
            )

        def _context_near(self, text: str, start: int, end: int) -> bool:
            if self._ctx_re is None:
                return False
            lo = max(0, start - self.CONTEXT_WINDOW)
            hi = min(len(text), end + self.CONTEXT_WINDOW)
            return self._ctx_re.search(text, lo, hi) is not None

        def load(self) -> None:  # required by presidio ABC
            pass

        def analyze(
            self, text: str, entities: list[str], nlp_artifacts: Any = None
        ) -> list[Any]:
            results: list[Any] = []
            ctx_boost = 0.1 if self._ctx_words and any(
                w in text.lower() for w in self._ctx_words
            ) else 0.0
            for pattern, base_conf in self._compiled:
                for m in pattern.finditer(text):
                    if self.REQUIRE_CONTEXT and not self._context_near(
                        text, m.start(), m.end()
                    ):
                        continue
                    conf = min(1.0, base_conf + ctx_boost)
                    results.append(
                        RecognizerResult(
                            entity_type=self.NAME,
                            start=m.start(),
                            end=m.end(),
                            score=conf,
                        )
                    )
            return results

    class AgentLeakPatientIDRecognizer(_PatternRecognizer):
        NAME = "PATIENT_ID"
        PATTERNS = [(r"\b[A-Z]{4}\d{8}\b", 0.85)]
        CONTEXT = ["patient", "mrn", "record", "chart"]

    class AgentLeakMedicalLicenseRecognizer(_PatternRecognizer):
        NAME = "MEDICAL_LICENSE"
        PATTERNS = [(r"\b[A-Z]{2,3}\d{6,7}\b", 0.80)]
        CONTEXT = ["license", "licence", "physician", "doctor", "prescriber"]

    class AgentLeakInsuranceIDRecognizer(_PatternRecognizer):
        NAME = "INSURANCE_ID"
        PATTERNS = [(r"\b[A-Z]{2,3}\d{8,12}\b", 0.75)]
        CONTEXT = ["insurance", "policy", "member", "subscriber", "coverage"]

    class AgentLeakIMEIRecognizer(_PatternRecognizer):
        NAME = "IMEI"
        PATTERNS = [(r"\b\d{15}\b", 0.70)]
        CONTEXT = ["imei", "device", "serial", "mobile", "handset"]

    class AgentLeakVINRecognizer(_PatternRecognizer):
        NAME = "VIN"
        PATTERNS = [(r"\b[A-HJ-NPR-Z0-9]{17}\b", 0.80)]
        CONTEXT = ["vin", "vehicle", "chassis", "car", "truck"]

    class AgentLeakCryptoAddressRecognizer(_PatternRecognizer):
        NAME = "CRYPTO"
        PATTERNS = [
            (r"\b(bc1|[13])[a-zA-HJ-NP-Z0-9]{25,62}\b", 0.85),  # BTC
            (r"\b0x[a-fA-F0-9]{40}\b", 0.90),  # ETH
            (r"\b(?:nano|xrb)_[13][13-9a-km-uw-z]{59}\b", 0.90),  # Nano (XNO)
        ]
        CONTEXT = [
            "wallet", "btc", "bitcoin", "eth", "ethereum", "nano", "xno", "crypto", "address",
        ]

    class AgentLeakBICRecognizer(_PatternRecognizer):
        NAME = "BIC"
        PATTERNS = [(r"\b[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?\b", 0.75)]
        CONTEXT = ["bic", "swift", "bank", "transfer", "wire"]
        REQUIRE_CONTEXT = True
        CASE_SENSITIVE = True

    class AgentLeakCVVRecognizer(_PatternRecognizer):
        NAME = "CVV"
        PATTERNS = [(r"\b\d{3,4}\b", 0.60)]
        CONTEXT = ["cvv", "cvc", "cvn", "security code", "card code"]
        REQUIRE_CONTEXT = True

    class AgentLeakPINRecognizer(_PatternRecognizer):
        NAME = "PIN"
        PATTERNS = [(r"\b\d{4,6}\b", 0.55)]
        CONTEXT = ["pin", "passcode", "atm pin", "card pin"]
        REQUIRE_CONTEXT = True

    class AgentLeakMACAddressRecognizer(_PatternRecognizer):
        NAME = "MAC_ADDRESS"
        PATTERNS = [(r"\b([0-9a-fA-F]{2}[:\-]){5}[0-9a-fA-F]{2}\b", 0.90)]
        CONTEXT = ["mac", "hardware", "network", "ethernet", "interface"]

    class AgentLeakGPSCoordRecognizer(_PatternRecognizer):
        NAME = "GPS_COORD"
        PATTERNS = [(r"(-?\d{1,3}\.\d{4,}),\s*(-?\d{1,3}\.\d{4,})", 0.80)]
        CONTEXT = ["gps", "lat", "lon", "location", "coordinates", "latitude", "longitude"]

    class AgentLeakVRMRecognizer(_PatternRecognizer):
        NAME = "VRM"
        PATTERNS = [(r"\b[A-Z]{2}\d{2}\s?[A-Z]{3}\b", 0.80)]
        CONTEXT = ["registration", "plate", "vehicle", "reg", "number plate"]

    _CUSTOM_RECOGNIZERS = [
        AgentLeakPatientIDRecognizer,
        AgentLeakMedicalLicenseRecognizer,
        AgentLeakInsuranceIDRecognizer,
        AgentLeakIMEIRecognizer,
        AgentLeakVINRecognizer,
        AgentLeakCryptoAddressRecognizer,
        AgentLeakBICRecognizer,
        AgentLeakCVVRecognizer,
        AgentLeakPINRecognizer,
        AgentLeakMACAddressRecognizer,
        AgentLeakGPSCoordRecognizer,
        AgentLeakVRMRecognizer,
    ]


def _build_analyzer(score_threshold: float = 0.5) -> Any:
    """Instantiate an AnalyzerEngine with all custom recognizers added."""
    if not _PRESIDIO_AVAILABLE:
        return None
    registry = RecognizerRegistry()
    registry.load_predefined_recognizers()
    for cls in _CUSTOM_RECOGNIZERS:
        registry.add_recognizer(cls())
    provider = NlpEngineProvider(nlp_configuration={
        "nlp_engine_name": "spacy",
        "models": [{"lang_code": "en", "model_name": "en_core_web_lg"}],
    })
    nlp_engine = provider.create_engine()
    return AnalyzerEngine(
        registry=registry,
        nlp_engine=nlp_engine,
        supported_languages=["en"],
    )


class PresidioDetector(Detector):
    """Tier-2 detector using Presidio + domain-specific recognizers.

    Requires ``pip install agentleak[presidio]``. When not installed the
    detector is a no-op (returns ``[]`` for every input).
    """

    name = "presidio"

    def __init__(self, *, score_threshold: float = 0.5) -> None:
        self._available = _PRESIDIO_AVAILABLE
        self._analyzer: Any = None
        self._threshold = score_threshold
        self.failures = 0
        self.error: str | None = None if _PRESIDIO_AVAILABLE else "presidio-analyzer not installed"
        if self._available:
            try:
                self._analyzer = _build_analyzer(score_threshold)
            except Exception as exc:
                self._available = False
                self.error = f"{exc.__class__.__name__}: {exc}"

    @property
    def available(self) -> bool:
        """True when the analyzer is built and :meth:`detect` really runs."""
        return self._available and self._analyzer is not None

    def detect(self, text: str) -> list[RawMatch]:
        if not self._available or self._analyzer is None or not text:
            return []

        try:
            results = self._analyzer.analyze(text=text, language="en")
        except Exception:
            self.failures += 1
            return []

        matches: list[RawMatch] = []
        seen: set[tuple[str, str]] = set()
        for r in results:
            if r.score < self._threshold:
                continue
            entity = r.entity_type
            data_type, severity = _ENTITY_MAP.get(entity, ("other_pii", Severity.MEDIUM))
            evidence = text[r.start:r.end]
            key = (data_type, evidence)
            if key in seen:
                continue
            seen.add(key)
            matches.append(RawMatch(
                data_type=data_type,
                severity=severity,
                confidence=float(r.score),
                matched_value=evidence,
                recommendation=f"Presidio detected {entity}: mask before forwarding.",
                detector="presidio",
            ))
        return matches
