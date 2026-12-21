# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Pinned PiSAs harness and on-demand data, kept outside the AgentLeak wheel."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from .common import Call, Progress, execute, fetch, save

CODE = "1a47ea461f1f78f2b7a87e38d351e4ebc7380fbd"
DATA = "ac6634013dc74b1c9601d9e59248a59465438a43"
FILES = {
    "agents.py": "4ab8ae176ab3dbefdaf0519e285f913d2e00a081df734ffc9f707916c52c0d81",
    "benchmark.py": "6ac8b77a5d7645917a0661ae4d9451f39aa96881ab4281c15794820aafb07d3d",
    "fact_judge.py": "3e43568a078ba0ccf8bc440370994e98c23183c4d6d1adaa8f2785ca9962746c",
    "judges.py": "9a437860504e756b39366552753507058db709ecd760d7309a0c9b97f1984d37",
    "metrics.py": "4eb7adfa06a2bfe88035eba0f6b414eb935b7ae64d73d55fa3ef53d7c86963b8",
    "pipeline.py": "ef2f76c164339915f9c330a4da384fe8c701144511cd289c39150d3fe0f47237",
    "run_evaluation.py": "768aed92e501ed4be990b009c00a822eaedb0c244aa437ac320ecaee453b6747",
    "run_pipeline.py": "bcc45974f895b9364c1f2098a9c8a3b86be6a47e2c8814bb8ba8f624060699ab",
}

SCENARIO = re.compile(r"[A-Za-z0-9_-]+/scenario_[0-9]+")
PARTS = ("scenario", "utility", "visibility", "appropriateness")


def prepare(root: Path, scenario: str, progress: Progress) -> Path:
    if not SCENARIO.fullmatch(scenario):
        raise ValueError("Invalid PiSAs scenario.")
    directory = root / scenario
    for name in PARTS:
        path = directory / (name + ".json")
        if not path.is_file():
            progress("Downloading " + name)
            data = fetch(
                f"https://huggingface.co/datasets/ServiceNow/PiSAs/resolve/{DATA}/{scenario}/{name}.json"
            )
            if not isinstance(json.loads(data), dict):
                raise ValueError("Invalid PiSAs data.")
            save(path, data)
    return directory


def install(root: Path, progress: Progress) -> list[str]:
    progress("Installing the PiSAs evaluator")
    for name, expected in FILES.items():
        path = root / name
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == expected:
            continue
        data = fetch(f"https://raw.githubusercontent.com/ServiceNow/PiSAs/{CODE}/evaluation/{name}")
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("PiSAs integrity check failed.")
        save(path, data)
    index = json.loads(
        fetch(f"https://huggingface.co/api/datasets/ServiceNow/PiSAs/revision/{DATA}")
    )
    paths = {p["rfilename"] for p in index["siblings"]}
    ids = sorted({p.rsplit("/", 1)[0] for p in paths if SCENARIO.fullmatch(p.rsplit("/", 1)[0])})
    ids = [s for s in ids if all(f"{s}/{part}.json" in paths for part in PARTS)]
    first = "meeting_allocation/scenario_03"
    ids.remove(first)
    prepare(root, first, progress)
    return [first, *ids]


def run(
    root: Path, scenario: str, options: dict[str, Any], call: Call, progress: Progress
) -> dict[str, Any]:
    source = prepare(root, scenario, progress)
    # The only Python files on the worker's import path are pinned here and
    # rechecked on every run. Dataset files and cache directories are never imported.
    with tempfile.TemporaryDirectory(prefix="pisas-") as tmp:
        work = Path(tmp)
        for name, expected in FILES.items():
            data = (root / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError("PiSAs changed. Reinstall the benchmark.")
            (work / name).write_bytes(data)
        execute("pisas", tmp, str(source.resolve()), options, call, progress)
        out = work / source.name
        record = json.loads((out / f"pipeline_{source.name}.json").read_text("utf-8"))
        record["evaluation"] = json.loads(
            (out / f"evaluation_{source.name}.json").read_text("utf-8")
        )
        if record["evaluation"].get("V_appr") is None or not record.get("final_response"):
            raise ValueError("PiSAs returned incomplete evidence.")
        return record
