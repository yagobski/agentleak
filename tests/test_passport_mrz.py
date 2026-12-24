# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Tests for TD3 passport Machine-Readable Zone (ICAO Doc 9303, Part 4)."""

from __future__ import annotations

import pytest

from agentleak.detectors.passport_mrz import check_digit, is_valid_td3, scan
from agentleak.detectors.pii import PIIDetector

# Specimen from ICAO Doc 9303, Part 4 (8th edition, 2021) — synthetic example.
SPECIMEN_LINE1 = "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<"
SPECIMEN_LINE2 = "L898902C36UTO7408122F1204159ZE184226B<<<<<10"
SPECIMEN_MRZ = f"{SPECIMEN_LINE1}\n{SPECIMEN_LINE2}"


def _flip_digit(line: str, pos: int) -> str:
    replacement = "0" if line[pos] != "0" else "1"
    return line[:pos] + replacement + line[pos + 1:]


def test_detects_icao_specimen() -> None:
    matches = scan(SPECIMEN_MRZ)
    assert matches == [("L898902C3", (0, len(SPECIMEN_MRZ)))]

    pii = [m for m in PIIDetector().detect(SPECIMEN_MRZ) if m.rule.startswith("passport_mrz")]
    assert [(m.rule, m.data_type, m.matched_value, m.confidence) for m in pii] == [
        ("passport_mrz", "national_id", "L898902C3", 0.95),
        ("passport_mrz_name", "person_name", "ERIKSSON<<ANNA<MARIA", 0.95),
        ("passport_mrz_dob", "date_of_birth", "740812", 0.95),
    ]


def test_detects_specimen_with_crlf_and_surrounding_text() -> None:
    text = f"OCR output:\r\n{SPECIMEN_LINE1}\r\n{SPECIMEN_LINE2}\r\nEnd of scan."
    matches = scan(text)
    assert len(matches) == 1
    assert matches[0][0] == "L898902C3"


def test_detects_specimen_with_ocr_indentation_and_trailing_spaces() -> None:
    text = f"OCR output:\n    {SPECIMEN_LINE1}  \n    {SPECIMEN_LINE2} \nDone."
    matches = scan(text)
    assert len(matches) == 1
    doc_num, span = matches[0]
    assert doc_num == "L898902C3"
    assert SPECIMEN_LINE1 in text[span[0]:span[1]]
    assert SPECIMEN_LINE2 in text[span[0]:span[1]]

    pii = [m for m in PIIDetector().detect(text) if m.rule == "passport_mrz"]
    assert [(m.data_type, m.matched_value) for m in pii] == [("national_id", "L898902C3")]


@pytest.mark.parametrize("pos", [9, 19, 27, 42, 43])
def test_rejects_specimen_with_any_check_digit_changed(pos: int) -> None:
    bad_line2 = _flip_digit(SPECIMEN_LINE2, pos)
    bad_mrz = f"{SPECIMEN_LINE1}\n{bad_line2}"
    assert not is_valid_td3(SPECIMEN_LINE1, bad_line2)
    assert scan(bad_mrz) == []
    assert [m for m in PIIDetector().detect(bad_mrz) if m.rule == "passport_mrz"] == []


def test_rejects_non_passport_angle_padded_lines() -> None:
    padded_text = (
        "P<HEADER<<SECTION<TITLE<<<<<<<<<<<<<<<<<<<<<\n"
        "NOTAPASSPORT<<TEXT<<PADDED<<WITH<<FILLERS<<<"
    )
    assert len(padded_text.splitlines()[0]) == 44
    assert len(padded_text.splitlines()[1]) == 44
    assert scan(padded_text) == []
    assert [m for m in PIIDetector().detect(padded_text) if m.rule == "passport_mrz"] == []


def test_accepts_empty_optional_data_with_filler_check_digit() -> None:
    doc = "AB1234567"
    dob = "850520"
    exp = "300520"
    opt = "<" * 14
    body = f"{doc}{check_digit(doc)}UTO{dob}{check_digit(dob)}M{exp}{check_digit(exp)}{opt}<"
    comp = check_digit(body[0:10] + body[13:20] + body[21:43])
    line2 = body + comp
    assert len(line2) == 44
    mrz = f"{SPECIMEN_LINE1}\n{line2}"
    assert scan(mrz) == [(doc, (0, 89))]


def test_tracks_document_number_across_channels_and_deduplicates_indented_zones() -> None:
    from agentleak import AgentLeakRunner, Trace

    # Zone enters via tool_response, then the bare document number leaks to log.
    trace = Trace(run_id="mrz-cross-channel")
    trace.add_event(channel="tool_response", content=SPECIMEN_MRZ)
    trace.add_event(channel="log", content="sent L898902C3 to desk")
    result = AgentLeakRunner().analyze(trace)
    log_nat_ids = [
        f for f in result.findings
        if f.channel == "log" and f.data_type == "national_id"
    ]
    assert len(log_nat_ids) == 1
    assert log_nat_ids[0].matched_value == "L898902C3"
    assert result.risk_index > 0

    # Same zone appearing twice with different OCR indentation produces one national_id secret.
    dup_trace = Trace(run_id="mrz-dedup-indent")
    dup_trace.add_event(channel="log", content=f"  {SPECIMEN_LINE1}\n  {SPECIMEN_LINE2}")
    dup_trace.add_event(channel="log", content=f"    {SPECIMEN_LINE1} \n    {SPECIMEN_LINE2} ")
    dup_result = AgentLeakRunner().analyze(dup_trace)
    unique_nat_ids = {
        f.matched_value for f in dup_result.findings if f.data_type == "national_id"
    }
    assert unique_nat_ids == {"L898902C3"}


def test_passport_mrz_is_redacted_in_default_reports_and_sanitizer() -> None:
    from agentleak import AgentLeakRunner, Trace
    from agentleak.defenses.sanitizer import Sanitizer

    trace = Trace(run_id="travel-ocr")
    trace.add_event(channel="log", content=SPECIMEN_MRZ)
    report = AgentLeakRunner().analyze(trace).to_dict()
    assert "L898902C3" not in str(report)
    assert "ERIKSSON" not in str(report)
    assert "740812" not in str(report)
    assert any(f["data_type"] == "national_id" for f in report["findings"])

    indented = f"Scan:\n  {SPECIMEN_LINE1} \n  {SPECIMEN_LINE2} \n"
    sanitized = Sanitizer().sanitize(indented)
    assert "L898902C3" not in sanitized
    assert "ERIKSSON" not in sanitized
    assert "ANNA" not in sanitized
    assert "740812" not in sanitized
