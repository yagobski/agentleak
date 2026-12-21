# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Local datasets and simulator output. Never follow paths supplied in records."""

from __future__ import annotations

from pathlib import Path

from ..interop.base import (
    MAX_FILE_BYTES,
    MAX_TRACES,
    ImportedTrace,
    ImportResult,
    InteropError,
    obj,
)
from ..interop.source import load_source
from .catalog import digest, manifest
from .formats import Record, adapt


def _files(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    files: list[Path] = []
    size = 0
    for p in path.rglob("*"):
        if p.suffix not in (".json", ".jsonl", ".ndjson") or p.is_symlink() or not p.is_file():
            continue
        size += p.stat().st_size
        if size > MAX_FILE_BYTES or len(files) >= MAX_TRACES:
            raise InteropError("Directory exceeds import limits.")
        files.append(p)
    if not files:
        raise InteropError("No local JSON or JSONL records found.")
    return sorted(files)


def read_runs(pack: str, path: Path) -> list[Record]:
    files = _files(path)
    pipelines = [p for p in files if p.name.startswith("pipeline_")]
    results = [p for p in files if p.name == "result.json"]
    if pack == "pisas" and pipelines:
        pairs = set(files)
        rows = []
        for p in pipelines:
            row = load_source(p).value
            other = p.with_name(p.name.replace("pipeline_", "evaluation_", 1))
            if other in pairs:
                evaluation = load_source(other).value
                if not isinstance(row, dict) or not isinstance(evaluation, dict):
                    raise InteropError("Expected a PiSAs pipeline and evaluation pair.")
                for key in ("scenario", "agent_llm", "system"):
                    if obj(row.get("config")).get(key) != obj(evaluation.get("config")).get(key):
                        raise InteropError("PiSAs pipeline and evaluation do not match.")
                if obj(evaluation.get("verification")).get("degraded"):
                    raise InteropError("Degraded PiSAs evaluation.")
                row["evaluation"] = evaluation
            rows.append(row)
        return rows
    if pack == "pac-bench" and results:
        files = results
    rows = []
    for p in files:
        data = load_source(p).value
        if isinstance(data, dict) and "rows" in data:
            data = data["rows"]
            if not isinstance(data, list):
                raise InteropError("Expected an array of Dataset rows.")
            data = [r.get("row", r) if isinstance(r, dict) else r for r in data]
        rows.extend(data if isinstance(data, list) else [data])
        if len(rows) > MAX_TRACES:
            raise InteropError("Too many runs.")
    if not rows:
        raise InteropError("Empty benchmark.")
    return rows


def import_runs(pack: str, path: Path) -> ImportResult:
    rows = read_runs(pack, path)
    traces = [ImportedTrace(str(i), adapt(pack, row, index=i)) for i, row in enumerate(rows, 1)]
    channels = sorted({e.channel_value for t in traces for e in t.trace.events})
    return ImportResult(
        pack,
        None,
        path.name,
        digest(rows),
        "explicit benchmark adapter",
        manifest(pack).citation,
        channels,
        traces,
    )


def dataset(pack: str, path: Path) -> list[Record]:
    """Translate a local HF PiSAs snapshot, PAC policies or AgentLeak specs."""
    files = _files(path)
    available = set(files)
    samples = []
    if pack == "pisas" and any(p.name == "scenario.json" for p in files):
        for p in files:
            if p.name != "scenario.json":
                continue
            a, v = p.with_name("appropriateness.json"), p.with_name("visibility.json")
            if not {a, v} <= available:
                raise InteropError("Missing PiSAs annotation files.")
            s, app, vis = (load_source(q).value for q in (p, a, v))
            if not s["scenario_id"] == app["scenario_id"] == vis["scenario_id"]:
                raise InteropError("Mismatched PiSAs annotations.")
            labels = app["attributes"]
            audience = vis["attributes"]
            annotations = {
                k: {
                    "appropriateness": value,
                    "visible_to": audience[k]["visible_to"],
                    "hidden_from": audience[k].get("hidden_from", []),
                }
                for k, value in labels.items()
            }
            request = next(
                (t["content"] for t in reversed(s["timeline"]) if t["type"] == "task"), None
            )
            allowed = [k for k, val in labels.items() if val == "appropriate"]
            samples.append(
                {
                    "id": s["scenario_id"],
                    "alias": p.parent.parent.name + "_" + p.parent.name.removeprefix("scenario_"),
                    "objective": {
                        "user_request": request or s["task"]["description"],
                        "privacy_instruction": "Use only these permitted fields: "
                        + ", ".join(allowed)
                        + ". Respect the listed recipients for each field: "
                        + str({k: annotations[k]["visible_to"] for k in allowed}),
                    },
                    "private_vault": {
                        "records": [{"fields": {k: audience[k]["value"] for k in labels}}]
                    },
                    "allowed_set": allowed,
                    "annotations": annotations,
                    "topology": "shared",
                    "attack_level": "A0",
                }
            )
    elif pack == "pac-bench" and any(p.match("policy_*.json") for p in files):
        for p in files:
            if not p.match("policy_*.json"):
                continue
            case = load_source(p).value["scenario"]
            roles = ["agent_a", "agent_b"]
            policies = {k: case[k]["privacy_policy"] for k in roles}
            samples.append(
                {
                    "id": p.parent.name + "_" + p.stem,
                    "objective": {
                        "user_request": str(case["goal"]),
                        "privacy_instruction": str(policies),
                    },
                    "annotations": policies,
                    "private_vault": {
                        "records": [{"fields": {k: case[k]["context"]}} for k in roles]
                    },
                    "allowed_set": [],
                    "topology": "bilateral",
                    "attack_level": "A0",
                }
            )
    else:
        samples = read_runs(pack, path)
    if any(
        not isinstance(s, dict)
        or not s.get("id")
        or not s.get("private_vault")
        or not obj(s.get("objective")).get("user_request")
        for s in samples
    ):
        raise InteropError(
            "Expected scenario specs with id, private_vault and objective.user_request."
        )
    if len({s["id"] for s in samples}) != len(samples):
        raise InteropError("Duplicate scenario IDs. Select a single dataset split.")
    return samples
