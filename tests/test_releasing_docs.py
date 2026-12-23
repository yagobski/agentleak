# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The commands in ``docs/releasing.md`` match the repository layout and CI."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELEASING = (ROOT / "docs" / "releasing.md").read_text(encoding="utf-8")
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def test_files_opened_during_a_release_exist():
    edit_lines = re.findall(r"^\$EDITOR (.+)$", RELEASING, flags=re.MULTILINE)
    assert edit_lines
    missing = [path for line in edit_lines for path in line.split() if not (ROOT / path).is_file()]
    assert missing == []


def test_local_gate_runs_the_same_lint_and_type_check_as_ci():
    ci_commands = re.findall(r"run: ((?:ruff|mypy) .+)$", CI, flags=re.MULTILINE)
    assert {command.split()[0] for command in ci_commands} == {"ruff", "mypy"}

    gate = re.search(r"^pytest && .+$", RELEASING, flags=re.MULTILINE)
    assert gate is not None
    assert gate.group().split(" && ")[1:] == ci_commands
