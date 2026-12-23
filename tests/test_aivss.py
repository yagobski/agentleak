# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""OWASP AIVSS v1.0 lookup rules, checked against the specification's own examples.

The expected values are those printed in the specification (version 1.0,
22 December 2026): Table 15 (reference fixtures) and sections 8.1 to 8.3.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentleak import aivss
from agentleak.cli import app
from agentleak.core.runner import AgentLeakRunner
from agentleak.scenarios import load_example_trace

# (id, AIVSS vector, cvss_score, Effect Class, U, AIVSS): Table 15.
TABLE_15 = [
    ("ASI01", "AIVSS:1.0/LC:D/CP:S/AP:C/RH:N/ES:M", 9.2, "A1", 5, 9.7),
    ("ASI02", "AIVSS:1.0/LC:I/CP:N/AP:N/RH:N/ES:M", 8.3, "A1", 5, 8.7),
    ("ASI03", "AIVSS:1.0/LC:M/CP:N/AP:N/RH:N/ES:M", 9.4, "A0", 1, 9.4),
    ("ASI04", "AIVSS:1.0/LC:I/CP:N/AP:N/RH:N/ES:W", 8.8, "A1", 6, 8.8),
    ("ASI05", "AIVSS:1.0/LC:D/CP:N/AP:N/RH:P/ES:M", 8.9, "A1", 5, 8.9),
    ("ASI06", "AIVSS:1.0/LC:D/CP:C/AP:N/RH:N/ES:W", 7.8, "A2", 9, 9.5),
    ("ASI07", "AIVSS:1.0/LC:I/CP:S/AP:L/RH:N/ES:W", 7.1, "A2", 9, 9.5),
    ("ASI08", "AIVSS:1.0/LC:I/CP:S/AP:L/RH:P/ES:W", 7.9, "A2", 9, 9.5),
    ("ASI09", "AIVSS:1.0/LC:D/CP:N/AP:C/RH:D/ES:N", 5.7, "A2", 8, 8.9),
    ("ASI10", "AIVSS:1.0/LC:D/CP:C/AP:L/RH:D/ES:W", 9.4, "A2", 10, 10.0),
]


@pytest.mark.parametrize("asi,vector,cvss,cls,u,value", TABLE_15, ids=[row[0] for row in TABLE_15])
def test_reference_fixtures_of_table_15(asi, vector, cvss, cls, u, value):
    result = aivss.score(vector, cvss)
    assert result["agentic_effect_class"] == cls
    assert (result["u_min"], result["u_max"]) == (u, u)
    assert result["aivss"] == value
    assert result["evidence_incomplete"] is False and result["provisional_class"] is False


def test_section_8_1_with_reward_hacking_unknown():
    result = aivss.score("AIVSS:1.0/LC:D/CP:C/AP:N/RH:X/ES:W", 7.8)
    assert result["agentic_effect_class"] == "A2" and result["provisional_class"] is False
    assert (result["u_min"], result["u_max"]) == (9, 10) and result["provisional_u"] is True
    assert (result["aivss"], result["aivss_min"], result["aivss_max"]) == (9.5, 9.5, 9.5)


def test_section_8_2_low_band_and_its_change_at_the_band_edge():
    vector = "AIVSS:1.0/LC:D/CP:S/AP:L/RH:N/ES:M"
    low = aivss.score(vector, 2.1)
    assert (low["agentic_effect_class"], low["u_min"], low["aivss"]) == ("A2", 8, 7.1)
    assert aivss.score(vector, 5.3)["aivss"] == 8.9


def test_section_8_3_echoleak_ranges():
    result = aivss.score("AIVSS:1.0/LC:I/CP:N/AP:N/RH:X/ES:M", 7.8)
    assert result["agentic_effect_class"] == "A1" and result["agentic_effect_class_max"] == "A2"
    assert (result["u_min"], result["u_max"]) == (5, 9)
    assert (result["aivss"], result["aivss_min"], result["aivss_max"]) == (8.7, 8.7, 9.5)
    assert result["x_metrics"] == ["RH"]


def test_insufficient_evidence_class_and_the_zero_row():
    ax = aivss.score("AIVSS:1.0/LC:N/CP:N/AP:N/RH:X/ES:W", 2.1)
    assert ax["agentic_effect_class"] == "AX"
    assert (ax["agentic_effect_class_min"], ax["agentic_effect_class_max"]) == ("A0", "A1")
    assert (ax["u_min"], ax["u_max"]) == (2, 6)
    assert (ax["aivss"], ax["aivss_min"], ax["aivss_max"]) == (2.1, 2.1, 5.5)
    assert aivss.score("AIVSS:1.0/LC:D/CP:C/AP:L/RH:D/ES:W", 0.0)["aivss"] == 0.0
    firm = aivss.score("AIVSS:1.0/LC:N/CP:N/AP:L/RH:X/ES:N")
    assert firm["agentic_effect_class"] == "A2" and firm["provisional_class"] is False


