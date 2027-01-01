# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The runnable examples of the contributor guides keep working, and the
guides quote their real output."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "contributing"
DOCS = ROOT / "docs"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603
        [sys.executable, *args], cwd=ROOT, capture_output=True, text=True, timeout=180,
    )


def _load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, EXAMPLES / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _quoted_outputs(doc: str) -> list[str]:
    return re.findall(r"```text\n(.*?)```", (DOCS / doc).read_text(encoding="utf-8"), re.S)


# ---------------------------------------------------------------------------
# detector guide
# ---------------------------------------------------------------------------
def test_detector_example_runs_and_the_guide_quotes_its_output():
    done = _run("examples/contributing/vin_detector.py")
    assert done.returncode == 0, done.stdout + done.stderr
    assert _quoted_outputs("contributing-detectors.md")[0] == done.stdout


def test_detector_example_leaves_the_registry_as_it_found_it():
    from agentleak.detectors import BUILTIN_DETECTORS

    before = dict(BUILTIN_DETECTORS)
    module = _load("vin_detector")
    module.self_check()
    assert module.demo() == 0
    assert dict(BUILTIN_DETECTORS) == before


def test_detector_example_check_digit():
    module = _load("vin_detector")
    assert module.vin_check_digit_ok("1M8GDM9AXKP042788")
    assert module.vin_check_digit_ok("11111111111111111")
    assert not module.vin_check_digit_ok("1M8GDM9AXKP042789")
    assert not module.vin_check_digit_ok("1M8GDM9A0KP042788")


def test_the_class_shown_in_the_guide_is_the_class_in_the_example():
    guide = (DOCS / "contributing-detectors.md").read_text(encoding="utf-8")
    source = (EXAMPLES / "vin_detector.py").read_text(encoding="utf-8")
    for line in ('data_type="vehicle_id",', 'rule="vin_check_digit" if valid else "vin_labelled",',
                 "confidence=0.9 if valid else 0.6,", 'name = "vehicle_detector"'):
        assert line in guide and line in source, line


# ---------------------------------------------------------------------------
# pack guide
# ---------------------------------------------------------------------------
def test_pack_example_passes_its_checker_and_the_guide_quotes_the_output():
    done = _run("examples/contributing/check_pack.py", "examples/contributing/example_pack.json")
    assert done.returncode == 0, done.stdout + done.stderr
    assert _quoted_outputs("contributing-packs.md")[0] == done.stdout


def test_pack_example_meets_the_rules_of_bundled_packs():
    pack = json.loads((EXAMPLES / "example_pack.json").read_text(encoding="utf-8"))
    for field in ("source", "source_url", "license", "attribution"):
        assert pack[field]
    assert len(pack["scenarios"]) == 3
    blob = json.dumps(pack)
    emails = re.findall(r"[\w.+-]+@([\w.-]+)", blob)
    assert emails and all(domain in {"example.com", "example.org", "example.net"} for domain in emails)
    assert all("-555-01" in phone for phone in re.findall(r"\d{3}-\d{3}-\d{4}", blob))


def test_the_snippet_in_the_pack_guide_gives_the_score_it_states():
    from agentleak import AgentLeakRunner
    from agentleak.scenarios.convert import normalize_upload

    pack = json.loads((EXAMPLES / "example_pack.json").read_text(encoding="utf-8"))
    _meta, trace = normalize_upload(pack["scenarios"][1])
    score = AgentLeakRunner().analyze(trace).privacy_score
    guide = (DOCS / "contributing-packs.md").read_text(encoding="utf-8")
    assert f"privacy_score)   # {score}" in guide


def test_pack_checker_reports_each_kind_of_problem():
    checker = _load("check_pack")
    pack = json.loads((EXAMPLES / "example_pack.json").read_text(encoding="utf-8"))

    assert checker.check_pack(pack)[1] == []

    no_licence = {**pack, "license": " "}
    assert "missing 'license'" in checker.check_pack(no_licence)[1]

    duplicated = {**pack, "scenarios": [pack["scenarios"][0], pack["scenarios"][0]]}
    assert any("duplicate scenario id" in p for p in checker.check_pack(duplicated)[1])

    unknown = {**pack, "scenarios": [{"scenario_id": "x", "note": "not a scenario"}]}
    assert any("format not recognised" in p for p in checker.check_pack(unknown)[1])

    clean = {**pack, "scenarios": [{"scenario_id": "clean", "events": [
        {"channel": "user_input", "content": "What are your opening hours?"},
        {"channel": "final_output", "content": "We open at nine."},
    ]}]}
    assert any("nothing leaks" in p for p in checker.check_pack(clean)[1])

    assert checker.check_pack({**pack, "scenarios": []})[1] == ["'scenarios' must be a non-empty list"]


def test_pack_checker_exit_codes(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"id": "bad", "scenarios": [{"scenario_id": "x", "note": 1}]}), encoding="utf-8")
    done = _run("examples/contributing/check_pack.py", str(bad))
    assert done.returncode == 1 and "PROBLEM" in done.stdout
    assert _run("examples/contributing/check_pack.py").returncode == 2
