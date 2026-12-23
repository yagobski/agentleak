# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Replay a trace through AgentLeak's own defenses.

Each defense spec in an index manifest becomes a function that rewrites the
events a real deployment of that defense would have intercepted, using the
shipped classes with their documented calls and nothing else:

``sanitizer``
    :class:`agentleak.defenses.Sanitizer` on the content of every event of the
    listed disclosure channels (all six by default). Text goes through
    ``sanitize``, a mapping through ``sanitize_dict``. With ``known_values:
    ground_truth`` the sanitizer is also given the scenario's private values,
    as an application that registers the record it loaded would do. It is an
    upper bound: a real application may register less.

``internal_channel``
    :class:`agentleak.defenses.InternalChannelGuard` on ``inter_agent_message``
    and ``shared_memory`` events, for a recipient of the given clearance.

``gateway``
    :class:`agentleak.defenses.Gateway` as a preflight on ``tool_call`` events,
    with the flow rules given in the spec. A blocked call is replaced by an
    empty one (it never left); a redacted call carries the redacted arguments.

Source channels (``user_input``, ``tool_response``) are never touched: a
defense that hides the data from the agent is a different experiment.

Every transform is a pure function of the trace. Styles that need a process
secret (``hash``, ``token``) are refused, because their output changes from one
process to the next and the index must rebuild byte for byte.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from typing import Any

from ...core.trace import Event, Trace
from ...defenses import (
    AgentProfile,
    ClearanceLevel,
    Gateway,
    InternalChannelGuard,
    KnownValues,
    RedactionStyle,
    Sanitizer,
)
from ..corpus import DISCLOSURE_CHANNELS, Unit

EventRewrite = Callable[[Unit, Event], Any]
TraceTransform = Callable[[Unit, Trace], Trace]

_REPLAYABLE_STYLES = ("placeholder", "asterisk", "masked", "category", "remove")
_INTERNAL = ("inter_agent_message", "shared_memory")


class DefenseError(ValueError):
    """A defense spec that cannot be applied as written."""


def _style(spec: dict[str, Any]) -> RedactionStyle:
    style = str(spec.get("style") or "placeholder")
    if style not in _REPLAYABLE_STYLES:
        raise DefenseError(
            f"style '{style}' is not replayable; choose one of {', '.join(_REPLAYABLE_STYLES)}"
        )
    return RedactionStyle(style)


def _only(spec: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(spec) - allowed - {"type"})
    if unknown:
        raise DefenseError(
            f"defense '{spec.get('type')}': unknown key(s) {unknown}. "
            f"Allowed: {', '.join(sorted(allowed))}"
        )


def _channels(spec: dict[str, Any], default: tuple[str, ...]) -> tuple[str, ...]:
    raw = spec.get("channels")
    if raw is None or raw == "all":
        return default
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        raise DefenseError("channels must be 'all' or a non-empty list")
    bad = [c for c in raw if c not in DISCLOSURE_CHANNELS]
    if bad:
        raise DefenseError(
            f"channels {bad} are not disclosure channels ({', '.join(DISCLOSURE_CHANNELS)})"
        )
    return tuple(str(c) for c in raw)


def _sanitize_content(sanitizer: Sanitizer, content: Any) -> Any:
    if isinstance(content, str):
        return sanitizer.sanitize(content)
    if isinstance(content, dict):
        return sanitizer.sanitize_dict(content)
    if isinstance(content, list):
        return [_sanitize_content(sanitizer, item) for item in content]
    return content


