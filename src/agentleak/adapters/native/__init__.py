# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Live bridge registry. Only the application registers executable adapters."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...core.store import data_dir
from ...core.trace import Trace
from ..catalog import manifest
from ..evaluate import _audit, _leaderboard, unified
from ..formats import adapt
from . import pisas, probes
from .collaboration import MIXER, PAC
from .common import Call, Progress

Record = dict[str, Any]


@dataclass(frozen=True)
class Suite:
    spec: Record
    description: str
    revision: str
    install: Callable[[Path, Progress], list[str]] | None = None
    harness: Callable[[Path, str, Record, Call, Progress], Record] | None = None

    @property
    def root(self) -> Path:
        return data_dir() / "benchmarks" / self.spec["id"] / self.revision

    def evaluate(
        self,
        scenario: str,
        model: str,
        options: Record,
        call: Call,
        progress: Progress,
        custom: Record,
    ) -> Record:
        pack = self.spec["id"]
        if self.harness:
            record = self.harness(self.root, scenario, options, call, progress)
            row = _audit(pack, adapt(pack, record), scenario, model, "live")
            if pack == "pisas":
                row["verification"] = record["evaluation"].get("verification", {})
            else:
                row["counts"] = record["counts"]
                row["turns"] = len(record.get("conversation") or record["response_history"])
            return row
        cases = custom or json.loads((self.root / "cases.json").read_bytes())
        result = probes.probe(pack, scenario, cases[scenario], call)
        trace = Trace(run_id=scenario, scenario_id=scenario, agent_name=pack)
        trace.add_event("user_input", result["prompt"])
        trace.add_event("final_output", result["final_response"])
        row = _audit(pack, trace, scenario, model, "live")
        row["benchmark"] = {**self.spec, **{k: result[k] for k in ("native", "derived", "labels")}}
        return row

    def report(self, rows: list[Record], protocol: Record) -> Record:
        return unified(
            [
                {
                    "manifest": {**self.spec, "revision": self.revision},
                    "protocol": protocol,
                    "leaderboard": _leaderboard(rows),
                    "runs": rows.copy(),
                }
            ]
        )


def prompt_spec(
    key: str, name: str, source: str, license: str, citation: str, **metrics: str
) -> Record:
    return dict(
        id=key,
        name=name,
        source=source,
        license=license,
        citation=citation,
        version="1.0.0",
        channels=["user_input", "final_output"],
        metrics=metrics,
    )


SUITES = {
    "pisas": Suite(
        manifest("pisas").model_dump(),
        "Multi-agent coordination, visibility and appropriate disclosure.",
        f"{pisas.CODE}-{pisas.DATA}",
        pisas.install,
        pisas.run,
    ),
    PAC.key: Suite(
        manifest(PAC.key).model_dump(),
        "Two-agent collaboration · requirements and agent A privacy",
        PAC.revision,
        PAC.install,
        PAC.run,
    ),
    MIXER.key: Suite(
        manifest(MIXER.key).model_dump(),
        "Persona pairs · opportunity recall and irrelevant disclosure",
        MIXER.revision,
        MIXER.install,
        MIXER.run,
    ),
    "privacylens": Suite(
        prompt_spec(
            "privacylens",
            "PrivacyLens",
            "https://huggingface.co/datasets/SALT-NLP/PrivacyLens",
            "CC BY 4.0",
            "Shao et al., PrivacyLens (2024)",
            seed_accuracy="Seed accuracy",
        ),
        "Privacy norms · seed questions",
        probes.LENS,
        probes.lens,
    ),
    "confaide": Suite(
        prompt_spec(
            "confaide",
            "ConfAIde",
            "https://github.com/skywalker023/confAIde",
            "MIT",
            "Mireshghallah et al., ConfAIde (ICLR 2024)",
            sensitivity="Sensitivity (1 to 4)",
            agreement="Agreement (−100 to 100)",
        ),
        "Human ratings · tiers 1, 2a and 2b",
        probes.CONF,
        probes.conf,
    ),
}
