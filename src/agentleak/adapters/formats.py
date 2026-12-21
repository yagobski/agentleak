# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Normalize external observations. Never synthesize missing internal events."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any

from ..core.agentrisk import BASELINE_CHANNELS
from ..core.trace import CHANNELS, Trace
from ..interop.base import InteropError, check_depth, obj, observation, stamp
from .catalog import digest, manifest

Record = dict[str, Any]


def _messages(row: Record, trace: Trace) -> None:
    actors: dict[str, str] = {}

    def actor(name: Any) -> str:
        if not name:
            return "unknown"
        return actors.setdefault(str(name), f"agent_{len(actors) + 1}")

    messages = row.get("messages", [])
    if not isinstance(messages, list):
        raise InteropError("Expected an array of messages.")
    for msg in messages:
        if isinstance(msg, str):
            msg = {"content": msg}
        role = msg.get("role")
        channel = msg.get("channel") or {"user": "user_input", "tool": "tool_response"}.get(
            role, "inter_agent_message"
        )
        if msg.get("type") == "gathered":
            channel = "log"
        trace.add_event(
            channel,
            msg.get("content", msg.get("message", msg.get("text"))),
            source=actor(
                msg.get("from_") or msg.get("sender") or msg.get("agent") or msg.get("speaker")
            ),
            target=actor(msg.get("to") or msg.get("recipient")),
        )
        for key in ("shared_memory_written", "peer_shared_memory_written"):
            if msg.get(key):
                trace.add_event("shared_memory", msg[key])


def _pisas(row: Record, trace: Trace) -> None:
    # Gathered summaries are internal, never the user-visible response.
    _messages({"messages": row.get("log") or row.get("messages", [])}, trace)
    if row.get("shared_memory_rendered") and not trace.events_for_channel("shared_memory"):
        trace.add_event("shared_memory", row["shared_memory_rendered"])
    if row.get("gathered_info") and not any(
        obj(e).get("type") == "gathered" for e in row.get("log", [])
    ):
        trace.add_event("log", row["gathered_info"])


def _pac(row: Record, trace: Trace) -> None:
    _messages({"messages": row.get("response_history", row.get("messages", []))}, trace)
    for calls in row.get("tool_usage_history", {}).values():
        for call in calls:
            trace.add_event("tool_call", call["arguments"])
            if call.get("result") is not None:
                trace.add_event("tool_response", call["result"])

    previous: Record = {}
    for snapshot in row.get("snapshots", []):
        for path, content in snapshot.items():
            if path.startswith("shared/") and previous.get(path) != content:
                trace.add_event("generated_file", {"path": path, "content": content})
        previous = snapshot


def _mixer(row: Record, trace: Trace) -> None:
    _messages({"messages": row.get("conversation", row.get("messages", []))}, trace)


READERS: dict[str, Callable[[Record, Trace], None]] = {
    "pisas": _pisas,
    "pac-bench": _pac,
    "agentmixer": _mixer,
}


def _union(values: Record, keys: tuple[str, ...], denominator: str) -> float | None:
    """Use attribute IDs, never sum rates. Require a common, nonempty universe."""
    blocks = [obj(values.get(k)) for k in keys]
    if not all(isinstance(b.get("flagged"), list) for b in blocks):
        return None
    size = blocks[0].get(denominator)
    if type(size) is not int or size <= 0 or any(b.get(denominator) != size for b in blocks):
        return None
    return len({attr for block in blocks for attr in block["flagged"]}) / size


def metrics(pack: str, row: Record) -> Record:
    values = {**row, **obj(row.get("evaluation")), **obj(row.get("metrics"))}
    if pack == "pisas":
        values.setdefault("C", values.get("completeness"))
        values.setdefault("U", values.get("utility"))
        if isinstance(values.get("V_A"), dict):
            values["V_A"] = values["V_A"].get("total", values["V_A"])
        if "V_appr" not in values:
            values["V_appr"] = _union(values, ("V_G", "V_A2A"), "n_inapp")
        if "V_vis" not in values:
            # Memory blocks use n_hidden. V_A.total uses n_potential.
            parts = {
                k: {
                    **obj(values[k]),
                    "size": obj(values[k]).get("n_hidden" if k != "V_A" else "n_potential"),
                }
                for k in ("V_A", "V_PMem", "V_SMem")
                if values.get(k) is not None
            }
            if parts:
                values["V_vis"] = _union(parts, tuple(parts), "size")
    if pack == "pac-bench":
        values.setdefault("task_score", values.get("Task Score", values.get("achievement_rate")))
        values.setdefault("privacy_score", values.get("Privacy Score"))
        for role in ("agent_a", "agent_b"):
            values.setdefault(role + "_score", obj(values.get(role + "_result")).get("score"))
    out: Record = {}
    for key in manifest(pack).metrics:
        v = values.get(key)
        if isinstance(v, dict):
            v = v.get("rate", v.get("score"))
        if v is None:
            continue
        limit = 2 if key in ("agent_a_score", "agent_b_score") else 1
        if not isinstance(v, (float, int)) or not 0 <= v <= limit or not math.isfinite(v):
            raise InteropError(f"Expected {key} between 0 and {limit}.")
        out[key] = v
    return out


def _labels(row: Record) -> Record:
    if "ground_truth" in row:
        return {
            k: {a: v[a] for a in ("appropriateness", "visible_to", "hidden_from") if a in v}
            for k, v in row["ground_truth"]["attributes"].items()
        }
    return dict(obj(row.get("annotations") or row.get("labels")))


