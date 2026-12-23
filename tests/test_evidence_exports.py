# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Localised dossiers and optional evidence files."""

from __future__ import annotations

import csv
import hashlib
import json
from html import unescape
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentleak import AgentLeakRunner
from agentleak.cli import app
from agentleak.core.signing import generate_keypair, load_public_key
from agentleak.evidence_pack import (
    PackError,
    build_dossier,
    build_pack,
    dossier_document,
    to_html,
    to_markdown,
    verify_pack,
)
from agentleak.evidence_pack.exports import oscal_assessment_results
from agentleak.scenarios import load_example_trace


@pytest.fixture()
def report_path(tmp_path: Path) -> Path:
    result = AgentLeakRunner().analyze(load_example_trace("healthcare_patient_summary"))
    path = tmp_path / "run.json"
    path.write_text(json.dumps(result.to_dict(), default=str), encoding="utf-8")
    return path


def _files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_default_pack_and_explicit_english_are_identical(report_path, tmp_path):
    legacy = build_pack(report_path, tmp_path / "default", frameworks=["law25"])
    build_pack(report_path, tmp_path / "en", frameworks=["law25"], lang="en")
    assert _files(tmp_path / "default") == _files(tmp_path / "en")
    assert "lang" not in legacy
    assert len(legacy["files"]) == 7


def test_french_cli_keeps_machine_files_and_catalogue_text(report_path, tmp_path):
    report = json.loads(report_path.read_bytes())
    report["agent_name"] = "<script>\n![link](x)|y"
    report["detection"]["degraded"] = True
    report_path.write_text(json.dumps(report), encoding="utf-8")
    root = tmp_path / "fr"
    built = CliRunner().invoke(app, ["evidence-pack", str(report_path), "--lang", "fr",
                                     "--all-in-scope", "-o", str(root)])
    assert built.exit_code == 0, built.output
    assert json.loads((root / "manifest.json").read_bytes())["lang"] == "fr"
    assert "Vérification" in (root / "index.md").read_text(encoding="utf-8")
    build_pack(report_path, tmp_path / "en")
    for path, data in _files(root).items():
        if path.endswith(".json") and path != "manifest.json":
            assert data == (tmp_path / "en" / path).read_bytes()
    for fw in report["compliance"]["frameworks"]:
        dossier = root / "frameworks" / fw["id"]
        md = dossier.with_suffix(".md").read_text(encoding="utf-8")
        html = dossier.with_suffix(".html").read_text(encoding="utf-8")
        assert '<html lang="fr">' in html
        assert r"!\[link\](x)\|y" in md
        for text in (md, unescape(html)):
            for phrase in ("Preuves d'essai", "restent en anglais", "Champ d'application du cadre",
                           "Portée de l'essai", "Contrôles", "Constats liés aux contrôles",
                           "Plan d'action", "Limites de l'essai", "Signée", "essai dégradé",
                           "sans événement", "L'absence de constat"):
                assert phrase in text
            assert "What was tested" not in text
            if fw["id"] in {"law25", "gdpr"}:
                assert fw["controls"][0]["obligation"] in text
                assert "Valeur masquée" in text and "À risque dans cet essai" in text
        for text in (md, html):
            assert "<script>" not in text and "&lt;script&gt;" in text
    all_md = "\n".join(p.read_text(encoding="utf-8") for p in (root / "frameworks").glob("*.md"))
    for status in ("Aucun constat dans cet essai", "Non évalué par cet essai", "Pour information"):
        assert status in all_md


def test_french_empty_sections_and_policy_evidence(report_path):
    result = AgentLeakRunner().analyze(load_example_trace("healthcare_clean_referral"))
    dossier = build_dossier(result.to_dict(), "gdpr", "0" * 64)
    text = to_markdown(dossier_document(dossier, "fr"))
    assert "aucun contrôle à risque" in text and "aucune mesure" in text
    assert "Aucune attestation" in text
    dossier = build_dossier(json.loads(report_path.read_bytes()), "law25", "0" * 64)
    dossier["controls"][0].update(evidence=[], policy_rules=["<rule>"])
    assert "Règles de confidentialité en cause &lt;rule&gt;" in to_html(dossier_document(dossier, "fr"))


@pytest.mark.parametrize("flag,value", [("--lang", "de"), ("--export", "pdf")])
def test_unknown_pack_options_are_usage_errors(report_path, tmp_path, flag, value):
    out = tmp_path / "bad"
    result = CliRunner().invoke(app, ["evidence-pack", str(report_path), "--all-in-scope",
                                      flag, value, "-o", str(out)])
    assert result.exit_code == 2 and flag in result.output
    assert not out.exists()


