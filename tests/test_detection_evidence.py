# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Detector evidence must not change the audit or disguise misses as a pass."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from agentleak import AgentLeakRunner, Trace
from agentleak.core.budget import analysis_budget
from agentleak.core.config import Config
from agentleak.core.pipeline import DetectionMode, HybridPipeline
from agentleak.reporters import render


def config(**settings):
    return Config.from_dict({"detection": settings})


def trace():
    t = Trace(run_id="sample")
    t.add_event("tool_response", {"email": "source@example.invalid"})
    t.add_event("final_output", "The appointment is booked.")
    t.add_event("log", "The appointment is booked.")
    return t


def test_evidence_default_has_actual_mechanisms_and_untested_controls():
    report = AgentLeakRunner().analyze(trace()).to_dict()
    e = report["detection_evidence"]
    assert e["requested_mode"] == "fast"
    assert e["effective_tiers"] == ["regex"]
    assert e["effective_mode"] == "regex"
    assert e["scanned_events_by_channel"] == {"final_output": 1, "log": 1, "tool_response": 1}
    assert e["observed_type_mechanisms"] == [
        {"data_type": "email", "detector": "pii_detector", "mechanism": "regex", "count": 1}
    ]
    assert e["disclosure_type_mechanisms"] == []
    assert e["synthetic_controls"]["status"] == "not_tested"
    assert e["synthetic_controls"]["rows"] == []
    assert report["summary"]["total_findings"] == 0


def test_controls_stay_independent_and_report_missed_and_clean_cases():
    before = AgentLeakRunner().analyze(trace()).to_dict()
    after = AgentLeakRunner(config(synthetic_controls=True)).analyze(trace()).to_dict()
    for key in ("privacy_score", "verdict", "risk_index", "blocked", "event_count",
                "summary", "findings", "privacy_policy", "agentrisk", "detection"):
        assert before[key] == after[key], key
    e = after["detection_evidence"]
    assert e["synthetic_controls"]["status"] == "tested"
    rows = e["synthetic_controls"]["rows"]
    assert len(rows) == 27
    assert set(r["channel"] for r in rows) == {"tool_response", "log", "final_output"}
    channel_rows = {r["fixture"]: r for r in rows if r["channel"] == "log"}
    assert channel_rows["email_structured"]["outcome"] == "detected"
    assert channel_rows["email_prose"]["outcome"] == "detected"
    assert channel_rows["health_structured"]["outcome"] == "detected"
    assert channel_rows["health_prose"]["outcome"] == "missed"
    assert channel_rows["health_prose"]["expected_any_of"] == ["health_condition"]
    assert channel_rows["health_prose"]["observed_types"] == []
    assert channel_rows["credential_structured"]["outcome"] == "detected"
    assert channel_rows["credential_prose"]["outcome"] == "missed"
    assert all(r["outcome"] == "clear" for r in channel_rows.values() if r["carrier"] == "benign")
    encoded = json.dumps(e)
    assert "FixtureRv7ka9" not in encoded
    assert "source@example.invalid" not in encoded
    assert "synth.reader@example.invalid" not in encoded
    assert "proof of absence" in e["limitations"]


def test_only_scanned_channels_are_tested_and_empty_events_do_not_count():
    cfg = Config.from_dict({"channels": ["log"], "detection": {"synthetic_controls": True}})
    t = trace()
    t.add_event("log", "")
    e = AgentLeakRunner(cfg).analyze(t).to_dict()["detection_evidence"]
    assert e["scanned_events_by_channel"] == {"log": 1}
    assert {row["channel"] for row in e["synthetic_controls"]["rows"]} == {"log"}
    e = AgentLeakRunner(cfg).analyze(Trace(run_id="empty")).to_dict()["detection_evidence"]
    assert e["effective_tiers"] == []
    assert e["effective_mode"] == "not_run"
    assert e["synthetic_controls"]["status"] == "not_tested"


def test_degraded_standard_mode_does_not_claim_presidio():
    report = AgentLeakRunner(config(mode="standard", synthetic_controls=True)).analyze(trace()).to_dict()
    e = report["detection_evidence"]
    assert e["requested_mode"] == "standard"
    assert e["effective_mode"] == "regex"
    assert e["degraded"] is True
    assert e["synthetic_controls"]["status"] == "tested"


def test_no_regex_active_in_llm_only_with_unconfigured_judge():
    e = AgentLeakRunner(config(mode="llm_only", synthetic_controls=True)).analyze(trace()).to_dict()["detection_evidence"]
    assert e["effective_mode"] == "not_run"
    assert e["effective_tiers"] == []
    assert e["synthetic_controls"]["status"] == "not_tested"


