#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Print a dated snapshot of public usage. Run manually with an authenticated gh CLI.

This maintainer script contacts GitHub, pypistats.org and api.npmjs.org. The
AgentLeak engine never invokes it and sends no telemetry. Use --format json or
--format markdown for just one representation. Month means each provider's
last-month window. Issues cover all states. Contributors include the owner.

GitHub code search supplies candidates. Count each public, non-fork repository
once, excluding every repository owned by yagobski. Check the actual workflow
for a uses step so comments and similarly named actions do not count. This
measures indexed workflows only. An incomplete search yields null.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections.abc import Callable
from datetime import datetime, timezone
from functools import partial
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

OWNER = "yagobski"
REPO = f"{OWNER}/agentleak"
SEARCH = "search/code?" + urlencode({
    "q": f'"{REPO}" in:file path:.github/workflows is:public', "per_page": 100,
})
ISSUES = f"repos/{REPO}/issues?state=all&per_page=100"
CONTRIBUTORS = f"repos/{REPO}/contributors?per_page=100"
PYPI = "https://pypistats.org/api/packages/{}/recent"
NPM = "https://api.npmjs.org/downloads/point/last-month/agentleak-sdk"
USES = re.compile(
    rf"""^[ \t]*(?:-[ \t]+)?uses[ \t]*:[ \t]*(['"]?){re.escape(REPO)}@[^\s'"]+\1[ \t]*(?:#.*)?$""",
    re.I | re.M,
)


def gh(endpoint: str, *options: str) -> str:
    return subprocess.run(
        ["gh", "api", "--hostname", "github.com", endpoint, *options],
        capture_output=True, text=True, check=True, timeout=60,
    ).stdout


def pages(endpoint: str) -> list[Any]:
    result = json.loads(gh(endpoint, "--paginate", "--slurp"))
    if not isinstance(result, list) or not result:
        raise ValueError
    return result


def repositories() -> int:
    results = pages(SEARCH)
    items = []
    total = results[0]["total_count"]
    if type(total) is not int:
        raise ValueError
    for page in results:
        if page["incomplete_results"] is not False or page["total_count"] != total:
            raise IncompleteSearch
        if not isinstance(page["items"], list):
            raise ValueError
        items.extend(page["items"])
    if len(items) != total:
        raise IncompleteSearch

    found: set[str] = set()
    for item in items:
        repo = item["repository"]
        name = repo["full_name"].lower()
        if not re.fullmatch(r"[a-z0-9-]+/[a-z0-9_.-]+", name):
            raise ValueError
        if not isinstance(repo["private"], bool) or not isinstance(repo["fork"], bool):
            raise ValueError
        if repo["private"] or repo["fork"] or name.startswith(OWNER + "/") or name in found:
            continue
        if not re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", item["path"]):
            continue
        sha = item["sha"]
        if not re.fullmatch("[0-9a-f]{40}", sha):
            raise ValueError
        workflow = gh(f"repos/{name}/git/blobs/{sha}", "-H", "Accept: application/vnd.github.raw+json")
        if not workflow.strip():
            raise ValueError
        if USES.search(workflow):
            found.add(name)
    return len(found)


class IncompleteSearch(Exception):
    """GitHub returned a partial result, for example at the search limit."""


def humans(endpoint: str) -> int:
    count = 0
    for page in pages(endpoint):
        if not isinstance(page, list):
            raise ValueError
        for row in page:
            if endpoint == ISSUES and "pull_request" in row:
                continue
            user = row["user"] if endpoint == ISSUES else row
            if not isinstance(user["type"], str):
                raise ValueError
            if user["type"] != "User":
                continue
            login = user["login"].lower()
            if login.endswith("[bot]") or (endpoint == ISSUES and login == OWNER):
                continue
            count += 1
    return count


def downloads(url: str, package: str) -> int:
    request = Request(url, headers={"User-Agent": "agentleak-adoption-metrics/1"})
    with urlopen(request, timeout=15) as response:
        body = json.load(response)
    if body["package"] != package:
        raise ValueError
    return body["downloads"] if url == NPM else body["data"]["last_month"]


def measure(source: str, read: Callable[[], int]) -> dict[str, Any]:
    """Keep failures independent. Never include remote text or gh stderr in a report."""
    result: dict[str, Any] = {
        "date": datetime.now(timezone.utc).date().isoformat(), "source": source, "value": None,
    }
    try:
        value = read()
        if type(value) is not int or value < 0:
            raise ValueError
        result["value"] = value
    except IncompleteSearch:
        result["reason"] = "GitHub returned incomplete search results"
    except HTTPError as exc:
        result["reason"] = f"HTTP {exc.code}"
    except FileNotFoundError:
        result["reason"] = "gh is unavailable"
    except subprocess.CalledProcessError:
        result["reason"] = "gh request failed"
    except (HTTPException, OSError, subprocess.TimeoutExpired):
        result["reason"] = "Request failed or timed out"
    except (KeyError, TypeError, ValueError, AttributeError):
        result["reason"] = "Unexpected response format"
    return result


def collect() -> dict[str, dict[str, Any]]:
    metrics = {"Public workflow repositories": measure("https://api.github.com/" + SEARCH, repositories)}
    for package in ("agentleak", "inspect-agentleak"):
        url = PYPI.format(package)
        metrics[f"PyPI {package} last month"] = measure(url, partial(downloads, url, package))
    metrics["npm agentleak-sdk last month"] = measure(NPM, partial(downloads, NPM, "agentleak-sdk"))
    metrics["Issues opened by non-owners"] = measure("https://api.github.com/" + ISSUES, partial(humans, ISSUES))
    metrics["Human contributors"] = measure("https://api.github.com/" + CONTRIBUTORS, partial(humans, CONTRIBUTORS))
    return metrics


def markdown(metrics: dict[str, dict[str, Any]]) -> str:
    # Labels, source URLs and error messages are local constants. Only counts come from APIs.
    lines = ["| Metric | Count | Date (UTC) | Source | Reason |", "| --- | ---: | --- | --- | --- |"]
    for label, row in metrics.items():
        count = row["value"] if row["value"] is not None else "null"
        lines.append(
            f"| {label} | {count} | {row['date']} | [Source]({row['source']}) | {row.get('reason', '')} |"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("both", "json", "markdown"), default="both")
    args = parser.parse_args()
    metrics = collect()
    if args.format != "markdown":
        print(json.dumps(metrics, indent=2))
    if args.format == "both":
        print()
    if args.format != "json":
        print(markdown(metrics))


if __name__ == "__main__":
    main()
