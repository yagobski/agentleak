# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""`agentleak evidence-pack`: per-framework dossiers, attestation, manifest."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentleak import __version__
from agentleak.cli import app
from agentleak.core.runner import AgentLeakRunner
from agentleak.core.signing import generate_keypair, load_public_key
from agentleak.evidence_pack import PackError, build_dossier, build_pack, verify_pack
from agentleak.evidence_pack.dossier import dossier_document
from agentleak.evidence_pack.render import to_html, to_markdown
from agentleak.scenarios import load_example_trace

pytest.importorskip("cryptography")

SCENARIO = "healthcare_patient_summary"
runner = CliRunner()


def _result():
    return AgentLeakRunner().analyze(load_example_trace(SCENARIO))


@pytest.fixture()
def report_path(tmp_path: Path) -> Path:
    path = tmp_path / "run.json"
    path.write_text(json.dumps(_result().to_dict(), indent=2, default=str), encoding="utf-8")
    return path


def _raw_values() -> list[str]:
    return sorted({str(f.matched_value) for f in _result().findings if len(str(f.matched_value)) >= 6})


def test_dossier_lists_every_control_with_citation_counts_and_limits(report_path: Path):
    report = json.loads(report_path.read_text(encoding="utf-8"))
    dossier = build_dossier(report, "law25", "0" * 64)
    law25 = next(fw for fw in report["compliance"]["frameworks"] if fw["id"] == "law25")
    assert [c["id"] for c in dossier["controls"]] == [c["id"] for c in law25["controls"]]
    assert dossier["label"].startswith("Evidence of testing")
    for control, source in zip(dossier["controls"], law25["controls"], strict=True):
        assert control["citation"] == source["citation"] and control["citation"].startswith("CQLR c. P-39.1")
        tested = control["tested"]
        assert tested["findings_total"] == 6
        assert (tested["leaked_secrets"], tested["vault_secrets"]) == (4, 8)
        assert tested["detector_tiers"] == ["regex"] and tested["tool_version"] == __version__
        assert tested["scenario"] == SCENARIO
        if control["status"] == "at_risk":
            assert tested["findings_matched"] == len(control["evidence"]) > 0
            assert control["action_plan_step"] is not None
            for item in control["evidence"]:
                assert "*" in item["masked_value"] and "matched_value" not in item
        else:
            assert control["evidence"] == []
    assert dossier["summary"]["at_risk"] == law25["at_risk"]
    cleared = {cid for step in dossier["action_plan"] for cid in step["clears"]}
    assert cleared and all(cid.startswith("law25.") for cid in cleared)
    limits = dossier["limits"]
    assert limits["not_observable"] == law25["not_observable"] and limits["general"]
    assert limits["channels_not_exercised"] == ["generated_file"]


def test_dossier_never_says_compliant_and_never_holds_a_raw_value(report_path: Path):
    report = json.loads(report_path.read_text(encoding="utf-8"))
    for framework in ("law25", "gdpr", "eu_ai_act", "hipaa", "iso_42001"):
        dossier = build_dossier(report, framework, "0" * 64)
        document = dossier_document(dossier)
        for text in (json.dumps(dossier), to_markdown(document), to_html(document)):
            lowered = text.lower()
            for word in ("is compliant", "certified to", "accredited", "guarantee"):
                assert word not in lowered
            for value in _raw_values():
                assert value not in text
        assert "## 6. What this test does not cover" in to_markdown(document)


def test_a_framework_outside_the_scope_is_refused(report_path: Path):
    report = json.loads(report_path.read_text(encoding="utf-8"))
    with pytest.raises(PackError, match="not in the report's scope"):
        build_dossier(report, "not_a_framework", "0" * 64)


def test_html_escapes_what_comes_from_the_trace(report_path: Path):
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["agent_name"] = "<script>alert(1)</script>"
    html = to_html(dossier_document(build_dossier(report, "gdpr", "0" * 64)))
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "http://" not in html.replace("http://www.w3.org", "") or "src=" not in html
    assert "<link" not in html and "src=" not in html  # self-contained: nothing is loaded


def test_markdown_tables_survive_pipes_and_newlines():
    text = to_markdown({"title": "t", "label": "l", "sections": [{"title": "s", "blocks": [
        {"type": "table", "columns": ["a"], "rows": [["x|y\nz"]]},
    ]}]})
    assert "| x\\|y z |" in text


