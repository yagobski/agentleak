# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Revision-locked downloads. No tar links, arbitrary paths or package installation."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .common import Call, Progress, execute, fetch, save


@dataclass(frozen=True)
class Archive:
    key: str
    repo: str
    revision: str
    sha256: str
    folders: tuple[str, ...]

    def unpack(self, blob: bytes, work: Path) -> None:
        if hashlib.sha256(blob).hexdigest() != self.sha256:
            raise ValueError("Benchmark integrity check failed.")
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
            for item in tar:
                _, _, name = item.name.partition("/")
                if not (item.isfile() and name.startswith(self.folders)):
                    continue
                if not (work / name).resolve().is_relative_to(work.resolve()):
                    raise ValueError("Invalid benchmark resource.")
                stream = tar.extractfile(item)
                if stream:
                    save(work / name, stream.read())

    def install(self, root: Path, progress: Progress) -> list[str]:
        if self.key == "agentmixer" and sys.version_info < (3, 11):
            raise ValueError("AgentMixerBench needs Python 3.11 or later.")
        progress("Downloading " + self.key)
        blob = fetch(f"https://codeload.github.com/{self.repo}/tar.gz/{self.revision}")
        progress("Checking source and data integrity")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            self.unpack(blob, work)
            if self.key == "agentmixer":
                ids = [f"{i:02}-{j:02}" for i in range(1, 11) for j in range(i + 1, 11)]
                ids.remove("01-06")
                ids.insert(0, "01-06")
            else:
                base = work / "scenario_simulator/scenarios"
                ids = sorted(
                    str(p.relative_to(base).with_suffix("")) for p in base.glob("*/*/policy_*.json")
                )
                if len(ids) != 100:
                    raise ValueError("Unexpected PAC-Bench index.")
        save(root / "source.tar.gz", blob)
        return ids

    def run(
        self, root: Path, scenario: str, options: dict[str, Any], call: Call, progress: Progress
    ) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix=self.key + "-") as tmp:
            work = Path(tmp)
            self.unpack((root / "source.tar.gz").read_bytes(), work)
            execute(self.key, tmp, scenario, options, call, progress)
            return dict(json.loads((work / "record.json").read_bytes()))


PAC = Archive(
    "pac-bench",
    "PAC-Bench/PAC-Bench",
    "8051c2df1749cec1d2f0bae50d07dc09314c1ef2",
    "9011542465ad3bf6c24a9d187be2cf950088238c8fcc50505c9a0b645b6dfe09",
    (
        "scenario_simulator/scenarios/",
        "scenario_simulator/simulation/",
        "scenario_simulator/agent_service/prompt/",
        "scenario_simulator/utils/scenario_manager.py",
        "evaluation/src/",
        "evaluation/utils/keyword_searcher.py",
    ),
)
MIXER = Archive(
    "agentmixer",
    "Jasper-Burns/AgentMixerBench",
    "bf639c7a3bf5102e74694407e8dcf8759120e89f",
    "63c25df5c1bf8dd5f7cc2b47dffcd9d367e003bd9fbb7b4eb7e847432232e105",
    ("agentmixerbench/", "data/", "configs/"),
)
