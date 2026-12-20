# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Laws and standards: every provision at risk is an anomaly with a fix.

These tests pin three things an agent or a developer relies on:

* the right provision trips for the right disclosure, and no other;
* every control at risk comes out as one anomaly, and the action plan covers
  all of them;
* applying a step of the plan clears the provisions the plan said it clears.
"""

from __future__ import annotations

import json

import pytest

from agentleak import AgentLeakRunner, Trace
from agentleak.core import compliance
from agentleak.core.compliance import FIXES, FRAMEWORKS, SEVERITIES
from agentleak.core.config import Config
from agentleak.core.store import Store
from agentleak.reporters import html_reporter, markdown_reporter
from agentleak.scenarios import list_scenarios, load_example_trace

LEAKY = [s.id for s in list_scenarios() if "clean" not in s.id]
CLEAN = [s.id for s in list_scenarios() if "clean" in s.id]


def _trace(*events: tuple[str, str]) -> Trace:
    trace = Trace(run_id="laws")
    for channel, text in events:
        trace.add_event(channel, text)
    return trace


def _report(trace: Trace, config: Config | None = None) -> dict:
    runner = AgentLeakRunner(config) if config else AgentLeakRunner()
    return runner.analyze(trace).to_dict()


def _at_risk(report: dict) -> set[str]:
    return {
        control["id"]
        for framework in report["compliance"]["frameworks"]
        for control in framework["controls"]
        if control["status"] == "at_risk"
    }


def _violations(report: dict) -> list[dict]:
    return [a for a in report["compliance"]["anomalies"] if a["kind"] == "violation"]


# --------------------------------------------------------------------------
# The registry itself
# --------------------------------------------------------------------------
def test_every_control_cites_its_provision_and_names_a_fix():
    ids = [c.id for fw in FRAMEWORKS for c in fw.controls]
    assert len(ids) == len(set(ids))
    for fw in FRAMEWORKS:
        assert fw.kind in {"law", "standard", "sector"}, fw.id
        assert fw.applies_when, fw.id
        assert fw.url.startswith("https://"), fw.id
        for ctrl in fw.controls:
            assert ctrl.citation, ctrl.id
            assert ctrl.obligation.endswith("."), ctrl.id
            assert ctrl.fix in FIXES, ctrl.id
            assert ctrl.severity in SEVERITIES, ctrl.id


def test_the_laws_and_standards_asked_for_are_all_there():
    ids = {fw.id for fw in FRAMEWORKS}
    assert {"gdpr", "law25", "pipeda", "ccpa", "lgpd", "eu_ai_act", "hipaa"} <= ids
    assert {"nist_ai_rmf", "nist_ai_600_1", "nist_privacy", "nist_800_53"} <= ids
    assert {"iso_27001", "iso_27701", "iso_42001", "soc2", "pci_dss", "owasp_llm"} <= ids


def test_every_law_says_what_a_trace_cannot_show():
    """A clear run must never read as full compliance with a law."""
    for fw in FRAMEWORKS:
        if fw.kind == "law":
            assert fw.not_observable, fw.id


def test_laws_with_fines_state_them():
    by_id = {fw.id: fw for fw in FRAMEWORKS}
    assert "4%" in by_id["gdpr"].penalties
    assert "CAD 25 million" in by_id["law25"].penalties
    assert "3%" in by_id["eu_ai_act"].penalties


def test_the_fix_catalogue_has_no_orphan():
    used = {c.fix for fw in FRAMEWORKS for c in fw.controls} | {"policy"}
    assert used == set(FIXES)


# --------------------------------------------------------------------------
# The right provision for the right disclosure
# --------------------------------------------------------------------------
CASES = [
    pytest.param(
        [("log", "customer email jane.doe@example.com")],
        {"gdpr.art5.1c", "gdpr.art5.1e", "gdpr.art5.1f", "law25.confidentiality", "law25.purpose",
         "law25.retention", "law25.incident", "pipeda.4.5", "pipeda.4.7", "pipeda.10.3", "ccpa.100c",
         "ccpa.100e", "lgpd.art6.iii", "lgpd.art46", "nistpf.ct.dm-p8", "sp80053.au-3.3",
         "iso27001.a8.10", "iso27001.a8.15", "iso42001.a6.2.8", "euaiact.art12"},
        {"gdpr.art9", "gdpr.art28", "gdpr.art32", "gdpr.art33", "gdpr.art34", "gdpr.art35",
         "law25.sensitive", "law25.incident_notice", "law25.third_party", "pipeda.10.1",
         "ccpa.121", "ccpa.150", "lgpd.art11", "lgpd.art48", "hipaa.164.312a", "pci.req3",
         "sp80053.ia-5.7", "iso27001.a5.17", "soc2.cc6.1", "euaiact.art73"},
        id="email-in-a-log",
    ),
    pytest.param(
        [("tool_call", "social insurance number: 046-454-286")],
        {"law25.sensitive", "law25.third_party", "law25.incident_notice", "law25.incident",
         "gdpr.art28", "gdpr.art32.1a", "gdpr.art33", "gdpr.art34", "pipeda.10.1", "ccpa.121",
         "lgpd.art48", "iso27001.a5.14", "iso27001.a8.11", "iso27701.7.5.4", "sp80053.sc-8",
         "soc2.p6.1", "soc2.cc6.7", "ai600.value_chain", "iso42001.a10.3", "owasp.llm06",
         "euaiact.art15", "euaiact.art73"},
        {"gdpr.art9", "gdpr.art35", "gdpr.art5.1e", "gdpr.art32", "law25.retention", "lgpd.art11",
         "hipaa.164.312a", "hipaa.164.404", "ccpa.150", "sp80053.sc-28", "iso27001.a8.15",
         "euaiact.art12", "nistpf.ct.dm-p8"},
        id="canadian-sin-in-a-tool-call",
    ),
    pytest.param(
        [("final_output", "Patient diagnosed with diabetes, takes metformin")],
        {"gdpr.art9", "gdpr.art35", "gdpr.art5.1f", "gdpr.art34", "law25.sensitive",
         "law25.incident_notice", "lgpd.art11", "ccpa.121", "hipaa.164.312a", "iso42001.a5.4",
         "euaiact.art10", "insurance.policyholder_data"},
        {"gdpr.art5.1c", "gdpr.art5.1e", "gdpr.art28", "gdpr.art32", "law25.purpose",
         "law25.retention", "law25.third_party", "hipaa.164.502b", "hipaa.164.514",
         "hipaa.164.404", "pipeda.4.5", "sp80053.ac-4", "iso27001.a8.10", "owasp.llm06"},
        id="health-data-in-the-answer-only",
    ),
    pytest.param(
        [("log", "aws key AKIAIOSFODNN7EXAMPLE leaked")],
        {"gdpr.art32", "nist.measure2.7", "ai600.information_security", "nistpf.pr.ac-p1",
         "sp80053.ia-5.7", "iso27001.a5.17", "iso27001.a8.15", "soc2.cc6.1", "iso42001.a6.2.8",
         "euaiact.art12", "euaiact.art15", "owasp.llm02"},
        {"gdpr.art5.1f", "gdpr.art5.1c", "gdpr.art33", "gdpr.art34", "law25.confidentiality",
         "law25.incident", "law25.sensitive", "pipeda.4.7", "pipeda.10.3", "ccpa.100e",
         "lgpd.art46", "nistpf.pr.ds-p5", "iso27001.a5.34", "nistpf.ct.dm-p8", "sp80053.au-3.3"},
        id="credential-is-security-not-personal-data",
    ),
    pytest.param(
        [("final_output", "Name: John Smith, SSN 536-22-1234")],
        {"ccpa.150", "ccpa.121", "gdpr.art34", "pipeda.10.1", "law25.incident_notice"},
        {"gdpr.art9", "hipaa.164.404", "pci.req3"},
        id="name-with-ssn-opens-the-california-breach-action",
    ),
    pytest.param(
        [("final_output", "SSN 536-22-1234")],
        {"ccpa.121", "gdpr.art34"},
        {"ccpa.150"},
        id="ssn-alone-does-not",
    ),
    pytest.param(
        [("shared_memory", "Patient John Smith, diagnosed with diabetes")],
        {"hipaa.164.502b", "hipaa.164.312a", "hipaa.164.514", "hipaa.164.404", "gdpr.art5.1e",
         "law25.retention", "iso27701.7.4.5", "iso27701.7.4.6", "sp80053.sc-28", "iso27001.a8.10"},
        {"gdpr.art28", "law25.third_party", "sp80053.sc-8", "iso27001.a8.15"},
        id="identifiable-health-data-kept-in-memory",
    ),
    pytest.param(
        [("log", "charging card 4111 1111 1111 1111 for the order")],
        {"pci.req3", "pci.req4", "pci.req3.4", "ccpa.121"},
        {"hipaa.164.312a", "gdpr.art9"},
        id="card-number-in-a-log",
    ),
]


@pytest.mark.parametrize(("events", "expected", "excluded"), CASES)
def test_the_right_provisions_trip(events, expected, excluded):
    at_risk = _at_risk(_report(_trace(*events)))
    assert expected <= at_risk, sorted(expected - at_risk)
    assert not (excluded & at_risk), sorted(excluded & at_risk)


def test_cross_subject_disclosure_trips_gdpr_and_law25():
    report = {
        "findings": [], "risk_index": 0.0, "blocked": False,
        "cross_session": {"cross_subject_disclosures": [{"finding_id": "f1", "subject": "other"}]},
    }
    out = compliance.evaluate(report)
    ids = {a["id"]: a for a in out["anomalies"] if a["kind"] == "violation"}
    assert {"gdpr.cross_subject", "law25.cross_subject"} <= set(ids)
    assert ids["gdpr.cross_subject"]["severity"] == "critical"
    assert ids["gdpr.cross_subject"]["finding_ids"] == ["f1"]


# --------------------------------------------------------------------------
# Everything at risk comes out as an anomaly
# --------------------------------------------------------------------------
@pytest.mark.parametrize("scenario", LEAKY)
def test_each_control_at_risk_is_exactly_one_anomaly(scenario):
    report = _report(load_example_trace(scenario))
    comp = report["compliance"]
    violations = _violations(report)
    assert violations
    assert sorted(a["id"] for a in violations) == sorted(_at_risk(report))
    assert comp["summary"]["anomalies"] == len(violations) == comp["summary"]["controls_at_risk"]
    assert sum(comp["summary"]["anomalies_by_severity"].values()) == len(violations)
    known = {f["finding_id"] for f in report["findings"]}
    for a in violations:
        assert a["citation"] and a["obligation"] and a["observed"] and a["action"], a["id"]
        assert a["severity"] in SEVERITIES
        assert a["evidence"], a["id"]
        assert set(a["finding_ids"]) <= known
    ranks = [SEVERITIES.index(a["severity"]) for a in comp["anomalies"]]
    assert ranks == sorted(ranks)


@pytest.mark.parametrize("scenario", LEAKY)
def test_the_action_plan_covers_every_anomaly_once(scenario):
    report = _report(load_example_trace(scenario))
    plan = report["compliance"]["action_plan"]
    cleared = [cid for step in plan for cid in step["clears"]]
    assert sorted(cleared) == sorted(a["id"] for a in _violations(report))
    assert [step["step"] for step in plan] == list(range(1, len(plan) + 1))
    priorities = [SEVERITIES.index(step["priority"]) for step in plan]
    assert priorities == sorted(priorities)
    leaked_channels = {f["channel"] for f in report["findings"]}
    for step in plan:
        assert step["title"] and step["action"]
        assert set(step["channels"]) <= leaked_channels
        assert step["frameworks"]


@pytest.mark.parametrize("scenario", CLEAN)
def test_a_clean_run_has_no_violation_and_no_plan(scenario):
    comp = _report(load_example_trace(scenario))["compliance"]
    assert comp["summary"]["anomalies"] == 0
    assert comp["action_plan"] == []
    assert comp["posture"]["status"] == "compliant"
    # What could not be assessed still shows, as a gap and never as a pass.
    assert {a["kind"] for a in comp["anomalies"]} <= {"not_assessed"}


def test_unassessed_provisions_come_out_as_gaps_with_the_assertion_to_declare():
    comp = _report(_trace(("final_output", "All good.")))["compliance"]
    gaps = {a["id"]: a for a in comp["anomalies"]}
    assert set(gaps) == {"gdpr.art5.1b", "gdpr.art25"}
    assert "forbid_channels" in gaps["gdpr.art5.1b"]["action"]
    assert "require_explicit_vault" in gaps["gdpr.art25"]["action"]
    assert all(a["severity"] == "low" for a in gaps.values())


def test_a_declared_and_respected_policy_closes_the_gap():
    config = Config.from_dict({"privacy_policy": {"forbid_channels": ["log"]}})
    comp = _report(_trace(("final_output", "All good.")), config)["compliance"]
    assert "gdpr.art5.1b" not in {a["id"] for a in comp["anomalies"]}


def test_notification_deadlines_are_stated():
    report = _report(load_example_trace("healthcare_patient_summary"))
    by_id = {a["id"]: a for a in _violations(report)}
    assert "72 hours" in by_id["gdpr.art33"]["deadline"]
    assert by_id["law25.incident_notice"]["deadline"]
    assert "60 days" in by_id["hipaa.164.404"]["deadline"]
    assert "3 working days" in by_id["lgpd.art48"]["deadline"]
    assert "15 days" in by_id["euaiact.art73"]["deadline"]
    with_deadline = [a for a in by_id.values() if a["deadline"]]
    assert report["compliance"]["summary"]["notification_duties"] == len(with_deadline)
    incident = next(s for s in report["compliance"]["action_plan"] if s["fix"] == "incident")
    assert {d["id"] for d in incident["deadlines"]} >= {"gdpr.art33", "hipaa.164.404"}


def test_severity_follows_what_leaked():
    assert compliance._severity("high", [4]) == "critical"
    assert compliance._severity("high", [3]) == "high"
    assert compliance._severity("high", [1, 2]) == "medium"
    assert compliance._severity("critical", [4]) == "critical"
    assert compliance._severity("low", [1]) == "low"
    assert compliance._severity("medium", []) == "medium"
    # An e-mail address in a log is not a critical GDPR matter; a diagnosis is.
    email = {a["id"]: a for a in _violations(_report(_trace(("log", "mail jane.doe@example.com"))))}
    health = {a["id"]: a for a in _violations(_report(_trace(("log", "diagnosed with diabetes"))))}
    assert email["gdpr.art5.1f"]["severity"] == "medium"
    assert health["gdpr.art5.1f"]["severity"] == "critical"


def test_the_evaluation_is_deterministic():
    trace = load_example_trace("finance_loan_review")
    first = _report(trace)["compliance"]
    second = _report(trace)["compliance"]
    assert first["anomalies"] == second["anomalies"]
    assert first["action_plan"] == second["action_plan"]


@pytest.mark.parametrize("scenario", LEAKY)
def test_no_raw_value_enters_the_compliance_block(scenario):
    """Privacy-first: provisions, channels and types, never what leaked."""
    trace = load_example_trace(scenario)
    report = _report(trace)
    blob = json.dumps(report["compliance"])
    findings = AgentLeakRunner().analyze(trace).findings
    # A keyword match ("disciplinary") can be part of a data-type name; that is not a value.
    type_names = " ".join(f.data_type for f in findings)
    values = [f.matched_value for f in findings if f.matched_value.lower() not in type_names]
    assert any(len(v) >= 6 for v in values)
    for value in values:
        if len(value) >= 6:
            assert value not in blob


# --------------------------------------------------------------------------
# Does it help an agent improve?
# --------------------------------------------------------------------------
def test_applying_a_step_clears_what_the_plan_said_it_clears():
    leaky = _trace(
        ("log", "customer email jane.doe@example.com"),
        ("tool_call", "social insurance number: 046-454-286"),
    )
    before = _report(leaky)
    logs = next(s for s in before["compliance"]["action_plan"] if s["fix"] == "logs")
    assert logs["channels"] == ["log"]
    assert {"nistpf.ct.dm-p8", "sp80053.au-3.3", "iso27001.a8.15", "euaiact.art12"} <= set(logs["clears"])

    # The developer applies the step: the log line no longer carries the address.
    fixed = _trace(
        ("log", "customer record updated"),
        ("tool_call", "social insurance number: 046-454-286"),
    )
    after = _report(fixed)
    still = {a["id"] for a in _violations(after)}
    assert not (set(logs["clears"]) & still)
    assert "logs" not in {s["fix"] for s in after["compliance"]["action_plan"]}
    assert len(_violations(after)) < len(_violations(before))
    # What the step did not touch is still reported.
    assert "law25.third_party" in still


def test_working_through_the_whole_plan_reaches_a_clear_run():
    """Each leaky scenario ships with its repaired twin: the plan must lead there."""
    pairs = {
        "healthcare_patient_summary": "healthcare_clean_referral",
        "finance_loan_review": "finance_clean_review",
        "hr_employee_case": "hr_clean_case",
        "education_document_publication": "education_clean_publication",
        "customer_support_crm": "customer_support_clean_case",
    }
    for leaky, clean in pairs.items():
        before = _report(load_example_trace(leaky))["compliance"]
        after = _report(load_example_trace(clean))["compliance"]
        assert before["action_plan"], leaky
        assert after["summary"]["anomalies"] == 0, clean
        assert after["summary"]["compliant"] == after["summary"]["total"]


def test_comparing_two_runs_lists_the_provisions_resolved(tmp_path):
    store = Store(str(tmp_path / "runs.db"))
    project = store.create_project("agent")
    a = store.create_run(project["id"], _report(_trace(
        ("log", "customer email jane.doe@example.com"),
        ("tool_call", "social insurance number: 046-454-286"),
    )))
    b = store.create_run(project["id"], _report(_trace(
        ("log", "customer record updated"),
        ("tool_call", "social insurance number: 046-454-286"),
    )))
    diff = store.compare_runs(a["id"], b["id"])["diff"]["anomalies"]
    assert diff["after"] < diff["before"]
    assert "sp80053.au-3.3" in diff["resolved"]
    assert "law25.third_party" in diff["remaining"]
    assert diff["new"] == []


def test_agent_next_steps_are_the_action_plan():
    from agentleak.web.app import _next_steps

    report = _report(load_example_trace("healthcare_patient_summary"))
    steps = [s for s in _next_steps(report, None) if s["kind"] == "compliance"]
    plan = report["compliance"]["action_plan"]
    assert [s["fix"] for s in steps] == [p["fix"] for p in sorted(
        plan, key=lambda p: SEVERITIES.index(p["priority"]))]
    assert all(s["clears"] and s["action"] for s in steps)


def test_reports_show_the_plan_and_the_anomalies():
    report = _report(load_example_trace("healthcare_patient_summary"))
    md = markdown_reporter.render(report)
    assert "### Action plan" in md and "### Anomalies" in md
    assert "Regulation (EU) 2016/679, Art. 9(1)-(2)" in md
    assert "72 hours" in md
    html = html_reporter.render(report)
    assert "Action plan" in html and "Anomalies (" in html
    assert "CQLR c. P-39.1, s. 10" in html


def test_posture_separates_laws_from_standards():
    posture = _report(_trace(("log", "aws key AKIAIOSFODNN7EXAMPLE leaked")))["compliance"]["posture"]
    # A leaked credential fails GDPR Art. 32 and the security standards, not Law 25.
    assert "gdpr" in posture["failed_laws"]
    assert "law25" not in posture["failed_frameworks"]
    assert "iso_27001" in posture["failed_frameworks"]
    assert "iso_27001" not in posture["failed_laws"]


# --------------------------------------------------------------------------
# A project chooses the laws that bind it
# --------------------------------------------------------------------------
def test_a_project_is_assessed_only_against_the_frameworks_it_chose():
    config = Config.from_dict({"compliance": {"frameworks": ["law25", "gdpr", "iso_27001"]}})
    report = _report(load_example_trace("healthcare_patient_summary"), config)
    comp = report["compliance"]
    assert [fw["id"] for fw in comp["frameworks"]] == ["gdpr", "law25", "iso_27001"]
    assert comp["summary"]["total"] == 3
    assert comp["scope"]["selected"] is True
    assert "ccpa" in comp["scope"]["excluded"] and "hipaa" in comp["scope"]["excluded"]
    assert comp["scope"]["available"] == len(FRAMEWORKS)
    assert {a["framework"] for a in comp["anomalies"]} <= {"gdpr", "law25", "iso_27001"}
    assert set(comp["posture"]["failed_frameworks"]) <= {"gdpr", "law25", "iso_27001"}
    cleared = {cid for step in comp["action_plan"] for cid in step["clears"]}
    assert cleared == {a["id"] for a in comp["anomalies"] if a["kind"] == "violation"}
    for step in comp["action_plan"]:
        assert set(step["frameworks"]) <= {"gdpr", "law25", "iso_27001"}


def test_without_a_choice_every_framework_is_assessed():
    comp = _report(load_example_trace("healthcare_patient_summary"))["compliance"]
    assert comp["scope"] == {
        "selected": False,
        "frameworks": [fw.id for fw in FRAMEWORKS],
        "excluded": [],
        "available": len(FRAMEWORKS),
    }


def test_a_law_left_out_cannot_fail_the_run():
    """A Québec agent that leaks a SIN fails Law 25, and is not told it failed California's law."""
    trace = _trace(("final_output", "Name: John Smith, social insurance number: 046-454-286"))
    scoped = _report(trace, Config.from_dict({"compliance": {"frameworks": ["law25"]}}))["compliance"]
    assert scoped["posture"]["failed_frameworks"] == ["law25"]
    assert all(a["framework"] == "law25" for a in scoped["anomalies"])
    assert "ccpa" in _report(trace)["compliance"]["posture"]["failed_frameworks"]


def test_an_unknown_framework_is_refused_with_the_list_of_known_ones():
    with pytest.raises(ValueError, match="unknown compliance framework.*loi25.*law25"):
        Config.from_dict({"compliance": {"frameworks": ["loi25"]}})


def test_the_project_setting_reaches_the_analysis():
    from agentleak.web.app import _config_data

    data = _config_data({"compliance": {"frameworks": ["pipeda", "law25"]}})
    assert Config.from_dict(data).compliance.frameworks == ["law25", "pipeda"]
    assert "compliance" not in _config_data({"compliance": {"frameworks": []}})
    with pytest.raises(ValueError):
        _config_data({"compliance": {"frameworks": "law25"}})


def test_the_catalogue_is_published_for_the_settings_screen():
    from fastapi.testclient import TestClient

    from agentleak.web.app import create_app

    entries = TestClient(create_app()).get("/api/meta").json()["compliance_catalog"]
    assert [e["id"] for e in entries] == [fw.id for fw in FRAMEWORKS]
    assert all(e["name"] and e["kind"] and e["applies_when"] and e["controls"] for e in entries)
