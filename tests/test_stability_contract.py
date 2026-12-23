# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The surfaces docs/stability.md freezes, checked against committed snapshots.

A failure here means a public name, a CLI flag, an exit code or a score moved.
If that was intended, follow docs/stability.md (deprecate first, or bump the
score version), then run ``python scripts/stability_snapshot.py --update``.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

import agentleak
from agentleak import AgentLeakRunner
from agentleak.cli import app
from agentleak.core import versions
from agentleak.core.schemas import get_schema
from agentleak.reporters import render
from agentleak.scenarios import load_example_trace

ROOT = Path(__file__).resolve().parent.parent
UPDATE = "python scripts/stability_snapshot.py --update"


def _load_snapshot_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "stability_snapshot", ROOT / "scripts" / "stability_snapshot.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


snap = _load_snapshot_module()
FROZEN = json.loads(snap.PUBLIC_API.read_text(encoding="utf-8"))
GOLDEN = json.loads(snap.GOLDEN_REPORTS.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# score_version in every report
# ---------------------------------------------------------------------------
def _report(scenario: str = "healthcare_patient_summary") -> dict[str, Any]:
    return AgentLeakRunner().analyze(load_example_trace(scenario)).to_dict()


def test_report_carries_schema_and_score_versions():
    data = _report()
    assert data["version"] == versions.REPORT_SCHEMA_VERSION == 2
    assert data["score_version"] == versions.SCORE_VERSION
    assert re.fullmatch(r"[0-9]+\.[0-9]+", data["score_version"])


def test_report_schema_declares_score_version():
    prop = get_schema("analysis-report")["properties"]["score_version"]
    assert prop["type"] == "string"
    assert re.fullmatch(prop["pattern"], versions.SCORE_VERSION)


def test_markdown_and_html_footers_show_the_score_version():
    data = _report()
    line = f"Score version {versions.SCORE_VERSION} · report schema {versions.REPORT_SCHEMA_VERSION}"
    assert line in render(data, "markdown")
    assert line in render(data, "html")
    assert json.loads(render(data, "json"))["score_version"] == versions.SCORE_VERSION


def test_reports_without_the_field_still_render():
    data = _report()
    del data["score_version"]
    assert "Score version" not in render(data, "markdown")
    assert "Score version" not in render(data, "html")


def test_console_report_names_the_score_version(tmp_path):
    result = CliRunner().invoke(
        app, ["run", "--scenario", "hr_clean_case", "--output", str(tmp_path), "--format", "json"]
    )
    assert f"score version {versions.SCORE_VERSION}" in result.output


def test_scoring_definition_matches_the_fingerprint_of_its_version():
    """Changing weights, levels, baseline channels, bands or the default gate
    without a new SCORE_VERSION fails here."""
    assert versions.SCORE_VERSION in versions.SCORE_FINGERPRINTS, (
        "add the new score version to SCORE_FINGERPRINTS"
    )
    assert versions.scoring_fingerprint() == versions.SCORE_FINGERPRINTS[versions.SCORE_VERSION], (
        "the scoring definition changed: bump SCORE_VERSION (docs/stability.md) and record "
        f"its fingerprint {versions.scoring_fingerprint()}"
    )


def test_fingerprint_reacts_to_a_taxonomy_change(monkeypatch):
    from agentleak.core import agentrisk

    before = versions.scoring_fingerprint()
    monkeypatch.setitem(agentrisk.DATA_TYPE_LEVELS, "email", 4)
    assert versions.scoring_fingerprint() != before


def test_report_names_the_release_that_wrote_it():
    data = _report()
    assert data["agentleak_version"] == agentleak.__version__
    line = (
        f"AgentLeak {agentleak.__version__} · Score version {versions.SCORE_VERSION} · "
        f"report schema {versions.REPORT_SCHEMA_VERSION}"
    )
    assert line in render(data, "markdown") and line in render(data, "html")
    assert "agentleak_version" in get_schema("analysis-report")["properties"]


# ---------------------------------------------------------------------------
# public Python API
# ---------------------------------------------------------------------------
def test_every_public_name_is_importable():
    for name in agentleak.__all__:
        assert hasattr(agentleak, name), name
    assert len(set(agentleak.__all__)) == len(agentleak.__all__)


def test_no_public_python_name_was_removed():
    missing = sorted(set(FROZEN["python"]) - set(agentleak.__all__))
    assert not missing, f"removed from agentleak.__all__ (breaking): {missing}"


def _param_problems(owner: str, frozen: list[dict[str, Any]], current: list[dict[str, Any]]) -> list[str]:
    problems = []
    by_name = {p["name"]: p for p in current}
    frozen_names = {p["name"] for p in frozen}
    for param in frozen:
        now = by_name.get(param["name"])
        if now is None:
            problems.append(f"{owner}: parameter '{param['name']}' removed")
        elif now["required"] and not param["required"]:
            problems.append(f"{owner}: parameter '{param['name']}' became required")
        elif param["kind"] == "POSITIONAL_OR_KEYWORD" and now["kind"] == "KEYWORD_ONLY":
            problems.append(f"{owner}: parameter '{param['name']}' became keyword-only")
    for param in current:
        if param["name"] not in frozen_names and param["required"]:
            problems.append(f"{owner}: new required parameter '{param['name']}'")
    positional = [p["name"] for p in frozen if p["kind"] == "POSITIONAL_OR_KEYWORD"]
    now_positional = [
        p["name"] for p in current if p["kind"] == "POSITIONAL_OR_KEYWORD" and p["name"] in positional
    ]
    if [n for n in positional if n in now_positional] != now_positional:
        problems.append(f"{owner}: positional parameters reordered")
    return problems


def test_public_callables_keep_their_parameters():
    current = snap.python_api()
    problems: list[str] = []
    for name, frozen in FROZEN["python"].items():
        now = current.get(name)
        if now is None:
            continue  # reported by test_no_public_python_name_was_removed
        if now["kind"] != frozen["kind"]:
            problems.append(f"{name}: was a {frozen['kind']}, now a {now['kind']}")
            continue
        if "params" in frozen:
            problems += _param_problems(name, frozen["params"], now.get("params") or [])
        for field in frozen.get("fields", []):
            if field not in now.get("fields", []):
                problems.append(f"{name}: field '{field}' removed")
        for method, params in (frozen.get("methods") or {}).items():
            if method not in (now.get("methods") or {}):
                problems.append(f"{name}.{method}: method removed")
            elif params is not None:
                problems += _param_problems(f"{name}.{method}", params, now["methods"][method] or [])
    assert not problems, "breaking changes to the public API:\n" + "\n".join(problems)


def test_param_check_catches_each_kind_of_break():
    frozen = [
        {"name": "trace", "kind": "POSITIONAL_OR_KEYWORD", "required": True},
        {"name": "vault", "kind": "KEYWORD_ONLY", "required": False},
    ]
    assert _param_problems("f", frozen, frozen) == []
    assert _param_problems("f", frozen, frozen[:1]) == ["f: parameter 'vault' removed"]
    grown = [*frozen, {"name": "must", "kind": "KEYWORD_ONLY", "required": True}]
    assert _param_problems("f", frozen, grown) == ["f: new required parameter 'must'"]
    optional = [*frozen, {"name": "extra", "kind": "KEYWORD_ONLY", "required": False}]
    assert _param_problems("f", frozen, optional) == []
    stricter = [frozen[0], {**frozen[1], "required": True}]
    assert _param_problems("f", frozen, stricter) == ["f: parameter 'vault' became required"]


# ---------------------------------------------------------------------------
# CLI commands, flags and exit codes
# ---------------------------------------------------------------------------
def _cli_problems(path: str, frozen: dict[str, Any], current: dict[str, Any]) -> list[str]:
    problems = [
        f"{path}: option {opt} removed" for opt in frozen["options"] if opt not in current["options"]
    ]
    problems += [
        f"{path}: argument {arg} removed"
        for arg in frozen["arguments"] if arg not in current["arguments"]
    ]
    for name, sub in (frozen.get("commands") or {}).items():
        now = (current.get("commands") or {}).get(name)
        if now is None:
            problems.append(f"{path} {name}: command removed")
        else:
            problems += _cli_problems(f"{path} {name}", sub, now)
    return problems


def test_no_cli_command_or_flag_was_removed():
    problems = _cli_problems("agentleak", FROZEN["cli"], snap.cli_surface())
    assert not problems, "breaking changes to the CLI:\n" + "\n".join(problems)


def test_cli_check_catches_a_removed_flag_and_command():
    frozen = {"options": ["--a"], "arguments": [], "commands": {"run": {"options": ["--t"], "arguments": ["x"]}}}
    assert _cli_problems("al", frozen, {"options": [], "arguments": [], "commands": {}}) == [
        "al: option --a removed", "al run: command removed",
    ]
    now = {"options": ["--a"], "arguments": [], "commands": {"run": {"options": [], "arguments": []}}}
    assert _cli_problems("al", frozen, now) == [
        "al run: option --t removed", "al run: argument x removed",
    ]


def test_selftest_exit_codes_are_frozen():
    assert snap.exit_codes()["selftest"] == FROZEN["exit_codes"]["selftest"] == {
        "pass": 0, "fail": 1, "usage": 2, "incomplete": 3, "error": 4,
    }


@pytest.mark.parametrize(("args", "expected"), [
    (["run", "--scenario", "hr_clean_case", "--format", "json"], 0),
    (["run", "--scenario", "healthcare_patient_summary", "--format", "json"], 1),
    (["run", "--scenario", "healthcare_patient_summary", "--format", "json", "--fail-under", "0"], 1),
    (["run", "--trace", "does-not-exist.json"], 2),
    (["run"], 2),
    (["run", "--no-such-flag"], 2),
    (["report", "--input", "does-not-exist.json"], 2),
    (["validate", "does-not-exist.yaml"], 1),
    (["schema", "no-such-schema"], 1),
    (["version"], 0),
])
def test_gate_exit_codes(args, expected, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    if args[0] == "run" and "--scenario" in args:
        args = [*args, "--output", str(tmp_path / "reports")]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == expected, result.output


def _additions(frozen: dict[str, Any], current: dict[str, Any]) -> list[str]:
    """What the current surface has that the snapshot lacks, in words."""
    added = [
        line.replace(" removed", " added")
        for line in _cli_problems("agentleak", current["cli"], frozen["cli"])
    ]
    added += [f"agentleak.{name} added" for name in sorted(set(current["python"]) - set(frozen["python"]))]
    return added


def test_snapshot_records_the_current_surface():
    """Additions are allowed, but they are recorded so that they become frozen too."""
    current = snap.public_api()
    assert current == FROZEN, (
        "the public surface differs from tests/fixtures/stability/public_api.json: "
        f"{_additions(FROZEN, current) or 'see the other tests in this file for removals'}. "
        f"If the change is intended, run `{UPDATE}` and commit the result."
    )


def test_additions_are_named():
    grown = json.loads(json.dumps(FROZEN))
    grown["cli"]["commands"]["init"]["options"].append("--brand-new")
    grown["cli"]["commands"]["brandnew"] = {"options": [], "arguments": []}
    grown["python"]["NewThing"] = {"kind": "class"}
    assert _additions(FROZEN, grown) == [
        "agentleak init: option --brand-new added",
        "agentleak brandnew: command added",
        "agentleak.NewThing added",
    ]


# ---------------------------------------------------------------------------
# golden reports
# ---------------------------------------------------------------------------
def test_golden_scenarios_cover_leaks_and_a_clean_control():
    verdicts = {name: view["blocked"] for name, view in GOLDEN.items()}
    assert set(verdicts) == set(snap.GOLDEN_SCENARIOS)
    assert len(verdicts) == 3
    assert True in verdicts.values() and False in verdicts.values()


@pytest.mark.parametrize("scenario", snap.GOLDEN_SCENARIOS)
def test_stable_fields_of_bundled_scenarios_do_not_move(scenario):
    view = snap.stable_view(_report(scenario))
    assert view == GOLDEN[scenario], (
        f"the report for {scenario} changed. A moved score needs a changelog entry naming the "
        f"scenario (and a new score version if the scoring function changed); then run `{UPDATE}`"
    )


def test_golden_reports_validate_against_the_published_schema():
    jsonschema = pytest.importorskip("jsonschema")
    schema = get_schema("analysis-report")
    for scenario in snap.GOLDEN_SCENARIOS:
        jsonschema.validate(_report(scenario), schema)


def test_golden_reports_are_deterministic():
    first = snap.stable_view(_report("finance_loan_review"))
    second = snap.stable_view(_report("finance_loan_review"))
    assert first == second


def test_stable_fields_are_declared_in_the_report_schema():
    properties = get_schema("analysis-report")["properties"]
    undeclared = [key for key in snap.STABLE_TOP_LEVEL if key not in properties]
    assert not undeclared, undeclared


# ---------------------------------------------------------------------------
# a report written by an earlier release stays readable
# ---------------------------------------------------------------------------
STORED_REPORT = snap.FIXTURES / "report-v2-score-1.0.json"


def test_stored_report_is_the_frozen_shape():
    """The fixture was written once by the release that introduced
    ``score_version`` and is never regenerated: it stands for a report a user
    archived."""
    stored = json.loads(STORED_REPORT.read_text(encoding="utf-8"))
    assert stored["version"] == 2 and stored["score_version"] == "1.0"
    view = snap.stable_view(stored)
    missing = [key for key in snap.STABLE_TOP_LEVEL if key not in stored]
    assert not missing, missing
    assert all(value is not None for value in view["summary"].values())
    assert view["findings"] and view["channel_risks"]
    for finding in view["findings"]:
        assert all(finding[key] is not None for key in snap.STABLE_FINDING)


@pytest.mark.parametrize("fmt", ["json", "markdown", "html"])
def test_stored_report_renders_with_the_current_reporters(fmt):
    stored = json.loads(STORED_REPORT.read_text(encoding="utf-8"))
    text = render(stored, fmt)
    assert str(stored["privacy_score"]) in text
    assert stored["run_id"] in text


def test_report_command_rerenders_a_stored_report(tmp_path):
    result = CliRunner().invoke(app, [
        "report", "--input", str(STORED_REPORT), "--format", "markdown,html",
        "--output", str(tmp_path),
    ])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "report-v2-score-1.0.md").read_text(encoding="utf-8").startswith("#")
    assert (tmp_path / "report-v2-score-1.0.html").exists()