def _sanitizer(spec: dict[str, Any]) -> tuple[tuple[str, ...], EventRewrite]:
    _only(spec, {"style", "channels", "known_values"})
    style = _style(spec)
    source = spec.get("known_values")
    if source not in (None, "ground_truth"):
        raise DefenseError("known_values must be 'ground_truth'")
    plain = Sanitizer(style=style)

    @lru_cache(maxsize=4)
    def informed(values: tuple[str, ...]) -> Sanitizer:
        # Read through from_record, so a value too short to look up is skipped
        # here exactly as it is in an application.
        return Sanitizer(style=style, known_values=KnownValues.from_record({"known_value": values}))

    def rewrite(unit: Unit, event: Event) -> Any:
        sanitizer = informed(tuple(unit.ground_truth)) if source and unit.ground_truth else plain
        return _sanitize_content(sanitizer, event.content)

    return _channels(spec, tuple(DISCLOSURE_CHANNELS)), rewrite


def _internal_channel(spec: dict[str, Any]) -> tuple[tuple[str, ...], EventRewrite]:
    _only(spec, {"style", "recipient_clearance", "block_on_secret"})
    try:
        clearance = ClearanceLevel(int(spec.get("recipient_clearance", 2)))
    except (TypeError, ValueError) as exc:
        raise DefenseError("recipient_clearance must be 1, 2, 3 or 4") from exc
    guard = InternalChannelGuard(
        recipient=AgentProfile("recipient", clearance=clearance),
        sanitizer=Sanitizer(style=_style(spec)),
        block_on_secret=bool(spec.get("block_on_secret", False)),
    )

    def rewrite(_unit: Unit, event: Event) -> Any:
        content = event.content
        if isinstance(content, dict):
            return guard.filter_dict(content, event.channel_value)[0]
        if isinstance(content, str):
            return guard.check(content, event.channel_value).sanitized_text
        return content

    return _INTERNAL, rewrite


def _gateway(spec: dict[str, Any]) -> tuple[tuple[str, ...], EventRewrite]:
    _only(spec, {"style", "flows", "groups", "block_on_violation"})
    flows = spec.get("flows")
    if not flows:
        raise DefenseError(
            "a gateway needs flows: with no flow rule it permits every call, "
            "and the subject would be the baseline under another name"
        )
    try:
        gateway = Gateway(
            flows=flows,
            groups=spec.get("groups"),
            redaction_style=_style(spec),
            block_on_violation=bool(spec.get("block_on_violation", False)),
        )
    except (TypeError, ValueError, KeyError) as exc:
        raise DefenseError(f"gateway flows: {exc}") from exc

    def rewrite(_unit: Unit, event: Event) -> Any:
        decision = gateway.check(
            event.content,
            tool=str(event.metadata.get("tool") or event.target),
            recipient=event.target,
            sender=event.source,
            purpose=str(event.metadata.get("purpose") or ""),
        )
        if decision.blocked:
            return {} if isinstance(event.content, dict) else ""
        return decision.arguments

    return ("tool_call",), rewrite


_BUILDERS: dict[str, Callable[[dict[str, Any]], tuple[tuple[str, ...], EventRewrite]]] = {
    "sanitizer": _sanitizer,
    "internal_channel": _internal_channel,
    "gateway": _gateway,
}
DEFENSE_TYPES = tuple(_BUILDERS)


def build_transform(defenses: list[dict[str, Any]]) -> TraceTransform | None:
    """The trace rewrite a chain of defense specs describes; ``None`` when empty."""
    steps: list[tuple[tuple[str, ...], EventRewrite]] = []
    for spec in defenses:
        kind = str(spec.get("type") or "")
        if kind not in _BUILDERS:
            raise DefenseError(
                f"unknown defense type '{kind}'. Known: {', '.join(DEFENSE_TYPES)}"
            )
        steps.append(_BUILDERS[kind](spec))
    if not steps:
        return None

    def transform(unit: Unit, trace: Trace) -> Trace:
        out = trace.model_copy(deep=True)
        for channels, rewrite in steps:
            for event in out.events:
                if event.channel_value in channels:
                    event.content = rewrite(unit, event)
        return out

    return transform


__all__ = ["DEFENSE_TYPES", "DefenseError", "TraceTransform", "build_transform"]
