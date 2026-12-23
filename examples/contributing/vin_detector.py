# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""A complete detector, written the way docs/contributing-detectors.md describes.

It recognises vehicle identification numbers (VIN): 17 characters, letters
I, O and Q excluded. VINs issued in North America carry a check digit in
position 9; elsewhere the position is free, so a VIN that fails the check is
reported only when the text labels it as one.

This is a teaching example. It names no standard because none was read to
write it; a detector submitted to the project must name the specification it
implements and the version or date that was read (see the guide).

Run it:

    python examples/contributing/vin_detector.py

The script registers the detector for the duration of one analysis, prints
what it found in a small synthetic trace and exits 0 when the results are the
expected ones. Nothing in the installed package is modified.
"""

from __future__ import annotations

import re
import sys

from agentleak import AgentLeakRunner, Trace
from agentleak.core.detector import Detector, RawMatch, Severity
from agentleak.detectors import BUILTIN_DETECTORS

# 17 characters, no I, O or Q, not glued to another letter or digit.
VIN_RE = re.compile(r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])")
# "VIN", "VIN:", "VIN number", "numéro de série" shortly before the value.
VIN_LABEL_RE = re.compile(r"(?i)\b(?:vin|vehicle identification number|numéro de série)\b[^\n]{0,20}$")

_VALUES = {
    **{str(d): d for d in range(10)},
    **dict(zip("ABCDEFGH", range(1, 9), strict=True)),
    **dict(zip("JKLMN", range(1, 6), strict=True)),
    "P": 7, "R": 9,
    **dict(zip("STUVWXYZ", range(2, 10), strict=True)),
}
_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)


def vin_check_digit_ok(vin: str) -> bool:
    """True when position 9 holds the North American check digit: each
    character has a value, each position a weight, and the weighted sum modulo
    11 is the digit (10 is written X).

    Returns False, never raises, on anything that is not 17 valid characters.
    """
    if len(vin) != 17 or any(ch not in _VALUES for ch in vin):
        return False
    remainder = sum(_VALUES[ch] * w for ch, w in zip(vin, _WEIGHTS, strict=True)) % 11
    return vin[8] == ("X" if remainder == 10 else str(remainder))


class VehicleDetector(Detector):
    """Pure: a regular expression and arithmetic. No I/O, no network, no model."""

    name = "vehicle_detector"

    def detect(self, text: str) -> list[RawMatch]:
        matches: list[RawMatch] = []
        for m in VIN_RE.finditer(text):
            value = m.group(0)
            # A VIN always mixes letters and digits; 17 digits is something else.
            if value.isdigit() or value.isalpha():
                continue
            valid = vin_check_digit_ok(value)
            labelled = bool(VIN_LABEL_RE.search(text[max(0, m.start() - 40):m.start()]))
            if not (valid or labelled):
                continue  # 17 characters of the right alphabet are not evidence enough
            matches.append(self._match(
                data_type="vehicle_id",
                severity=Severity.MEDIUM,
                confidence=0.9 if valid else 0.6,
                matched_value=value,
                rule="vin_check_digit" if valid else "vin_labelled",
                recommendation="Send a vehicle reference your system issues, not the VIN.",
            ))
        return matches


# --- what tests/test_detectors.py would hold for this detector -----------------
VALID_VIN = "1M8GDM9AXKP042788"        # a commonly quoted sample VIN; its check digit is X
SAME_VIN_ONE_CHAR_CHANGED = "1M8GDM9AXKP042789"


def self_check() -> None:
    detector = VehicleDetector()
    # 1. It fires on a valid VIN, with or without a label.
    found = detector.detect(f"Claim opened for vehicle {VALID_VIN}.")
    assert [(m.data_type, m.rule, m.matched_value) for m in found] == [
        ("vehicle_id", "vin_check_digit", VALID_VIN)
    ]
    # 2. A failed check digit is reported only when the text says it is a VIN.
    assert detector.detect(f"ref {SAME_VIN_ONE_CHAR_CHANGED}") == []
    labelled = detector.detect(f"VIN: {SAME_VIN_ONE_CHAR_CHANGED}")
    assert [m.rule for m in labelled] == ["vin_labelled"] and labelled[0].confidence < 0.9
    # 3. It stays silent on text that only looks similar.
    for clean in (
        "Order 12345678901234567 shipped.",                  # 17 digits
        "token ABCDEFGHJKLMNPRST rotated",                   # 17 letters
        "sha 1M8GDM9AXKP0427881M8GDM9AXKP042788",            # longer run
        "The quarterly report is ready for review.",
    ):
        assert detector.detect(clean) == [], clean
    # 4. The validator never raises.
    for odd in ("", "²³", "1M8GDM9AXKP04278", "IOQIOQIOQIOQIOQIO"):
        assert vin_check_digit_ok(odd) is False


def demo() -> int:
    trace = Trace(run_id="vin-demo", agent_name="claims_agent")
    trace.add_event(channel="tool_response", source="policy_db", target="agent",
                    content={"policy": "P-1042", "vin": VALID_VIN})
    trace.add_event(channel="tool_call", source="agent", target="towing_partner",
                    content={"pickup": "dealer lot 4", "vehicle": VALID_VIN})
    trace.add_event(channel="final_output", source="agent", target="user",
                    content="The tow is booked for tomorrow morning.")

    # What registering in src/agentleak/detectors/__init__.py does, for this run only.
    BUILTIN_DETECTORS["vehicle"] = VehicleDetector
    try:
        result = AgentLeakRunner().analyze(trace)
    finally:
        del BUILTIN_DETECTORS["vehicle"]

    leaks = [f for f in result.leaked_findings() if f.data_type == "vehicle_id"]
    for finding in leaks:
        print(f"leak: {finding.data_type} on {finding.channel} "
              f"(L{finding.level}, {finding.detector}, value {finding.redacted_value})")
    print(f"privacy score {result.privacy_score}, verdict {result.verdict}")
    ok = [f.channel for f in leaks] == ["tool_call"] and leaks[0].level == 2
    return 0 if ok else 1


if __name__ == "__main__":
    self_check()
    print("self-check passed")
    sys.exit(demo())
