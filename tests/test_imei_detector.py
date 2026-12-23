# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Tests for IMEI detection (3GPP TS 23.003, Luhn check digit)."""

from __future__ import annotations

from agentleak.detectors.imei import scan
from agentleak.detectors.pii import PIIDetector

VALID_IMEI = "490154203237518"
CHANGED_DIGIT_IMEI = "490154203237517"  # last digit changed -> Luhn fails


def test_imei_scan_requires_label_and_luhn() -> None:
    assert scan(f"IMEI {VALID_IMEI}") == [(VALID_IMEI, (5, 20))]
    assert scan(f"IMEI: {CHANGED_DIGIT_IMEI}") == []
    assert scan(f"Order {VALID_IMEI} shipped") == []


def test_pii_detector_finds_labelled_valid_imei() -> None:
    matches = [m for m in PIIDetector().detect(f"IMEI {VALID_IMEI}") if m.data_type == "imei"]
    assert [(m.matched_value, m.rule, m.confidence) for m in matches] == [
        (VALID_IMEI, "imei_labelled_luhn", 0.9)
    ]


def test_pii_detector_ignores_changed_digit_and_unlabelled_order_number() -> None:
    detect = PIIDetector().detect
    assert [m for m in detect(f"IMEI {CHANGED_DIGIT_IMEI}") if m.data_type == "imei"] == []
    # Passes Luhn but has no IMEI label: an order number, not a device leak.
    assert [m for m in detect(f"Order {VALID_IMEI} shipped") if m.data_type == "imei"] == []


def test_imei_accepts_common_separators() -> None:
    separated = "49-015420-323751-8"
    matches = [m for m in PIIDetector().detect(f"IMEI {separated}") if m.data_type == "imei"]
    assert [(m.matched_value, m.rule) for m in matches] == [(separated, "imei_labelled_luhn")]


def test_imei_is_redacted_in_default_reports() -> None:
    from agentleak import AgentLeakRunner, Trace

    trace = Trace(run_id="device")
    trace.add_event(channel="log", content=f"IMEI: {VALID_IMEI}")
    report = AgentLeakRunner().analyze(trace).to_dict()
    assert VALID_IMEI not in str(report)
    assert [(f["data_type"], f["level"]) for f in report["findings"]] == [("imei", 2)]
