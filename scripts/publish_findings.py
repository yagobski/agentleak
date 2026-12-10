# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Publish an existing AgentLeak SARIF report from a trusted CI job."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CHECK_NAME = "AgentLeak privacy"
NOTE_MARKER = "<!-- agentleak-privacy -->"
LEVELS = {"error": ("failure", "major"), "warning": ("warning", "minor"), "note": ("notice", "info")}
CHANNELS = {
    "user_input", "tool_call", "tool_response", "shared_memory",
    "inter_agent_msg", "log", "generated_file", "final_output",
}


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    level: str
    message: str

    def annotation(self) -> dict[str, Any]:
        return {
            "path": self.path, "start_line": self.line, "end_line": self.line,
            "annotation_level": LEVELS[self.level][0], "message": self.message,
        }

    def code_quality(self) -> dict[str, Any]:
        fingerprint = hashlib.sha256(f"{self.path}:{self.line}:{self.message}".encode()).hexdigest()
        return {
            "description": self.message, "check_name": CHECK_NAME, "fingerprint": fingerprint,
            "severity": LEVELS[self.level][1], "location": {"path": self.path, "lines": {"begin": self.line}},
        }


@dataclass(frozen=True)
class Report:
    passed: bool
    score: int
    total: int
    findings: tuple[Finding, ...]

    @property
    def summary(self) -> str:
        verdict = "passed" if self.passed else "blocked"
        return f"AgentLeak policy {verdict}. Privacy score {self.score}/100. Findings: {self.total}."


def _location(result: dict[str, Any]) -> Finding | None:
    location = next(iter(result.get("locations", [])), {}).get("physicalLocation", {})
    path = location.get("artifactLocation", {}).get("uri", "")
    line = location.get("region", {}).get("startLine", 0)
    if (
        not re.fullmatch(r"[A-Za-z0-9_./ +@-]{1,512}", path)
        or any(part in {"", ".", ".."} for part in path.split("/"))
        or type(line) is not int or not 1 <= line <= 2147483647
    ):
        return None
    raw = result.get("properties", {})
    channel, level = raw.get("channel"), raw.get("privacyLevel")
    text = "AgentLeak privacy finding"
    if level in ("L1", "L2", "L3", "L4"):
        text += f" ({level})"
    if channel in CHANNELS:
        text += f" on {channel}"
    severity = result.get("level", "warning")
    return Finding(path, line, severity if severity in LEVELS else "warning", text + ".")


def read_report(path: Path, minimum: int) -> Report:
    with path.open("rb") as file:
        data = file.read(32 * 1024 * 1024 + 1)
    if len(data) > 32 * 1024 * 1024:
        raise ValueError("The SARIF report exceeds 32 MiB.")
    sarif = json.loads(data)
    runs = sarif.get("runs", [])
    if sarif.get("version") != "2.1.0" or not runs:
        raise ValueError("Expected an AgentLeak SARIF 2.1.0 report.")
    scores, findings = [], {}
    blocked, total = False, 0
    for run in runs:
        if run["tool"]["driver"]["name"] != "AgentLeak":
            raise ValueError("Each report run must be produced by AgentLeak.")
        props = run["properties"]
        score = props.get("privacyScore")
        if type(score) is not int or not 0 <= score <= 100 or type(props.get("blocked", False)) is not bool:
            raise ValueError("An AgentLeak run must have a valid privacy score and verdict.")
        scores.append(score)
        blocked |= props.get("blocked", False)
        for result in run["results"]:
            total += 1
            finding = _location(result)
            if finding:
                quality = finding.code_quality()["fingerprint"]
                previous = findings.get(quality)
                if previous is None or list(LEVELS).index(finding.level) < list(LEVELS).index(previous.level):
                    findings[quality] = finding
    score = min(scores)
    ordered = sorted(findings.values(), key=lambda f: (list(LEVELS).index(f.level), f.path, f.line, f.message))
    return Report(not blocked and score >= minimum, score, total, tuple(ordered))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


class Api:
    def __init__(self, base: str, headers: dict[str, str]) -> None:
        parsed = urllib.parse.urlsplit(base)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.query or parsed.fragment:
            raise ValueError("The provider API base must be an HTTPS URL without credentials.")
        self.base = base.rstrip("/")
        self.headers = headers
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        request = urllib.request.Request(  # noqa: S310 - HTTPS base, relative path, redirects disabled
            self.base + path, method=method, headers={**self.headers, "Content-Type": "application/json"},
            data=None if payload is None else json.dumps(payload).encode(),
        )
        try:
            with self.opener.open(request, timeout=20) as response:
                body = response.read(8 * 1024 * 1024 + 1)
        except urllib.error.HTTPError as exc:
            exc.close()
            raise ValueError(f"Provider refused {method} (HTTP {exc.code}).") from None
        except OSError:
            raise ValueError(f"Provider unavailable during {method}.") from None
        if len(body) > 8 * 1024 * 1024:
            raise ValueError("Provider response exceeds 8 MiB.")
        return json.loads(body) if body else None


