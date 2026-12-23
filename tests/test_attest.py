# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""`agentleak attest`: in-toto Statement v1 in a DSSE envelope, and its verification."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentleak import __version__
from agentleak.attest import (
    PAYLOAD_TYPE,
    PREDICATE_TYPE,
    STATEMENT_TYPE,
    AttestError,
    EnvelopeError,
    build_statement,
    canonical_json,
    check_statement,
    pae,
    sign,
    statement_bytes,
    verify,
)
from agentleak.attest.canonical import decimal_str, rfc3339
from agentleak.cli import app
from agentleak.core.runner import AgentLeakRunner
from agentleak.core.signing import generate_keypair, load_public_key
from agentleak.scenarios import load_example_trace

pytest.importorskip("cryptography")

SCENARIO = "healthcare_patient_summary"
runner = CliRunner()


@pytest.fixture()
def report_path(tmp_path: Path) -> Path:
    data = AgentLeakRunner().analyze(load_example_trace(SCENARIO)).to_dict()
    path = tmp_path / "report.json"
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    return path


@pytest.fixture()
def keys(tmp_path: Path) -> tuple[Path, Path]:
    return generate_keypair(tmp_path / "key.pem")


def _trace_file(tmp_path: Path) -> Path:
    path = tmp_path / "trace.json"
    path.write_text(json.dumps(load_example_trace(SCENARIO).to_dict(), default=str), encoding="utf-8")
    return path


# -- canonical form ---------------------------------------------------------

def test_canonical_json_is_sorted_compact_utf8_and_refuses_floats():
    assert canonical_json({"b": 1, "a": ["é", True, None]}) == '{"a":["é",true,null],"b":1}'.encode()
    with pytest.raises(TypeError, match="float"):
        canonical_json({"risk": 0.44})


def test_decimal_strings_and_timestamps():
    assert decimal_str(0.44) == "0.44"
    assert decimal_str(11.0) == "11"
    assert decimal_str(0) == "0"
    assert rfc3339("2026-12-23T00:03:19.284745+00:00") == "2026-12-23T00:03:19.284745Z"
    assert rfc3339("2026-12-22T19:00:00-05:00") == "2026-12-23T00:00:00Z"


def test_pae_matches_the_dsse_specification_example():
    # protocol.md, "Test Vectors": payload type http://example.com/HelloWorld, body "hello world".
    assert pae("http://example.com/HelloWorld", b"hello world") == (
        b"DSSEv1 29 http://example.com/HelloWorld 11 hello world"
    )


# -- the statement ----------------------------------------------------------

def test_statement_has_the_in_toto_v1_shape_and_the_run_facts(report_path: Path):
    statement = build_statement(report_path, threshold=80)
    assert statement["_type"] == STATEMENT_TYPE
    assert statement["predicateType"] == PREDICATE_TYPE
    report_sha = hashlib.sha256(report_path.read_bytes()).hexdigest()
    # Nothing names the tested artefact, so the report is the subject and the profile says so.
    assert statement["subject"] == [{
        "name": "report.json", "digest": {"sha256": report_sha}, "mediaType": "application/json",
    }]
    predicate = statement["predicate"]
    assert predicate["subjectProfile"] == "receipt"
    assert predicate["harness"]["name"] == "agentleak"
    assert predicate["harness"]["version"] == __version__
    assert predicate["detection"]["tiersRun"] == ["regex"]
    assert predicate["result"]["privacyScore"] == 56
    assert predicate["result"]["riskIndex"] == "0.44"
    assert predicate["result"]["verdict"] == "High risk"
    assert predicate["sampleSize"] == 7
    assert predicate["evidence"][0]["digest"] == {"sha256": report_sha}
    claims = {c["metric"]: c for c in predicate["claims"]}
    assert claims["privacy_score"] == {
        "metric": "privacy_score", "comparator": ">=", "threshold": "80", "value": "56", "passed": False,
    }
    assert claims["release_gate_blocked"]["passed"] is False
    assert predicate["passed"] is False
    channels = {c["channel"]: c for c in predicate["channels"]}
    assert channels["shared_memory"]["riskIndex"] == "0.36" and channels["shared_memory"]["leaked"]
    assert channels["final_output"]["leaked"] is False and channels["final_output"]["events"] == 1
    scope = predicate["frameworkScope"]
    assert len(scope["frameworks"]) == 24 and "gdpr" in scope["atRisk"]
    # The bundled fixture of the scenario is identified by digest and was analysed again.
    assert predicate["suite"]["scenarios"][0]["source"] == "bundled"
    assert len(predicate["suite"]["scenarios"][0]["digest"]["sha256"]) == 64
    assert predicate["reproduction"]["performed"] and predicate["reproduction"]["matched"]


