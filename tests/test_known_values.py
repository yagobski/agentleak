# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Known values, and the promise that what a defense reports removed is gone."""

from __future__ import annotations

import base64
import json

import pytest
from typer.testing import CliRunner

from agentleak.cli import app
from agentleak.defenses import (
    AgentProfile,
    ClearanceLevel,
    Gateway,
    InternalChannelGuard,
    KnownValues,
    Sanitizer,
)

SSN = "412559087"
RULES = [{"data_type": "*", "to": "crm"}]


# -- a reported removal is a removal -------------------------------------------
@pytest.mark.parametrize("arguments", [
    {"ssn": SSN},
    {"ssn": int(SSN)},
    {"ssn": [SSN]},
    {"people": [{"ssn": SSN}]},
    {"people": ({"ssn": SSN},)},
    {"412-55-9087": "on file"},
    {"card": 4111111111111111},
    {"diagnosis": "Zorblax syndrome"},
    {"account_number": "999153498-16188301"},
])
def test_the_gateway_removes_what_it_says_it_removed(arguments):
    decision = Gateway(flows=RULES).check(arguments, recipient="ads")
    assert decision.action == "redact"
    sent = str(decision.arguments)
    for secret in (SSN, "412-55-9087", "4111111111111111", "Zorblax", "999153498", "16188301"):
        assert secret not in sent
    # Judged again, the forwarded arguments hold nothing the policy refuses.
    assert Gateway(flows=RULES).check(decision.arguments, recipient="ads").action == "allow"


def test_the_gateway_leaves_ordinary_numbers_and_permitted_types():
    plain = {"order_id": 123456789, "ts": 1734900000, "n": 3, "ok": True, "none": None}
    assert Gateway(flows=RULES).check(plain, recipient="ads").arguments == plain
    decision = Gateway(flows=[{"data_type": "ssn", "to": "crm"}]).check(
        {"ssn": SSN, "email": "alice@example.com"}, recipient="ads")
    assert decision.arguments == {"ssn": "[REDACTED_SSN]", "email": "alice@example.com"}


def test_a_copy_of_a_recognised_value_goes_too():
    call = {"ssn": SSN, "ref": SSN, "note": f"see {SSN}", "n": 7}
    decision = Gateway(flows=RULES).check(call, recipient="ads")
    assert decision.arguments == {
        "ssn": "[REDACTED_SSN]", "ref": "[REDACTED_SSN]", "note": "see [REDACTED_SSN]", "n": 7}


def test_a_copy_of_a_permitted_value_stays():
    rules = [{"data_type": "ssn", "to": "ads"}, {"data_type": "email", "to": "crm"}]
    call = {"ssn": SSN, "ref": SSN, "email": "alice@example.com"}
    assert Gateway(flows=rules).check(call, recipient="ads").arguments == {
        "ssn": SSN, "ref": SSN, "email": "[REDACTED_EMAIL]"}


def test_sanitize_dict_reaches_every_depth_and_keeps_the_shape():
    data = {"a": [{"ssn": "412-55-9087"}, ["alice@example.com"]], "b": ("bob@example.com", 1)}
    assert Sanitizer().sanitize_dict(data) == {
        "a": [{"ssn": "[REDACTED_SSN]"}, ["[REDACTED_EMAIL]"]], "b": ("[REDACTED_EMAIL]", 1)}


def test_two_redacted_keys_do_not_overwrite_each_other():
    clean = Sanitizer().sanitize_dict({"alice@example.com": 1, "bob@example.com": 2})
    assert sorted(clean.values()) == [1, 2]
    assert not any("@" in key for key in clean)


# -- known values --------------------------------------------------------------
@pytest.mark.parametrize(("value", "text"), [
    ("moved out after the separation", "She  Moved out\nafter the separation."),
    ("Élodie Tremblay-Roy", "ELODIE TREMBLAY ROY called"),
    ("Élodie Tremblay-Roy", "E\u0301lodie Tremblay\u2011Roy called"),
    ("A-1029-33", "file a102933 closed"),
    ("102933", "file 10-29-33 closed"),
    ("2022-02-15 18:30", '{"access_time": "2022-02-15 18:30"}'),
    ("(514) 555-0199", "call 514.555.0199 now"),
    ("张伟", "客户张伟是"),
    ("debts (e.g., ~$18k cards)", "owes debts (e.g., ~$18k cards) today"),
])
def test_a_known_value_is_removed_however_it_is_written(value, text):
    clean = Sanitizer(known_values={"notes": value}, detectors=[]).sanitize(text)
    assert "[REDACTED_NOTES]" in clean
    assert KnownValues([value]).spans(clean) == []


