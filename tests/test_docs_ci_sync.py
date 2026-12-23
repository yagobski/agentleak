# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Keep contributor docs aligned with the CI workflow checks."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_docs_quote_the_ci_coverage_threshold_and_lint_command() -> None:
    ci_yml = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    match = re.search(r"--cov-fail-under=(\d+)", ci_yml)
    assert match is not None, "ci.yml should define --cov-fail-under"
    threshold = match.group(1)

    contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    pr_template = (ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8")

    assert f"at or above {threshold}%" in contributing
    assert f"≥{threshold}% coverage" in agents
    assert "ruff check ." in contributing
    assert "ruff check ." in agents
    assert "ruff check ." in pr_template
