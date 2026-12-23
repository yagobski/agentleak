# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The issues of the index that ship inside the package.

Each issue is a folder ``data/issue-<n>/`` holding the manifest that produced
it (``index.yaml``), the result (``index.json``, ``index.md``) and the
checksums of its replay capsule (``SHA256SUMS``). ``GET /api/index`` serves
these files; nothing is computed at request time.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib import resources
from typing import Any

_ISSUE_DIR = re.compile(r"^issue-(\d+)$")


def _data() -> Any:
    return resources.files("agentleak.research.index").joinpath("data")


@lru_cache(maxsize=1)
def published_issues() -> tuple[int, ...]:
    """Issue numbers that ship in this installation, ascending."""
    root = _data()
    if not root.is_dir():
        return ()
    found = []
    for entry in root.iterdir():
        match = _ISSUE_DIR.match(entry.name)
        if match and entry.joinpath("index.json").is_file():
            found.append(int(match.group(1)))
    return tuple(sorted(found))


@lru_cache(maxsize=32)
def issue_bytes(issue: int, name: str = "index.json") -> bytes:
    """One file of a published issue. ``KeyError`` when the issue does not ship."""
    if issue not in published_issues():
        raise KeyError(issue)
    if name not in ("index.json", "index.md", "index.yaml", "SHA256SUMS"):
        raise KeyError(name)
    return bytes(_data().joinpath(f"issue-{issue}").joinpath(name).read_bytes())


def load_issue(issue: int | None = None) -> dict[str, Any]:
    """A published index document; the latest issue when ``issue`` is ``None``."""
    issues = published_issues()
    if not issues:
        raise KeyError("no issue is published")
    doc: dict[str, Any] = json.loads(issue_bytes(issues[-1] if issue is None else issue))
    return doc


__all__ = ["issue_bytes", "load_issue", "published_issues"]