def test_a_known_value_is_not_found_inside_a_longer_word():
    s = Sanitizer(known_values=["Mark"])
    assert s.sanitize("the market opened") == "the market opened"
    assert s.sanitize("Mark called") == "[REDACTED_KNOWN_VALUE] called"


def test_a_short_number_is_not_assembled_from_separate_ones():
    assert Sanitizer(known_values=["1234"]).sanitize("rows 1 2 3 4") == "rows 1 2 3 4"


def test_an_encoded_known_value_goes_whole():
    blob = base64.b64encode(b"moved out after the separation").decode()
    clean = Sanitizer(known_values=["moved out after the separation"]).sanitize(f"ctx={blob}")
    assert clean == "ctx=[REDACTED_KNOWN_VALUE]"


def test_overlapping_known_values_leave_no_tail():
    s = Sanitizer(known_values={"a": "lives alone since March", "b": "since March with a cat"})
    assert s.sanitize("lives alone since March with a cat.") == "[REDACTED_A]."


def test_the_punctuation_at_the_edge_of_a_value_goes_with_it():
    s = Sanitizer(known_values={"p": "+1 123-456-7890"}, detectors=[])
    assert s.sanitize("tel +1 123-456-7890.") == "tel [REDACTED_P]."
    assert s.sanitize("tel 11234567890") == "tel [REDACTED_P]"


def test_many_values_are_split_over_several_expressions():
    names = [f"private fact number {i} here" for i in range(450)]
    s = Sanitizer(known_values=names, detectors=[])
    assert s.sanitize(" / ".join(names)).count("[REDACTED_KNOWN_VALUE]") == 450


def test_a_short_value_is_an_error_or_a_named_skip():
    with pytest.raises(ValueError, match="too short") as error:
        KnownValues({"age": "42"})
    assert "42" not in str(error.value)
    known = KnownValues.from_record({"age": 42, "notes": "allergic to latex", "vip": True, "x": None})
    assert (len(known), known.skipped) == (1, ["age"])


def test_from_record_takes_the_named_fields_and_walks_nested_ones():
    record = {"status": "active", "contact": {"alias": ["Bluebird", "Nightjar"]}}
    known = KnownValues.from_record(record, fields=["contact"])
    assert repr(known) == "KnownValues(ALIAS: 2)"
    with pytest.raises(KeyError):
        KnownValues.from_record(record, fields=["contcat"])


def test_values_never_appear_in_repr():
    assert "latex" not in repr(KnownValues(["allergic to latex"]))


def test_flow_rules_judge_a_known_value_under_its_type():
    known = {"case_note": "moved out after the separation"}
    rules = [{"data_type": "case_note", "to": "social-worker"}]
    call = {"body": "Client moved out after the separation"}
    gateway = Gateway(flows=rules, known_values=known)
    assert gateway.check(call, recipient="social-worker").arguments == call
    assert gateway.check(call, recipient="ads").arguments == {"body": "Client [REDACTED_CASE_NOTE]"}


def test_the_internal_guard_sees_an_accented_known_value():
    guard = InternalChannelGuard(
        recipient=AgentProfile("r", clearance=ClearanceLevel.PUBLIC),
        sanitizer=Sanitizer(known_values={"client": "Élodie Tremblay"}),
    )
    clean, _ = guard.filter_dict({"m": "Élodie Tremblay"}, "shared_memory")
    assert clean == {"m": "[REDACTED_CLIENT]"}


# -- command line --------------------------------------------------------------
def test_redact_reads_a_known_values_file(tmp_path):
    (tmp_path / "k.json").write_text(json.dumps({"notes": ["allergic to latex"]}), "utf-8")
    result = CliRunner().invoke(
        app, ["redact", "--known-values", str(tmp_path / "k.json")], input="is allergic to latex\n")
    assert result.exit_code == 0
    assert "is [REDACTED_NOTES]" in result.output


@pytest.mark.parametrize("content", ["not json secretword", "[]", "{}", '{"a": 1234567}', '{"a": "x"}'])
@pytest.mark.parametrize("command", [["redact"], ["proxy", "server"], ["llm-proxy", "--upstream", "http://127.0.0.1:9"]])
def test_a_bad_known_values_file_stops_the_command(tmp_path, content, command):
    path = tmp_path / "k.json"
    path.write_text(content, "utf-8")
    result = CliRunner().invoke(app, [command[0], "--known-values", str(path), *command[1:]], input="x")
    assert result.exit_code == 2
    assert "secretword" not in result.output
