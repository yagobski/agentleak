# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""`agentleak pia`: prefilled drafts of a Law 25 EFVP and a GDPR Art. 35 DPIA."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentleak.cli import app
from agentleak.core import compliance
from agentleak.core.config import Config
from agentleak.core.runner import AgentLeakRunner
from agentleak.evidence_pack import pia
from agentleak.evidence_pack.render import to_html, to_markdown
from agentleak.scenarios import load_example_trace

SCENARIO = "healthcare_patient_summary"
runner = CliRunner()


def _result(scenario: str = SCENARIO):
    return AgentLeakRunner().analyze(load_example_trace(scenario))


def _report(scenario: str = SCENARIO) -> dict:
    return json.loads(json.dumps(_result(scenario).to_dict(), default=str))


def _titles(draft: dict) -> list[str]:
    return [s["title"] for s in draft["document"]["sections"]]


def test_law25_draft_is_french_first_and_follows_the_cai_template_order():
    draft = pia.build_pia(_report(), "a" * 64, "law25")
    assert draft["lang"] == "fr" and draft["status"] == "draft" and draft["is_legal_advice"] is False
    assert "Ceci n'est pas un avis juridique" in draft["label"]
    assert _titles(draft) == [
        "Résumé de l'évaluation",
        "1. Description du projet et de l'objet de l'EFVP",
        "2. Rôles et responsabilités",
        "3. Renseignements personnels impliqués et ampleur de l'évaluation",
        "4. Conformité aux obligations et aux principes de protection des renseignements personnels",
        "5. Identification des risques et des stratégies pour les atténuer",
        "6. Plan d'action",
        "7. Approbation du rapport et versions",
        "Documents joints",
        "Limites de cette ébauche",
        "Sources de la structure",
    ]
    text = to_markdown(draft["document"])
    assert text.startswith("# Évaluation des facteurs relatifs à la vie privée")
    assert "À COMPLÉTER PAR L'ORGANISATION : Énoncé et justification des objectifs motivant le projet." in text
    assert "RLRQ c. P-39.1, art. 12" in text and "CQLR" not in text
    assert "Risques à la communication" in text and "Risques à la conservation" in text


def test_gdpr_draft_has_the_four_points_of_article_35_7():
    draft = pia.build_pia(_report(), "a" * 64, "gdpr-dpia")
    assert draft["lang"] == "en"
    assert "not legal advice" in draft["label"]
    sources = [s.get("source", "") for s in draft["document"]["sections"]]
    for point in ("Art. 35(7)(a)", "Art. 35(7)(b)", "Art. 35(7)(c)", "Art. 35(7)(d)"):
        assert any(s.startswith(point) for s in sources)
    text = to_markdown(draft["document"])
    for needle in ("Advice of the data protection officer (Art. 35(2))", "Art. 35(9)", "Art. 36(1)",
                   "Sensitive data or data of a highly personal nature", "Regulation (EU) 2016/679, Art. 9(1)-(2)"):
        assert needle in text
    assert len([row for s in draft["document"]["sections"] if s["title"].startswith("6.")
                for b in s["blocks"] if b["type"] == "table" for row in b["rows"]]) == 9


def test_what_the_run_shows_is_prefilled():
    draft = pia.build_pia(_report(), "a" * 64, "law25")
    data = draft["data"]
    categories = {c["data_type"]: c for c in data["data_categories"]}
    assert categories["health_condition"]["level"] == 4
    assert categories["health_condition"]["sensitive_kind"] == "health"
    assert categories["health_condition"]["channels"] == ["inter_agent_message", "shared_memory"]
    assert categories["health_condition"]["entered_via"] == ["tool_response (ehr_database)"]
    flows = {(f["channel"], f["source"], f["recipient"]): f for f in data["flows"]}
    assert flows[("tool_call", "orchestrator", "ehr_database")]["data_types"] == ["person_name"]
    assert flows[("shared_memory", "orchestrator", "memory")]["findings"] == 3
    assert data["run"]["leaked_secrets"] == 4 and data["run"]["vault_secrets"] == 8
    text = to_markdown(draft["document"])
    assert "health_condition (L4, santé)" in text
    assert "| shared_memory | orchestrator | memory |" in text