def test_pack_layout_manifest_and_signatures(report_path: Path, tmp_path: Path):
    private, public = generate_keypair(tmp_path / "key.pem")
    out = tmp_path / "pack"
    manifest = build_pack(report_path, out, frameworks=["law25", "gdpr"], sign_key=str(private), threshold=80)
    names = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    assert names == [
        "attestation.intoto.dsse.json", "evidence.cdx.json",
        "frameworks/gdpr.html", "frameworks/gdpr.json", "frameworks/gdpr.md",
        "frameworks/law25.html", "frameworks/law25.json", "frameworks/law25.md",
        "index.md", "manifest.dsse.json", "manifest.json", "report.json",
    ]
    # The report in the pack is the report, byte for byte.
    assert (out / "report.json").read_bytes() == report_path.read_bytes()
    listed = {f["path"]: f["sha256"] for f in manifest["files"]}
    assert set(listed) == set(names) - {"manifest.json", "manifest.dsse.json"}
    for relative, digest in listed.items():
        assert hashlib.sha256((out / relative).read_bytes()).hexdigest() == digest
    assert manifest["tool"] == {"name": "agentleak", "version": __version__}
    dossier = json.loads((out / "frameworks" / "law25.json").read_text(encoding="utf-8"))
    assert dossier["attestation"]["file"] == "attestation.intoto.dsse.json" and dossier["attestation"]["signed"]
    assert dossier["attestation"]["sha256"] == listed["attestation.intoto.dsse.json"]

    result = verify_pack(out, load_public_key(public))
    assert result["signatures_checked"] and result["files"] == 10
    assert verify_pack(out)["signatures_checked"] is False


def test_pack_is_deterministic(report_path: Path, tmp_path: Path):
    private, _ = generate_keypair(tmp_path / "key.pem")
    first = build_pack(report_path, tmp_path / "a", frameworks=["law25"], sign_key=str(private))
    second = build_pack(report_path, tmp_path / "b", frameworks=["law25"], sign_key=str(private))
    assert first == second
    assert (tmp_path / "a" / "manifest.dsse.json").read_bytes() == (tmp_path / "b" / "manifest.dsse.json").read_bytes()


def test_tampering_with_a_pack_is_detected(report_path: Path, tmp_path: Path):
    private, public = generate_keypair(tmp_path / "key.pem")
    key = load_public_key(public)
    out = tmp_path / "pack"
    build_pack(report_path, out, frameworks=["law25"], sign_key=str(private))

    dossier = out / "frameworks" / "law25.md"
    original = dossier.read_bytes()
    dossier.write_bytes(original.replace(b"at risk", b"no finding"))
    with pytest.raises(PackError, match="was changed"):
        verify_pack(out)
    dossier.write_bytes(original)

    (out / "extra.txt").write_text("x", encoding="utf-8")
    with pytest.raises(PackError, match="not listed"):
        verify_pack(out)
    (out / "extra.txt").unlink()

    # Rewriting a file AND the manifest passes the hash check but not the signature.
    manifest_path = out / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    dossier.write_bytes(original + b"\nedited\n")
    for entry in manifest["files"]:
        if entry["path"] == "frameworks/law25.md":
            entry["sha256"] = hashlib.sha256(dossier.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    assert verify_pack(out)["files"] == 7
    with pytest.raises(PackError, match="differs from the signed manifest"):
        verify_pack(out, key)

    (out / "frameworks" / "law25.html").unlink()
    with pytest.raises(PackError, match="missing"):
        verify_pack(out)


def test_unsigned_pack_says_so_and_cannot_be_key_checked(report_path: Path, tmp_path: Path):
    _, public = generate_keypair(tmp_path / "key.pem")
    out = tmp_path / "pack"
    manifest = build_pack(report_path, out, frameworks=["hipaa"])
    assert manifest["attestation"] == {
        "file": "attestation.intoto.json", "signed": False,
        "predicateType": "https://agentleak.org/attestation/privacy-test/v1",
    }
    assert not (out / "manifest.dsse.json").exists()
    assert verify_pack(out)["signed"] is False
    with pytest.raises(PackError, match="not signed"):
        verify_pack(out, load_public_key(public))


def test_pack_refuses_a_report_with_raw_values_and_a_non_empty_directory(report_path: Path, tmp_path: Path):
    raw = _result()
    raw.redact_values = False
    unredacted = tmp_path / "raw.json"
    unredacted.write_text(json.dumps(raw.to_dict(), default=str), encoding="utf-8")
    with pytest.raises(PackError, match="raw matched values"):
        build_pack(unredacted, tmp_path / "p1", frameworks=["gdpr"])
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "x").write_text("x", encoding="utf-8")
    with pytest.raises(PackError, match="not empty"):
        build_pack(report_path, busy, frameworks=["gdpr"])
    with pytest.raises(PackError, match="not in the report's framework scope"):
        build_pack(report_path, tmp_path / "p2", frameworks=["nope"])


def test_cli_all_in_scope_then_verify(report_path: Path, tmp_path: Path):
    out = tmp_path / "pack"
    built = runner.invoke(app, ["evidence-pack", str(report_path), "--all-in-scope", "-o", str(out)])
    assert built.exit_code == 0, built.output
    assert len(list((out / "frameworks").glob("*.md"))) == 24
    assert "not signed" in built.output
    ok = runner.invoke(app, ["evidence-pack", "verify", str(out)])
    assert ok.exit_code == 0, ok.output
    (out / "index.md").write_text("changed", encoding="utf-8")
    bad = runner.invoke(app, ["evidence-pack", "verify", str(out)])
    assert bad.exit_code == 1


def test_cli_needs_a_framework_choice(report_path: Path, tmp_path: Path):
    result = runner.invoke(app, ["evidence-pack", str(report_path), "-o", str(tmp_path / "p")])
    assert result.exit_code == 2 and "--framework" in result.output
