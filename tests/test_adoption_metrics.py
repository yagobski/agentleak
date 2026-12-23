# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Small offline response samples for the maintainer snapshot."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from datetime import date
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request

import pytest

from scripts import adoption_metrics as metrics

OWNER = {"login": "Yagobski", "type": "User"}
HUMAN = {"login": "reader", "type": "User"}
BOT = {"login": "automation", "type": "Bot"}
SAMPLES = {
    metrics.ISSUES: [
        [{"user": OWNER}, {"user": HUMAN, "pull_request": {}}, {"user": BOT}],
        [{"user": HUMAN}, {"user": HUMAN}],
    ],
    metrics.CONTRIBUTORS: [[OWNER, BOT], [HUMAN, {"login": "ci[bot]", "type": "User"}]],
}
DOWNLOADS = {
    metrics.PYPI.format("agentleak"): {"package": "agentleak", "data": {"last_month": 93, "last_week": 5}},
    metrics.PYPI.format("inspect-agentleak"): {"package": "inspect-agentleak", "data": {"last_month": 0}},
    metrics.NPM: {"package": "agentleak-sdk", "downloads": 12, "start": "2026-11-20", "end": "2026-12-19"},
}


def hit(name: str, path: str = "ci.yml", **flags: bool) -> dict[str, Any]:
    return {
        "repository": {"full_name": name, "private": False, "fork": False, **flags},
        "sha": "a" * 40, "path": ".github/workflows/" + path,
    }


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    items = [
        hit("Yagobski/other"), hit("org/private", private=True), hit("org/fork", fork=True),
        hit("org/docs", "test.txt"), hit("org/docs", "sub/ci.yml"),
        hit("Org/first"), hit("org/first", "other.yaml"), hit("org/second"), hit("org/mention"),
    ]
    workflows = {
        "first": '    - uses: "yagobski/agentleak@main"  # check',
        "second": "  uses: yagobski/agentleak@v1\n",
        "mention": "# uses: yagobski/agentleak@v1\n  uses: yagobski/agentleak-extra@v1",
    }

    def run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert cmd[:4] == ["gh", "api", "--hostname", "github.com"]
        assert kwargs["check"] and kwargs["timeout"] > 0
        endpoint = cmd[4]
        if "/git/blobs/" in endpoint:
            assert cmd[5:] == ["-H", "Accept: application/vnd.github.raw+json"]
            repo = endpoint.split("/")[2]
            assert repo in workflows
            output = workflows.pop(repo)
        else:
            assert cmd[5:] == ["--paginate", "--slurp"]
            if endpoint == metrics.SEARCH:
                output = json.dumps([
                    {"incomplete_results": False, "total_count": len(items), "items": page}
                    for page in (items[:6], items[6:])
                ])
            else:
                output = json.dumps(SAMPLES[endpoint])
        return subprocess.CompletedProcess(cmd, 0, stdout=output)

    def urlopen(request: Request, timeout: int) -> io.BytesIO:
        assert timeout > 0
        return io.BytesIO(json.dumps(DOWNLOADS[request.full_url]).encode())

    monkeypatch.setattr(metrics.subprocess, "run", run)
    monkeypatch.setattr(metrics, "urlopen", urlopen)


@pytest.mark.parametrize("fmt", ["both", "json", "markdown"])
def test_output(fmt: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["script"] if fmt == "both" else ["script", "--format", fmt]
    monkeypatch.setattr(sys, "argv", argv)
    metrics.main()
    output = capsys.readouterr().out
    if fmt != "markdown":
        report, end = json.JSONDecoder().raw_decode(output)
        assert [row["value"] for row in report.values()] == [2, 93, 0, 12, 2, 2]
        for row in report.values():
            assert date.fromisoformat(row["date"]) and row["source"].startswith("https://")
            assert "reason" not in row
        output = output[end:].strip()
    if fmt != "json":
        assert output.count("[Source](") == 6
        assert "PyPI inspect-agentleak last month | 0 |" in output
    else:
        assert not output


@pytest.mark.parametrize("page", [
    {"incomplete_results": True, "items": [], "total_count": 0},
    {"incomplete_results": False, "items": [], "total_count": 1001},
    {"items": []}, {}, None,
])
def test_truncated_or_invalid_search(page: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(metrics, "pages", lambda endpoint: [page])
    result = metrics.measure("github", metrics.repositories)
    assert result["value"] is None and result["reason"]


def test_unavailable_sources_are_independent(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_gh(endpoint: str, *args: str) -> str:
        if endpoint == metrics.ISSUES:
            raise FileNotFoundError
        if endpoint == metrics.SEARCH:
            raise subprocess.TimeoutExpired("gh", 60)
        raise subprocess.CalledProcessError(1, "gh", stderr="private | <markup>")

    def fail_http(request: Request, timeout: int) -> io.BytesIO:
        if request.full_url == metrics.NPM:
            raise HTTPError(metrics.NPM, 429, "private | <markup>", None, None)
        if "inspect-agentleak" in request.full_url:
            return io.BytesIO(b'{"package":"inspect-agentleak","data":{"last_month":false}}')
        return io.BytesIO(json.dumps(DOWNLOADS[request.full_url]).encode())

    monkeypatch.setattr(metrics, "gh", fail_gh)
    monkeypatch.setattr(metrics, "urlopen", fail_http)
    rows = metrics.collect()
    assert rows["PyPI agentleak last month"]["value"] == 93
    assert sum(row["value"] is None and bool(row["reason"]) for row in rows.values()) == 5
    table = metrics.markdown(rows)
    assert table.count("| null |") == 5 and "HTTP 429" in table
    assert "private" not in table + json.dumps(rows)


def test_truncated_download_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    from http.client import IncompleteRead

    def truncated(request: Request, timeout: int) -> io.BytesIO:
        raise IncompleteRead(b"partial")

    monkeypatch.setattr(metrics, "urlopen", truncated)
    row = metrics.collect()["npm agentleak-sdk last month"]
    assert row["value"] is None and row["reason"]


def test_empty_workflow_response_does_not_count_as_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    page = {"incomplete_results": False, "total_count": 1, "items": [hit("org/test")]}
    monkeypatch.setattr(metrics, "pages", lambda endpoint: [page])
    monkeypatch.setattr(metrics, "gh", lambda *args: "")
    row = metrics.measure("github", metrics.repositories)
    assert row["value"] is None and row["reason"]
