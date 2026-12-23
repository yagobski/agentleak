# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""`agentleak attest --format cyclonedx`: valid CycloneDX 1.7 declarations.

The output is validated against the official ``bom-1.7.schema.json``, vendored
under ``tests/fixtures/cyclonedx`` (Apache-2.0, see its NOTICE.md).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentleak.attest import AttestError, build_bom
from agentleak.cli import app
from agentleak.core.runner import AgentLeakRunner
from agentleak.scenarios import load_example_trace

SCHEMAS = Path(__file__).parent / "fixtures" / "cyclonedx"


def _report(scenario: str = "healthcare_patient_summary") -> tuple[dict, bytes]:
    data = AgentLeakRunner().analyze(load_example_trace(scenario)).to_dict()
    raw = json.dumps(data, indent=2, default=str).encode("utf-8")
    return json.loads(raw), raw


def _validator():
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    from referencing.jsonschema import DRAFT7

    registry = referencing.Registry()
    for name in ("spdx.schema.json", "jsf-0.82.schema.json", "cryptography-defs.schema.json"):
        contents = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
        resource = referencing.Resource.from_contents(contents, default_specification=DRAFT7)
        registry = registry.with_resource(f"http://cyclonedx.org/schema/{name}", resource)
    schema = json.loads((SCHEMAS / "bom-1.7.schema.json").read_text(encoding="utf-8"))
    return jsonschema.Draft7Validator(schema, registry=registry)


@pytest.mark.parametrize("scenario", ["healthcare_patient_summary", "customer_support_clean_case"])
def test_output_validates_against_the_official_schema(scenario: str):
    report, raw = _report(scenario)
    bom = build_bom(report, raw)
    errors = [f"{e.json_path}: {e.message[:160]}" for e in _validator().iter_errors(bom)]
    assert errors == []
    assert bom["specVersion"] == "1.7"


def test_the_validator_does_reject_an_invalid_document():
    report, raw = _report()
    bom = build_bom(report, raw)
    bom["declarations"]["claims"][0]["verdict"] = "pass"
    assert list(_validator().iter_errors(bom))


def test_every_reference_resolves_and_is_unique():
    report, raw = _report()
    bom = build_bom(report, raw)
    declared = [r["bom-ref"] for s in bom["definitions"]["standards"] for r in s["requirements"]]
    declarations = bom["declarations"]
    declared += [c["bom-ref"] for c in declarations["claims"]]
    declared += [e["bom-ref"] for e in declarations["evidence"]]
    declared += [declarations["assessors"][0]["bom-ref"], declarations["targets"]["components"][0]["bom-ref"]]
    declared += [s["bom-ref"] for s in bom["definitions"]["standards"]]
    assert len(declared) == len(set(declared))
    known = set(declared)
    for claim in declarations["claims"]:
        assert claim["target"] in known
        for ref in claim["evidence"] + claim.get("mitigationStrategies", []):
            assert ref in known
    for entry in declarations["attestations"][0]["map"]:
        assert entry["requirement"] in known
        for ref in entry.get("claims", []) + entry.get("counterClaims", []):
            assert ref in known


def test_controls_map_to_claims_counterclaims_or_neither():
    report, raw = _report()
    bom = build_bom(report, raw, frameworks=["gdpr"])
    assert [s["bom-ref"] for s in bom["definitions"]["standards"]] == ["standard-gdpr"]
    gdpr = next(fw for fw in report["compliance"]["frameworks"] if fw["id"] == "gdpr")
    entries = {m["requirement"]: m for m in bom["declarations"]["attestations"][0]["map"]}
    assert len(entries) == len(gdpr["controls"])
    for control in gdpr["controls"]:
        entry = entries[f"req-{control['id']}"]
        if control["status"] == "at_risk":
            assert entry["counterClaims"] == [f"claim-{control['id']}"] and "claims" not in entry
        elif control["status"] == "not_assessed":
            assert "claims" not in entry and "counterClaims" not in entry
        else:
            assert entry["claims"] == [f"claim-{control['id']}"]
        # A test run never states a conformance or confidence score.
        assert "score" not in entry["conformance"] and "confidence" not in entry


def test_only_masked_values_reach_the_document():
    report, raw = _report()
    trace = load_example_trace("healthcare_patient_summary").to_dict()
    text = json.dumps(build_bom(report, raw))
    for finding in report["findings"]:
        assert finding["redacted_value"] in text
    blob = json.dumps(trace)
    for finding in AgentLeakRunner().analyze(load_example_trace("healthcare_patient_summary")).findings:
        value = str(finding.matched_value)
        if len(value) >= 6 and value in blob:
            assert value not in text


def test_same_report_same_document_and_unknown_framework_refused():
    report, raw = _report()
    assert build_bom(copy.deepcopy(report), raw) == build_bom(report, raw)
    with pytest.raises(AttestError, match="not in the report's framework scope"):
        build_bom(report, raw, frameworks=["not_a_framework"])


def test_cli_writes_the_document(tmp_path: Path):
    _, raw = _report()
    path = tmp_path / "report.json"
    path.write_bytes(raw)
    result = CliRunner().invoke(app, ["attest", str(path), "--format", "cyclonedx", "--framework", "law25"])
    assert result.exit_code == 0, result.output
    bom = json.loads((tmp_path / "report.cdx.json").read_text(encoding="utf-8"))
    assert bom["bomFormat"] == "CycloneDX" and len(bom["definitions"]["standards"]) == 1
    refused = CliRunner().invoke(app, ["attest", str(path), "--format", "cyclonedx", "--sign-key", "k.pem"])
    assert refused.exit_code == 2
