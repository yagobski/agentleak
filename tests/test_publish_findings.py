# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

SPEC = importlib.util.spec_from_file_location(
    "publish_findings", Path(__file__).resolve().parents[1] / "scripts" / "publish_findings.py",
)
assert SPEC is not None and SPEC.loader is not None
publish = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = publish
SPEC.loader.exec_module(publish)


def _finding(path: str, level: str = "error") -> dict:
    return {
        "message": {"text": "private-marker"},
        "level": level,
        "properties": {"channel": "tool_call", "privacyLevel": "L3", "target": "private-marker"},
        "locations": [{"physicalLocation": {"artifactLocation": {"uri": path},
                                            "region": {"startLine": 17, "snippet": {"text": "private-marker"}}}}],
    }


def test_report_artifact_filters_content_and_unsafe_locations(tmp_path):
    path = tmp_path / "scan.sarif"
    path.write_text(json.dumps({"version": "2.1.0", "runs": [{
        "tool": {"driver": {"name": "AgentLeak"}},
        "properties": {"privacyScore": 92, "blocked": True},
        "results": [_finding("app.py", "note"), _finding("app.py"), _finding("../outside.py"), _finding("/x")],
    }]}), encoding="utf-8")

    report = publish.read_report(path, 80)
    assert not report.passed and report.total == 4
    assert len(report.findings) == 1
    quality = report.findings[0].code_quality()
    assert quality["severity"] == "major"
    assert quality["location"] == {"path": "app.py", "lines": {"begin": 17}}
    assert "private-marker" not in str(quality)


def test_github_creates_annotations_and_skips_exact_retry():
    api = Mock()
    sha = "a" * 40
    finding = publish.Finding("app.py", 17, "error", "AgentLeak privacy finding (L3).")
    report = publish.Report(False, 23, 55, (finding,))
    api.request.return_value = {"check_runs": []}
    publish.github(api, report, "org/repo", sha, "11")
    method, path, payload = api.request.call_args.args
    assert (method, path) == ("POST", "/repos/org/repo/check-runs")
    assert payload["head_sha"] == sha and payload["conclusion"] == "failure"
    assert payload["output"]["annotations"] == [finding.annotation()]
    assert "55" in payload["output"]["summary"]
    api.reset_mock()
    api.request.return_value = {"check_runs": [{"external_id": payload["external_id"]}]}
    publish.github(api, report, "org/repo", sha, "11")
    assert api.request.call_count == 1
    assert "app_id=11" in api.request.call_args.args[1]


def test_gitlab_updates_its_own_note_and_rejects_a_changed_head():
    api = Mock()
    sha = "a" * 40
    report = publish.Report(True, 100, 0, ())
    api.request.side_effect = [
        {"sha": sha, "source_project_id": 12}, None, {"id": 90},
        [{"id": 1, "author": {"id": 31}, "body": publish.NOTE_MARKER + "\nwrong author"},
         {"id": 3, "author": {"id": 90}, "body": publish.NOTE_MARKER + "\nprevious report"}], None,
    ]
    publish.gitlab(api, report, "12", sha, "6", "5")
    calls = [call.args for call in api.request.call_args_list]
    assert calls[1][1] == f"/projects/12/statuses/{sha}"
    assert calls[1][2]["state"] == "success" and calls[1][2]["pipeline_id"] == 5
    assert calls[-1][:2] == ("PUT", "/projects/12/merge_requests/6/notes/3")

    api.reset_mock()
    api.request.side_effect = [{"sha": "b" * 40, "source_project_id": 12}]
    with pytest.raises(ValueError, match="no longer"):
        publish.gitlab(api, report, "12", sha, "6", "5")
    assert api.request.call_count == 1