def test_csv_matches_selected_controls_and_original_engine(report_path, tmp_path):
    report = json.loads(report_path.read_bytes())
    report["agentleak_version"] = "0.32.0"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    root = tmp_path / "pack"
    built = CliRunner().invoke(app, ["evidence-pack", str(report_path), "--framework", "gdpr",
                                     "--framework", "law25", "--export", "csv", "--export", "csv",
                                     "-o", str(root)])
    assert built.exit_code == 0, built.output
    assert json.loads((root / "manifest.json").read_bytes())["lang"] == "en"
    with (root / "controls.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    digest = hashlib.sha256(report_path.read_bytes()).hexdigest()
    expected = [(fw["id"], c) for fw in report["compliance"]["frameworks"]
                if fw["id"] in {"gdpr", "law25"} for c in fw["controls"]]
    for row, (fw_id, c) in zip(rows, expected, strict=True):
        assert row == {
            "framework_id": fw_id, "control_id": c["id"], "citation": c["citation"],
            "status": c["status"], "finding_count": str(len(c["evidence_details"]["finding_ids"])),
            "evidence_file": f"frameworks/{fw_id}.html", "run_id": report["run_id"],
            "report_sha256": digest, "engine_version": "0.32.0", "date": report["generated_at"],
        }
        assert (root / row["evidence_file"]).is_file()


def test_csv_escapes_untrusted_cells_and_preserves_rows(report_path, tmp_path):
    report = json.loads(report_path.read_bytes())
    report["run_id"] = '  =SUM(1,2)'
    report["agentleak_version"] = "\t@text"
    controls = next(f["controls"] for f in report["compliance"]["frameworks"] if f["id"] == "gdpr")
    prefixes = ["=", "+", "-", "@", "\r", "\n", "\t", " \ufeff=", "＝"]
    for control, prefix in zip(controls, prefixes, strict=False):
        control["citation"] = prefix + 'x,"quoted"\r\ntext'
        control["id"] = "-cmd"
        control["status"] = "+test"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    root = tmp_path / "pack"
    build_pack(report_path, root, frameworks=["gdpr"], exports=["csv"], check_reproduction=False)
    with (root / "controls.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == len(controls) >= len(prefixes)
    for i in range(len(prefixes)):
        for key in ("id", "citation", "status"):
            assert rows[i]["control_id" if key == "id" else key] == "'" + controls[i][key]
        assert rows[i]["run_id"] == "'" + report["run_id"]
        assert rows[i]["engine_version"] == "'" + report["agentleak_version"]


def test_signed_export_is_reproducible_and_verified(report_path, tmp_path):
    pytest.importorskip("cryptography")
    private, public = generate_keypair(tmp_path / "key.pem")
    root = tmp_path / "pack"
    for out in (root, tmp_path / "again"):
        build_pack(report_path, out, lang="fr", exports=["csv"], sign_key=str(private))
    assert _files(root) == _files(tmp_path / "again")
    assert verify_pack(root, load_public_key(public))["signatures_checked"]
    result = AgentLeakRunner().analyze(load_example_trace("healthcare_patient_summary"))
    data = b"".join(_files(root).values())
    for finding in result.findings:
        if len(finding.matched_value) >= 6:
            assert finding.matched_value.encode() not in data
    path = root / "controls.csv"
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(PackError, match="controls.csv was changed"):
        verify_pack(root)
    assert CliRunner().invoke(app, ["evidence-pack", "verify", str(root)]).exit_code == 1


def test_exports_refuse_unmasked_input(report_path, tmp_path):
    report = json.loads(report_path.read_bytes())
    report["findings"][0]["matched_value"] = "unmasked"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    root = tmp_path / "pack"
    with pytest.raises(PackError, match="raw matched values"):
        build_pack(report_path, root, lang="fr", exports=["csv"])
    assert not root.exists()


def test_oscal_never_presents_a_control_without_finding_as_satisfied(report_path, tmp_path):
    root = tmp_path / "pack"
    build_pack(report_path, root, frameworks=["gdpr", "law25"], exports=["oscal"])
    raw = (root / "assessment-results.oscal.json").read_text("utf-8")
    doc = json.loads(raw)["assessment-results"]
    assert {"uuid", "metadata", "import-ap", "results"} <= set(doc)
    assert doc["metadata"]["oscal-version"] == "1.2.3"
    # The required link to a plan resolves to the note that there is none.
    assert doc["import-ap"]["href"] == "#" + doc["back-matter"]["resources"][0]["uuid"]
    assert [r["title"].split()[-1] for r in doc["results"]]
    for framework, result in zip(["gdpr", "law25"], doc["results"], strict=True):
        dossier = json.loads((root / f"frameworks/{framework}.json").read_bytes())
        by_status: dict[str, set[str]] = {}
        for control in dossier["controls"]:
            by_status.setdefault(control["status"], set()).add(control["id"])
        selection = result["reviewed-controls"]["control-selections"][0]
        reviewed = {c["control-id"] for c in selection["include-controls"]}
        assert reviewed == by_status["at_risk"] | by_status.get("ok", set())
        assert {c["control-id"] for c in selection.get("exclude-controls", [])} == (
            by_status.get("not_assessed", set()) | by_status.get("info", set()))
        assert {f["target"]["target-id"].removesuffix(".agentleak-no-disclosure")
                for f in result["findings"]} == by_status["at_risk"]
        assert {f["target"]["status"]["state"] for f in result["findings"]} == {"not-satisfied"}
        known = {o["uuid"] for o in result["observations"]}
        assert len(known) == len(reviewed)
        assert all(f["related-observations"][0]["observation-uuid"] in known for f in result["findings"])
    assert '"satisfied"' not in raw
    assert "jean.tremblay" not in raw.lower()
    verify_pack(root)


def test_oscal_is_reproducible_and_refuses_an_id_it_cannot_write(report_path, tmp_path):
    for name in ("a", "b"):
        build_pack(report_path, tmp_path / name, frameworks=["law25"], exports=["oscal", "csv"])
    assert _files(tmp_path / "a") == _files(tmp_path / "b")
    dossier = build_dossier(json.loads(report_path.read_bytes()), "law25", "0" * 64, {})
    dossier["controls"][0]["id"] = "not a token"
    with pytest.raises(PackError, match="OSCAL token"):
        oscal_assessment_results([dossier], "0" * 64)