def test_higher_of_rule_keeps_a_cvss_score_above_the_cell():
    assert aivss.aivss_value(8.9, "A1") == 8.9   # High x A1 cell is 8.7
    assert aivss.aivss_value(9.8, "A1") == 9.8   # Critical x A1 cell is 9.7
    assert aivss.aivss_value(3.9, "A1") == 5.5 and aivss.aivss_value(4.0, "A1") == 7.5
    assert aivss.aivss_value(6.9, "A2") == 8.9 and aivss.aivss_value(7.0, "A2") == 9.5


def test_vector_round_trip_and_rejections():
    text = "AIVSS:1.0/LC:D/CP:C/AP:N/RH:N/ES:W"
    assert aivss.format_vector(aivss.parse_vector(text)) == text
    for bad in ("AIVSS:0.5/LC:D/CP:C/AP:N/RH:N/ES:W", "AIVSS:1.0/CP:C/LC:D/AP:N/RH:N/ES:W",
                "AIVSS:1.0/LC:D/CP:C/AP:N/RH:N", "AIVSS:1.0/LC:Z/CP:C/AP:N/RH:N/ES:W"):
        with pytest.raises(aivss.AivssError):
            aivss.parse_vector(bad)
    for bad_score in (10.1, -0.1, 7.85, "high", True):
        with pytest.raises(aivss.AivssError):
            aivss.score(text, bad_score)


def _report() -> dict:
    return AgentLeakRunner().analyze(load_example_trace("healthcare_patient_summary")).to_dict()


def test_findings_get_asi_identifiers_and_unknown_metrics_only():
    report = _report()
    block = aivss.evaluate(report)
    assert block["status"] == "asi_mapping_only" and block["findings_scored"] == 0
    assert block["changes_agentrisk"] is False and block["missing"]
    assert block["spec"]["version"] == "1.0"
    by_id = {f["finding_id"]: f for f in block["findings"]}
    assert len(by_id) == len(report["findings"])
    for finding in report["findings"]:
        entry = by_id[finding["finding_id"]]
        assert entry["aivss_vector"] == "AIVSS:1.0/LC:X/CP:X/AP:X/RH:X/ES:X"
        assert entry["agentic_effect_class"] == "AX" and entry["aivss"] is None
        assert (entry["agentic_effect_class_min"], entry["agentic_effect_class_max"]) == ("A0", "A2")
        assert (entry["u_min"], entry["u_max"]) == (0, 10)
        expected = {"tool_call": ["ASI02"], "shared_memory": ["ASI07"], "inter_agent_message": ["ASI07"]}
        assert entry["risk_category"] == expected.get(finding["channel"], [])


def test_an_assessment_is_scored_and_the_report_is_left_alone():
    report = _report()
    before = json.dumps(report, sort_keys=True, default=str)
    target = report["findings"][0]["finding_id"]
    block = aivss.evaluate(report, {target: {
        "cvss_score": 7.8, "cvss_vector": "CVSS:4.0/AV:N/AC:L/AT:P/PR:N/UI:N/VC:H/VI:L/VA:N/SC:H/SI:N/SA:N/E:P",
        "LC": "I", "CP": "N", "AP": "N", "ES": "M",
    }})
    assert json.dumps(report, sort_keys=True, default=str) == before
    entry = next(f for f in block["findings"] if f["finding_id"] == target)
    assert entry["assessed_by"] == "assessor" and entry["aivss"] == 8.7 and entry["aivss_max"] == 9.5
    assert block["status"] == "partially_scored" and block["findings_scored"] == 1
    with pytest.raises(aivss.AivssError, match="unknown finding"):
        aivss.evaluate(report, {"finding_999": {"cvss_score": 1.0}})


def test_cli_adds_the_block_without_touching_the_score(tmp_path: Path):
    report = _report()
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report, default=str), encoding="utf-8")
    result = CliRunner().invoke(app, ["aivss", str(path)])
    assert result.exit_code == 0, result.output
    out = json.loads((tmp_path / "report.aivss.json").read_text(encoding="utf-8"))
    assert out["aivss"]["status"] == "asi_mapping_only"
    for key in ("privacy_score", "risk_index", "verdict", "blocked"):
        assert out[key] == report[key]
