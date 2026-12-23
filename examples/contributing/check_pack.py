# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Check a scenario pack file before proposing it (docs/contributing-packs.md).

    python examples/contributing/check_pack.py examples/contributing/example_pack.json

Thin wrapper around :mod:`agentleak.scenarios.check_pack` (also exposed as
``agentleak scenarios --check FILE``).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from agentleak.scenarios.check_pack import PROVENANCE, _shape, check_pack

__all__ = ["PROVENANCE", "_shape", "check_pack", "main"]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python check_pack.py PACK.json", file=sys.stderr)
        return 2
    pack = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    lines, problems = check_pack(pack)
    for line in lines:
        print(line)
    for problem in problems:
        print(f"PROBLEM {problem}")
    print(f"{len(lines)} scenario(s) checked, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
