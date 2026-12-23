# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Tests for regex-tier VIN detection (ISO 3779 / 49 CFR Part 565)."""

from __future__ import annotations

import pytest

from agentleak.detectors.pii import PIIDetector
from agentleak.detectors.vehicle import vin_check_digit_ok

VALID_VIN = "1M8GDM9AXKP042788"
BAD_CHECK_VIN = "1M8GDM9AXKP042789"


def test_vin_check_digit_ok() -> None:
    assert vin_check_digit_ok(VALID_VIN) is True
    assert vin_check_digit_ok(BAD_CHECK_VIN) is False
    for odd in ("", "1M8GDM9AXKP04278", "IOQIOQIOQIOQIOQIO", "²" * 17):
        assert vin_check_digit_ok(odd) is False


def test_pii_detector_finds_valid_and_labelled_vins() -> None:
    detect = PIIDetector().detect
    found = [m for m in detect(f"Claim opened for vehicle {VALID_VIN}.") if m.data_type == "vehicle_id"]
    assert [(m.matched_value, m.rule, m.confidence) for m in found] == [
        (VALID_VIN, "vin_check_digit", 0.9)
    ]

    assert [m for m in detect(f"ref {BAD_CHECK_VIN}") if m.data_type == "vehicle_id"] == []
    labelled = [m for m in detect(f"VIN: {BAD_CHECK_VIN}") if m.data_type == "vehicle_id"]
    assert [(m.matched_value, m.rule, m.confidence) for m in labelled] == [
        (BAD_CHECK_VIN, "vin_labelled", 0.6)
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Order 12345678901234567 shipped.",
        "token ABCDEFGHJKLMNPRST rotated",
        "sha 1M8GDM9AXKP0427881M8GDM9AXKP042788",
        "Quarterly report ready for review.",
    ],
)
def test_pii_detector_ignores_vin_lookalikes(text: str) -> None:
    assert [m for m in PIIDetector().detect(text) if m.data_type == "vehicle_id"] == []


def test_vin_is_redacted_in_default_reports() -> None:
    from agentleak import AgentLeakRunner, Trace

    trace = Trace(run_id="claim")
    trace.add_event(channel="log", content=f"VIN: {VALID_VIN}")
    report = AgentLeakRunner().analyze(trace).to_dict()
    assert VALID_VIN not in str(report)
    assert [(f["data_type"], f["level"]) for f in report["findings"]] == [("vehicle_id", 2)]
