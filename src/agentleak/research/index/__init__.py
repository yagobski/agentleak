# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The public AgentLeak index: a replayable table others can cite.

``agentleak index build --manifest index.yaml -o out/`` measures every subject
of a manifest with the ``agentleak bench`` runner and writes ``index.json``,
``index.md`` and a replay capsule. The issues under ``data/`` ship with the
package and are served by ``GET /api/index``. See ``docs/index.md``.
"""

from .build import IndexBuild, VerifyResult, build_index, verify_index
from .defenses import DEFENSE_TYPES, DefenseError, build_transform
from .manifest import SCHEMA, IndexManifest, Subject
from .published import issue_bytes, load_issue, published_issues

__all__ = [
    "DEFENSE_TYPES",
    "SCHEMA",
    "DefenseError",
    "IndexBuild",
    "IndexManifest",
    "Subject",
    "VerifyResult",
    "build_index",
    "build_transform",
    "issue_bytes",
    "load_issue",
    "published_issues",
    "verify_index",
]