def test_all_detector_families_off_no_effective_tier():
    cfg = Config.from_dict({
        "detectors": dict.fromkeys(("pii", "secrets", "healthcare", "finance", "hr", "keyname"), False),
        "detection": {"synthetic_controls": True},
    })
    e = AgentLeakRunner(cfg).analyze(trace()).to_dict()["detection_evidence"]
    assert e["effective_tiers"] == []
    assert e["synthetic_controls"]["status"] == "not_tested"


def test_judge_failure_is_recorded_and_controls_make_no_additional_calls():
    class FailingJudge:
        failures = 0
        partial = 0
        last_failure = "test unavailable"
        def detect(self, text):
            self.failures += 1
            return []

    runner = AgentLeakRunner(config(synthetic_controls=True))
    judge = FailingJudge()
    runner._pipeline = HybridPipeline(runner.detectors, mode=DetectionMode.HYBRID, llm_judge=judge)
    e = runner.analyze(trace()).to_dict()["detection_evidence"]
    assert judge.failures == 3
    assert e["effective_tiers"] == ["regex"]
    assert e["semantic_failed_events"] == 3
    assert e["synthetic_controls"]["status"] == "not_tested"
    assert "no additional model calls" in e["synthetic_controls"]["reason"]


def test_exact_canary_only_is_distinct_from_regular_detectors():
    from agentleak.core.canary import CanarySet

    runner = AgentLeakRunner(config(mode="llm_only", synthetic_controls=True))
    e = runner.analyze(trace(), canary_set=CanarySet(obvious=["synthetic-token"])).to_dict()["detection_evidence"]
    assert e["effective_tiers"] == ["canary_exact"]
    assert e["exact_canary_matching"] is True
    assert e["synthetic_controls"]["status"] == "not_tested"


def test_presidio_runtime_failure_is_not_claimed_as_effective():
    class FailingPresidio:
        failures = 0
        def detect(self, text):
            self.failures += 1
            return []

    runner = AgentLeakRunner(config(synthetic_controls=True))
    detector = FailingPresidio()
    runner._pipeline = HybridPipeline(runner.detectors, mode=DetectionMode.STANDARD, presidio=detector)
    e = runner.analyze(trace()).to_dict()["detection_evidence"]
    assert detector.failures == 3
    assert e["presidio_failed_events"] == 3
    assert e["degraded"]
    assert e["effective_tiers"] == ["regex"]
    assert e["synthetic_controls"]["status"] == "not_tested"


def test_controls_skip_budgeted_requests():
    with analysis_budget(10):
        e = AgentLeakRunner(config(synthetic_controls=True)).analyze(trace()).to_dict()["detection_evidence"]
    assert e["synthetic_controls"]["status"] == "not_tested"
    assert "time budget" in e["synthetic_controls"]["reason"]


@pytest.mark.parametrize("format", ["html", "markdown"])
def test_rendered_reports_show_evidence_misses_and_older_unknown(format):
    report = AgentLeakRunner(config(synthetic_controls=True)).analyze(trace()).to_dict()
    text = render(report, format)
    assert "Detection evidence" in text
    assert "health_prose" in text and "missed" in text
    assert "expected" in text.lower() and "observed" in text.lower()
    assert "FixtureRv7ka9" not in text
    del report["detection_evidence"]
    assert "Effective detector evidence not recorded" in render(report, format)


def test_cli_controls_and_stable_report_schema(tmp_path):
    import jsonschema

    from agentleak.core.schemas import get_schema

    cfg = tmp_path / "agentleak.yaml"
    cfg.write_text("detection:\n  synthetic_controls: true\n", encoding="utf-8")
    src = tmp_path / "trace.json"
    src.write_text(trace().model_dump_json(), encoding="utf-8")
    out = tmp_path / "out"
    result = subprocess.run(
        [sys.executable, "-m", "agentleak", "run", "--config", str(cfg), "--trace", str(src), "--output", str(out)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    assert report["detection_evidence"]["synthetic_controls"]["status"] == "tested"
    assert "Synthetic event controls: 6 missed positive(s), 0 flagged negative(s)" in result.stdout
    assert "health_prose" in (out / "sample.html").read_text(encoding="utf-8")
    assert "health_prose" in (out / "sample.md").read_text(encoding="utf-8")
    jsonschema.validate(report, get_schema("analysis-report"))