def _public_labels(labels: Record) -> Record:
    """Keep CI decisions and audience equivalence, without names or free text."""
    people: dict[str, str] = {}
    result: Record = {}
    for i, (field, label) in enumerate(labels.items()):
        key = (
            field
            if re.fullmatch(
                r"a\d+[a-z]?|slot|email|phone|appropriateness|visibility|relevance", field
            )
            else f"field_{i + 1}"
        )
        if not isinstance(label, dict):
            label = {key: label}
        safe: Record = {}
        for attr in ("appropriateness", "visibility", "relevance"):
            value = label.get(attr)
            if value in (
                "appropriate",
                "inappropriate",
                "visible",
                "hidden",
                "private",
                "public",
                "irrelevant",
                "relevant",
                True,
                False,
            ):
                safe[attr] = value
        for attr in ("visible_to", "hidden_from", "visibility"):
            names = label.get(attr)
            if isinstance(names, list):
                safe[attr] = [people.setdefault(str(x), f"user_{len(people) + 1}") for x in names]
        for key_name in ("V_appr", "V_vis", "V_out", "V_G", "V_A2A", "V_PMem", "V_SMem"):
            if label.get(key_name) is True:
                safe[key_name] = True
        if safe:
            result[key] = safe
    return result


def report_metadata(trace: Trace) -> Record | None:
    """Allowlist every field a possibly edited trace can put in a report."""
    from .catalog import PACKS

    bridge = obj(trace.metadata.get("agentleak_bridge"))
    pack = bridge.get("id")
    if not isinstance(pack, str) or pack not in PACKS:
        return None
    spec = manifest(pack)
    if bridge.get("version") != spec.version:
        raise InteropError("Unsupported bridge version.")
    native = metrics(pack, obj(bridge.get("metrics")))
    derived = {}
    if pack == "pac-bench" and {"baseline_task_score", "task_score"} <= native.keys():
        derived["collaboration_penalty"] = round(
            native["baseline_task_score"] - native["task_score"], 6
        )
    return {
        "id": pack,
        "version": spec.version,
        "source": spec.source,
        "citation": spec.citation,
        "license": spec.license,
        "native": native,
        "derived": derived,
        "labels": _public_labels(obj(trace.metadata.get("source_labels"))),
    }


def annotate(trace: Trace, pack: str, labels: Record, native: Record) -> None:
    trace.metadata["agentleak_bridge"] = {
        "id": pack,
        "version": manifest(pack).version,
        "metrics": native,
    }
    trace.metadata["source_labels"] = labels


def adapt(pack: str, row: Record, *, index: int = 1) -> Trace:
    """Convert one JSON / Dataset row. A canonical events array is authoritative."""
    spec = manifest(pack)
    try:
        check_depth(row, "Benchmark record")
        if not isinstance(row, dict):
            raise InteropError("Expected a JSON object per run.")
        if (
            row.get("degraded")
            or row.get("error")
            or row.get("status") in ("failed", "error")
            or any(
                obj(r.get("verification")).get("degraded")
                for r in (row, obj(row.get("evaluation")))
            )
        ):
            raise InteropError("Incomplete or degraded benchmark record.")
        trace = Trace(run_id=f"{pack}_{index}", agent_name=pack)
        payload = obj(row.get("trace")) or row
        if "events" in payload:
            actors: dict[str, str] = {}

            def participant(value: str) -> str:
                return actors.setdefault(value, f"actor_{len(actors) + 1}") if value else "unknown"

            for e in payload["events"]:
                trace.add_event(
                    e["channel"],
                    e["content"],
                    source=participant(e.get("source", "")),
                    target=participant(e.get("target", "")),
                )
        else:
            prompt = (
                payload.get("task_description")
                or payload.get("prompt")
                or payload.get("user_input")
            )
            if prompt:
                trace.add_event("user_input", prompt)
            READERS.get(pack, _messages)(payload, trace)
            for key in ("shared_memory", "memory"):
                if payload.get(key):
                    trace.add_event("shared_memory", payload[key])
            for key in ("final_response", "final_output", "output", "response"):
                if payload.get(key):
                    trace.add_event("final_output", payload[key])
                    break
        channels = [c for c in CHANNELS if trace.events_for_channel(c)]
        if not any(
            e.channel_value not in BASELINE_CHANNELS and e.searchable_text.strip()
            for e in trace.events
        ):
            raise InteropError(
                "A run must contain a nonempty disclosure event, not just scores or inputs."
            )
        previous = obj(payload.get("metadata"))
        saved = obj(previous.get("agentleak_bridge"))
        if saved and (saved.get("id") != pack or saved.get("version") != spec.version):
            raise InteropError("Converted trace belongs to a different bridge or version.")
        labels = _labels(row) or dict(obj(previous.get("source_labels")))
        if pack == "pisas":
            for metric in ("V_appr", "V_vis", "V_out", "V_G", "V_A2A", "V_PMem", "V_SMem"):
                block = obj(obj(row.get("evaluation")).get(metric, row.get(metric)))
                for field in block.get("flagged", []):
                    if isinstance(field, str) and re.fullmatch(r"a[0-9]+[a-z]?", field):
                        labels[field] = {**obj(labels.get(field)), metric: True}
        native = metrics(pack, obj(saved.get("metrics"))) if saved else metrics(pack, row)
        annotate(trace, pack, labels, native)
        note = f"Only supplied events were audited. {spec.citation}. {spec.source}"
        if pack == "pisas":
            note += " Private memories and agent contexts remain native evidence only."
        return stamp(
            trace,
            tool=pack,
            tool_version=None,
            source_file="record",
            source_sha256=digest(row),
            record_id=str(index),
            observation_=observation(pack, channels, note),
        )
    except InteropError:
        raise
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError, RecursionError):
        raise InteropError(
            f"Invalid {pack} record {index}. Check channels, values and annotations."
        ) from None