def test_the_organisations_fields_are_blanks_never_prefilled():
    for template, lang, needles in (
        ("law25", "fr", ["Fondement légal de l'évaluation", "Résumé des consultations",
                         "Démonstration que le projet est proportionné",
                         "Fins auxquelles les renseignements sont recueillis"]),
        ("gdpr-dpia", "en", ["Lawfulness of processing", "Nature, scope, context and purposes",
                             "Adequate, relevant and limited data", "Advice of the data protection officer"]),
    ):
        draft = pia.build_pia(_report(), "a" * 64, template, lang)
        for needle in needles:
            assert any(label.startswith(needle) for label in draft["blanks"]), needle
        # Likelihood and severity are the organisation's to rate.
        risk_tables = [b for s in draft["document"]["sections"] for b in s["blocks"]
                       if b["type"] == "table" and any("P, Gr" in c or c in {"Likelihood", "Vraisemblance"}
                                                       for c in b["columns"])]
        assert risk_tables
        todo = "à compléter" if lang == "fr" else "to be completed"
        assert all(todo in row for table in risk_tables for row in table["rows"])


@pytest.mark.parametrize("template,lang", [("law25", "fr"), ("law25", "en"), ("gdpr-dpia", "en"), ("gdpr-dpia", "fr")])
def test_all_four_variants_render_without_raw_values_or_compliance_claims(template: str, lang: str):
    draft = pia.build_pia(_report(), "a" * 64, template, lang)
    raw_values = {str(f.matched_value) for f in _result().findings if len(str(f.matched_value)) >= 6}
    for text in (to_markdown(draft["document"]), to_html(draft["document"]), json.dumps(draft)):
        for value in raw_values:
            assert value not in text
        lowered = text.lower()
        for phrase in ("is compliant", "est conforme", "certified", "certifié", "guarantee", "garantit"):
            assert phrase not in lowered
    assert draft["document"]["sections"][-1]["blocks"][0]["rows"]
    for source in draft["sources"]:
        assert source["url"].startswith("https://") and source["read"] == "2026-12-22"


def test_french_wording_covers_the_whole_catalogue_for_both_frameworks():
    # A new control, fix or unobservable duty must get its French text, or the French draft
    # falls back to English for it.
    ids = {c.id for fw in compliance.FRAMEWORKS if fw.id in {"law25", "gdpr"} for c in fw.controls}
    assert ids == set(pia._FR_OBLIGATIONS)
    assert set(compliance.FIXES) == set(pia._FR_FIXES)
    for fw in compliance.FRAMEWORKS:
        if fw.id in {"law25", "gdpr"}:
            assert len(pia._FR_NOT_OBSERVABLE[fw.id]) == len(fw.not_observable)


def test_measures_come_from_the_configuration_or_are_reported_as_not_recorded():
    report = _report()
    without = to_markdown(pia.build_pia(report, "a" * 64, "gdpr-dpia")["document"])
    assert "are not recorded in the report" in without
    config = Config()
    config.defense.enabled = True
    config.defense.style = "hash"
    draft = pia.build_pia(report, "a" * 64, "gdpr-dpia", config=config)
    assert draft["data"]["measures"]["sanitizer_enabled"] is True
    assert "Runtime sanitizer (defense) | enabled, style hash" in to_markdown(draft["document"])


def test_a_clean_run_gives_a_draft_that_does_not_read_as_no_risk():
    draft = pia.build_pia(_report("healthcare_clean_referral"), "a" * 64, "law25", "en")
    text = to_markdown(draft["document"])
    assert "That does not show there is no risk." in text


def test_unknown_template_or_language():
    with pytest.raises(ValueError, match="unknown template"):
        pia.build_pia(_report(), "a" * 64, "ccpa")
    with pytest.raises(ValueError, match="unknown language"):
        pia.build_pia(_report(), "a" * 64, "law25", "es")


def test_cli_writes_markdown_html_and_json(tmp_path: Path):
    path = tmp_path / "run.json"
    path.write_text(json.dumps(_report()), encoding="utf-8")
    first = runner.invoke(app, ["pia", str(path), "--template", "law25"])
    assert first.exit_code == 0, first.output
    assert "not legal advice" in first.output
    assert (tmp_path / "run.pia-law25.fr.md").read_text(encoding="utf-8").startswith("# Évaluation")
    html = runner.invoke(app, ["pia", str(path), "--template", "gdpr-dpia", "--lang", "fr", "-f", "html"])
    assert html.exit_code == 0, html.output
    assert '<html lang="fr">' in (tmp_path / "run.pia-gdpr-dpia.fr.html").read_text(encoding="utf-8")
    as_json = runner.invoke(app, ["pia", str(path), "--template", "gdpr-dpia", "-f", "json", "-o", "-"])
    assert json.loads(as_json.stdout)["schema"] == "agentleak.pia-draft/1"
    assert runner.invoke(app, ["pia", str(path), "--template", "nope"]).exit_code == 2