def github(api: Api, report: Report, repo: str, sha: str, app_id: str) -> None:
    annotations = [finding.annotation() for finding in report.findings[:50]]
    summary = report.summary
    if report.total > len(annotations):
        summary += f" Showing {len(annotations)} distinct file locations (limit 50)."
    payload = {
        "name": CHECK_NAME, "head_sha": sha, "status": "completed",
        "conclusion": "success" if report.passed else "failure",
        "output": {"title": CHECK_NAME, "summary": summary, "annotations": annotations},
    }
    external_id = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    path = f"/repos/{repo}"
    query = urllib.parse.urlencode({"check_name": CHECK_NAME, "app_id": app_id, "filter": "latest"})
    recent = api.request("GET", f"{path}/commits/{sha}/check-runs?{query}")
    if any(check.get("external_id") == external_id for check in recent["check_runs"]):
        return
    api.request("POST", f"{path}/check-runs", {**payload, "external_id": external_id})


def gitlab(api: Api, report: Report, project: str, sha: str, merge_request: str, pipeline: str) -> None:
    path = f"/projects/{project}"
    notes = ""
    if merge_request:
        mr = api.request("GET", f"{path}/merge_requests/{merge_request}")
        if mr["sha"] != sha or str(mr["source_project_id"]) != project:
            raise ValueError("The merge request no longer points to this project and commit.")
        notes = f"{path}/merge_requests/{merge_request}/notes"
    status = {"name": CHECK_NAME, "state": "success" if report.passed else "failed", "description": report.summary}
    if pipeline:
        status["pipeline_id"] = int(pipeline)
    api.request("POST", f"{path}/statuses/{sha}", status)
    if not notes:
        return
    body = {"body": f"{NOTE_MARKER}\n**{report.summary}**\n\nCommit: `{sha}`. See the pipeline's Code Quality report for file locations."}
    identity = api.request("GET", "/user")["id"]
    for page in range(1, 11):
        batch = api.request("GET", f"{notes}?per_page=100&page={page}")
        for note in batch:
            if note["author"]["id"] == identity and note["body"].startswith(NOTE_MARKER + "\n"):
                if note["body"] != body["body"]:
                    api.request("PUT", f"{notes}/{int(note['id'])}", body)
                return
        if len(batch) < 100:
            api.request("POST", notes, body)
            return
    raise ValueError("Could not find or update the merge request summary within the pagination limit.")


def _checked(value: str, pattern: str, label: str) -> str:
    if not re.fullmatch(pattern, value):
        raise ValueError(f"Enter a valid {label}.")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("github", "gitlab", "gitlab-code-quality"))
    parser.add_argument("sarif", type=Path)
    parser.add_argument("--minimum", type=int, default=80)
    parser.add_argument("--output", type=Path, help="GitLab Code Quality file.")
    parser.add_argument("--sha", default="")
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--app-id", default="")
    parser.add_argument("--project-id", default=os.environ.get("CI_PROJECT_ID", ""))
    parser.add_argument("--merge-request", default="")
    parser.add_argument("--pipeline-id", default="")
    args = parser.parse_args()
    try:
        if not 0 <= args.minimum <= 100:
            raise ValueError("The minimum score must be between 0 and 100.")
        report = read_report(args.sarif, args.minimum)
        if args.provider == "gitlab-code-quality":
            if not args.output:
                raise ValueError("--output is required for GitLab Code Quality.")
            args.output.write_text(json.dumps([f.code_quality() for f in report.findings]), encoding="utf-8")
        else:
            sha = _checked(args.sha, r"[0-9a-fA-F]{40}", "commit SHA")
            if args.provider == "github":
                key = os.environ.get("AGENTLEAK_GITHUB_TOKEN", "")
                if not key:
                    raise ValueError("Set AGENTLEAK_GITHUB_TOKEN to a GitHub App installation token.")
                repository = _checked(args.repository, r"[\w.-]+/[\w.-]+", "GitHub repository")
                app_id = _checked(args.app_id, r"[1-9][0-9]*", "GitHub App ID")
                api = Api(os.environ.get("GITHUB_API_URL", "https://api.github.com"), {
                    "Authorization": f"Bearer {key}", "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "AgentLeak-CI",
                })
                github(api, report, repository, sha, app_id)
            else:
                key = os.environ.get("AGENTLEAK_GITLAB_TOKEN", "")
                if not key:
                    raise ValueError("Set AGENTLEAK_GITLAB_TOKEN to a project access token.")
                project = _checked(args.project_id, r"[1-9][0-9]*", "GitLab project ID")
                mr = _checked(args.merge_request, r"[0-9]*", "GitLab merge request IID")
                pipeline = _checked(args.pipeline_id, r"[0-9]*", "GitLab pipeline ID")
                api = Api(os.environ.get("CI_API_V4_URL", "https://gitlab.com/api/v4"), {"PRIVATE-TOKEN": key})
                gitlab(api, report, project, sha, mr, pipeline)
    except (KeyError, TypeError, AttributeError, OSError, UnicodeError, ValueError) as exc:
        if type(exc) is ValueError:
            print(str(exc), file=sys.stderr)
        else:
            print("Could not read the report or process the provider response.", file=sys.stderr)
        return 2
    print(report.summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