def test_subject_is_the_tested_artefact_when_named(report_path: Path, tmp_path: Path):
    trace = _trace_file(tmp_path)
    agent = tmp_path / "agent.py"
    agent.write_text("print('agent')\n", encoding="utf-8")
    commit = "a" * 40
    statement = build_statement(report_path, trace=trace, commit=commit, files=[str(agent)])
    names = [s["name"] for s in statement["subject"]]
    assert names == ["git-commit", "agent.py", "trace.json"]
    assert statement["subject"][0]["digest"] == {"gitCommit": commit}
    assert statement["subject"][2]["digest"]["sha256"] == hashlib.sha256(trace.read_bytes()).hexdigest()
    assert statement["predicate"]["subjectProfile"] == "release_gate"
    assert statement["predicate"]["suite"]["scenarios"][0]["source"] == "trace"


def test_a_short_commit_id_is_refused(report_path: Path):
    with pytest.raises(AttestError, match="full git object id"):
        build_statement(report_path, commit="abc1234")


def test_statement_is_refused_when_the_trace_does_not_give_the_report(report_path: Path, tmp_path: Path):
    other = tmp_path / "other.json"
    other.write_text(
        json.dumps(load_example_trace("customer_support_clean_case").to_dict(), default=str), encoding="utf-8",
    )
    with pytest.raises(AttestError, match="does not obtain the report's result"):
        build_statement(report_path, trace=other)
    skipped = build_statement(report_path, trace=other, check_reproduction=False)
    assert skipped["predicate"]["reproduction"] == {"performed": False, "reason": "skipped by the caller"}


def test_a_json_file_that_is_not_a_report_is_refused(tmp_path: Path):
    path = tmp_path / "x.json"
    path.write_text('{"events": []}', encoding="utf-8")
    with pytest.raises(AttestError, match="not an AgentLeak report"):
        build_statement(path)


def test_output_is_deterministic(report_path: Path, keys: tuple[Path, Path]):
    first = sign(statement_bytes(build_statement(report_path)), keys[0])
    second = sign(statement_bytes(build_statement(report_path)), keys[0])
    assert canonical_json(first) == canonical_json(second)


# -- signing and verification ------------------------------------------------

def _signed(report_path: Path, key: Path, **kwargs) -> dict:
    return sign(statement_bytes(build_statement(report_path, **kwargs)), key)


def test_sign_then_verify_round_trip(report_path: Path, keys: tuple[Path, Path]):
    envelope = _signed(report_path, keys[0])
    assert envelope["payloadType"] == PAYLOAD_TYPE
    payload, keyid = verify(envelope, load_public_key(keys[1]))
    assert keyid == envelope["signatures"][0]["keyid"]
    result = check_statement(payload, artifacts=[str(report_path)])
    assert result["checked"][0]["matches"] == "subject:report.json"
    assert result["unchecked"] == []


def test_a_changed_payload_is_rejected(report_path: Path, keys: tuple[Path, Path]):
    envelope = _signed(report_path, keys[0])
    statement = json.loads(base64.b64decode(envelope["payload"]))
    statement["predicate"]["result"]["privacyScore"] = 100
    envelope["payload"] = base64.b64encode(canonical_json(statement)).decode()
    with pytest.raises(EnvelopeError, match="no signature"):
        verify(envelope, load_public_key(keys[1]))


def test_a_changed_payload_type_is_rejected(report_path: Path, keys: tuple[Path, Path]):
    envelope = _signed(report_path, keys[0])
    envelope["payloadType"] = "application/json"
    with pytest.raises(EnvelopeError):
        verify(envelope, load_public_key(keys[1]))


def test_another_key_is_rejected(report_path: Path, keys: tuple[Path, Path], tmp_path: Path):
    envelope = _signed(report_path, keys[0])
    _, other_public = generate_keypair(tmp_path / "other.pem")
    with pytest.raises(EnvelopeError, match="no signature"):
        verify(envelope, load_public_key(other_public))


def test_an_envelope_without_signature_is_rejected(report_path: Path, keys: tuple[Path, Path]):
    envelope = _signed(report_path, keys[0])
    envelope["signatures"] = []
    with pytest.raises(EnvelopeError, match="no signature"):
        verify(envelope, load_public_key(keys[1]))


def test_a_key_that_is_not_ed25519_is_refused(report_path: Path, tmp_path: Path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    path = tmp_path / "ec.pem"
    path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ))
    with pytest.raises(EnvelopeError, match="not an Ed25519"):
        sign(statement_bytes(build_statement(report_path)), path)
    result = runner.invoke(app, ["attest", str(report_path), "--sign-key", str(path)])
    assert result.exit_code == 2


