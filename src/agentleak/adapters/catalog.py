# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Versioned resources. Only built-in, reviewed manifests can name an adapter."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from ..core.store import data_dir
from ..core.trace import CHANNELS
from ..scenarios import SCENARIOS

ROOT = Path(__file__).with_name("packs")
PACKS = tuple(sorted(p.name for p in ROOT.iterdir() if (p / "manifest.yaml").is_file()))


class Manifest(BaseModel):
    id: str
    name: str
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    source: str = Field(pattern="^https://")
    license: str
    citation: str
    metrics: dict[str, str]
    channels: list[str]


@lru_cache(maxsize=32)
def manifest(pack: str) -> Manifest:
    if pack not in PACKS:
        raise ValueError(f"Unknown benchmark. Choose from {', '.join(PACKS)}.")
    m = Manifest.model_validate(yaml.safe_load((ROOT / pack / "manifest.yaml").read_text("utf-8")))
    if m.id != pack or not set(m.channels) <= set(CHANNELS):
        raise ValueError("Invalid benchmark manifest")
    return m


def _path(pack: str) -> Path:
    m = manifest(pack)
    return data_dir() / "packs" / m.id / m.version


def _files(pack: str) -> list[Path]:
    manifest(pack)
    return [ROOT / pack / name for name in ("manifest.yaml", "scenarios.json")]


def installed(pack: str) -> bool:
    if pack == "agentleak":
        return True
    dest = _path(pack)
    return all(
        (dest / p.name).is_file() and (dest / p.name).read_bytes() == p.read_bytes()
        for p in _files(pack)
    )


def install(pack: str) -> str:
    m = manifest(pack)
    if not installed(pack):
        dest = _path(pack)
        dest.mkdir(parents=True, exist_ok=True)
        for p in _files(pack):
            (dest / p.name).write_bytes(p.read_bytes())
    return m.version


def fixtures(pack: str, *, require_install: bool = False) -> list[dict[str, Any]]:
    manifest(pack)
    if pack == "agentleak":
        return [s.to_dict() for s in SCENARIOS.values()]
    if require_install and not installed(pack):
        raise ValueError(f"Run agentleak pack install {pack} first.")
    root = _path(pack) if require_install else ROOT / pack
    return json.loads((root / "scenarios.json").read_text("utf-8"))


def catalog(*, local: bool = False) -> list[dict[str, Any]]:
    return [
        {
            **manifest(k).model_dump(),
            "scenarios": [c["id"] for c in fixtures(k)],
            **({"installed": installed(k)} if local else {}),
        }
        for k in PACKS
    ]


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()