def test_url_safe_base64_is_accepted(report_path: Path, keys: tuple[Path, Path]):
    envelope = _signed(report_path, keys[0])
    for field in ("payload",):
        envelope[field] = base64.urlsafe_b64encode(base64.b64decode(envelope[field])).decode().rstrip("=")
    signature = envelope["signatures"][0]
    signature["sig"] = base64.urlsafe_b64encode(base64.b64decode(signature["sig"])).decode()
    verify(envelope, load_public_key(keys[1]))


def test_a_changed_report_fails_the_digest_check(report_path: Path, keys: tuple[Path, Path]):
    payload, _ = verify(_signed(report_path, keys[0]), load_public_key(keys[1]))
    report_path.write_text(report_path.read_text(encoding="utf-8").replace('"High risk"', '"Pass"'),
                           encoding="utf-8")
    with pytest.raises(AttestError, match="matches no digest"):
        check_statement(payload, artifacts=[str(report_path)])


def test_commit_and_unchecked_digests_are_reported(report_path: Path, keys: tuple[Path, Path], tmp_path: Path):
    trace = _trace_file(tmp_path)
    payload, _ = verify(_signed(report_path, keys[0], trace=trace, commit="b" * 40),
                        load_public_key(keys[1]))
    result = check_statement(payload, artifacts=[str(trace)], commit="B" * 40)
    assert {"commit": "b" * 40, "matches": "subject:git-commit"} in result["checked"]
    assert result["unchecked"] == ["evidence:report.json"]
    with pytest.raises(AttestError, match="not a subject"):
        check_statement(payload, commit="c" * 40)


def test_a_statement_whose_verdict_contradicts_its_claims_is_refused(report_path: Path):
    statement = build_statement(report_path)
    statement["predicate"]["passed"] = True
    with pytest.raises(AttestError, match="contradicts the claims"):
        check_statement(canonical_json(statement))
    statement = build_statement(report_path, threshold=10)
    statement["predicate"]["claims"][1]["passed"] = False
    with pytest.raises(AttestError, match="contradicts its value"):
        check_statement(canonical_json(statement))


def test_another_predicate_type_is_refused(report_path: Path):
    statement = build_statement(report_path)
    statement["predicateType"] = "https://slsa.dev/provenance/v1"
    with pytest.raises(AttestError, match="unsupported predicateType"):
        check_statement(canonical_json(statement))


# -- command line ------------------------------------------------------------

def test_cli_signs_and_verifies(report_path: Path, keys: tuple[Path, Path]):
    signed = runner.invoke(app, ["attest", str(report_path), "--sign-key", str(keys[0])])
    assert signed.exit_code == 0, signed.output
    envelope = report_path.with_name("report.intoto.dsse.json")
    assert json.loads(envelope.read_text(encoding="utf-8"))["payloadType"] == PAYLOAD_TYPE
    ok = runner.invoke(app, ["attest", "verify", str(envelope), "--public-key", str(keys[1]),
                             "--artifact", str(report_path), "--json"])
    assert ok.exit_code == 0, ok.output
    assert json.loads(ok.stdout)["valid"] is True

    tampered = json.loads(envelope.read_text(encoding="utf-8"))
    tampered["payload"] = base64.b64encode(
        base64.b64decode(tampered["payload"]).replace(b'"privacyScore":56', b'"privacyScore":99')
    ).decode()
    envelope.write_text(json.dumps(tampered), encoding="utf-8")
    bad = runner.invoke(app, ["attest", "verify", str(envelope), "--public-key", str(keys[1]), "--json"])
    assert bad.exit_code == 1
    assert json.loads(bad.stdout)["valid"] is False


def test_cli_without_a_key_writes_the_unsigned_statement_and_says_so(report_path: Path):
    result = runner.invoke(app, ["attest", str(report_path)])
    assert result.exit_code == 0, result.output
    assert "Not signed" in result.output
    statement = json.loads(report_path.with_name("report.intoto.json").read_text(encoding="utf-8"))
    assert statement["_type"] == STATEMENT_TYPE
    assert not report_path.with_name("report.intoto.dsse.json").exists()


def test_cli_predicate_only_for_external_signers(report_path: Path):
    result = runner.invoke(app, ["attest", str(report_path), "--format", "predicate", "-o", "-"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["harness"]["name"] == "agentleak"


def test_cli_verify_needs_a_public_key(report_path: Path):
    result = runner.invoke(app, ["attest", "verify", str(report_path)])
    assert result.exit_code == 2
    assert "--public-key" in result.output


def test_cli_has_no_keyless_flag(report_path: Path):
    # Sigstore signing is not implemented; the flag must not exist (docs/attestation.md).
    result = runner.invoke(app, ["attest", str(report_path), "--keyless"])
    assert result.exit_code == 2
