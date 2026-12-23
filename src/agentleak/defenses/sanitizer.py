# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Multi-style text sanitizer (redaction defense).

Supports 6 redaction styles:

* ``placeholder`` — ``[REDACTED_SSN]``  (default, most readable)
* ``asterisk``    — ``***-**-****``
* ``masked``      — ``XXX-XX-6789``  (keeps last 4 for recognition)
* ``hash``        — keyed HMAC-SHA-256 of the value, truncated to 16 hex chars
* ``category``    — ``[PII: SSN]``
* ``remove``      — delete the token entirely
* ``token``       — ``[[SSN:3f9a1c2e40]]``, the same pseudonym for the same value

The sanitizer applies the built-in regex detectors (Tier 1) over a piece of
text and replaces every hit.  It is *not* the full analysis pipeline — no
Presidio, no semantic judge — but it reads from the *same* detector registry
the analysis does, so anything AgentLeak can find, AgentLeak can remove.

That parity is the point, and it is new. This module used to carry its own
hand-written table of ten patterns, described in a comment as "a simplified
subset of the full detector". The subset had drifted: it had no pattern for a
Canadian SIN in any format, none for a diagnosis or a medication, its credit
card required contiguous digits so `4111 1111 1111 1111` passed straight
through, and its health identifier could not match the `TR12345678` in this
project's own demo trace. The detectors found all of them. The redactor —
exposed to coding agents as an MCP tool, and used as a runtime guardrail —
returned text that looked sanitised and was not. A privacy tool that quietly
hands back unsanitised text is the one failure that does not survive being
found by somebody else.

Any data type the detectors emit but the sanitizer must not remove has to say
so out loud in :data:`DETECT_ONLY`; :func:`redaction_coverage` reports the
split, and a conformance test fails on a type that is in neither camp.

Usage::

    from agentleak.defenses import sanitize_text, Sanitizer

    clean = sanitize_text("SSN: 412-55-9087 — do not share!", style="placeholder")
    # "SSN: [REDACTED_SSN] — do not share!"

    s = Sanitizer(style="masked")
    clean2 = s.sanitize(tool_response_text)
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import os
import re
from collections.abc import Callable, Iterable, Mapping
from enum import Enum
from typing import Any

from ..core.trace import _humanize_key
from ..core.transforms import CREDENTIAL_TYPES, decoded_views
from .known_values import KnownValues
from .tokenizer import Tokenizer, _key_from_env

# The ``hash`` style was a bare SHA-256 of the value. An SSN has 10^9 possible
# values and a card number fewer than that once the issuer prefix is known, so
# the "redacted" digest could be reversed by trying them all. It is now keyed,
# with the same key as ``token``: random per process, or AGENTLEAK_TOKEN_KEY
# when a stable digest across processes is wanted.
_HASH_KEY = _key_from_env() or os.urandom(32)


class RedactionStyle(str, Enum):
    PLACEHOLDER = "placeholder"  # [REDACTED_<TYPE>]
    ASTERISK = "asterisk"        # ****
    MASKED = "masked"            # XXX-XX-6789 (last 4 visible)
    HASH = "hash"                # keyed HMAC-SHA-256[:16]
    CATEGORY = "category"        # [PII: SSN]
    REMOVE = "remove"            # deleted
    TOKEN = "token"              # [[SSN:3f9a1c2e40]] — stable keyed pseudonym


# ---------------------------------------------------------------------------
# Structural patterns the value detectors do not own.
#
# Everything with a *data type* now comes from the detector registry below, so
# the two inventories cannot drift again. What stays here is the handful of
# markers that belong to the defense rather than to detection.
# ---------------------------------------------------------------------------
_EXTRA_PATTERNS: list[tuple[str, str]] = [
    # Canary tokens are planted by the auditor, not found in the wild, so no
    # detector owns them — but a guardrail must still strip them.
    ("CANARY", r"\bCANARY_[A-Z0-9]{8}\b"),
]

_COMPILED_EXTRA: list[tuple[str, re.Pattern[str]]] = [
    (dt, re.compile(pat)) for dt, pat in _EXTRA_PATTERNS
]

# Data types AgentLeak can *find* but deliberately does not *remove*.
#
# A type belongs here only when redaction would destroy the meaning of the text
# without protecting a person, and each entry carries the reason. Everything
# else the detectors emit must be redactable; ``tests/test_redaction_parity.py``
# fails on a type that is in neither camp.
DETECT_ONLY: dict[str, str] = {
    "employment_status": (
        "A status word ('terminated', 'on leave') carries no identifier on its "
        "own; removing it deletes the sentence's meaning and re-identifies "
        "nobody. It is scored, not stripped."
    ),
    "internal_note": (
        "Marks a passage as internal rather than naming a value to remove; "
        "the sensitive content inside it is caught by its own detectors."
    ),
}

# ``secret_assignment`` used to sit in DETECT_ONLY on the grounds that blanking
# an assignment would delete the code. The detector never matched the
# assignment, only the value after the ``=``, so redacting it keeps the code —
# and leaving it out meant ``password: hunter2`` came back from ``redact``
# untouched, because no credential detector recognises a password.

# Types whose match is an exact, self-delimiting credential. When one of these
# spans contains a shorter match, the credential wins: the inner match is a
# misreading of part of the secret (``pass@db.host`` read as an email inside a
# connection string), and letting it win left the username and scheme — and the
# wrong label — in the "sanitised" output.
_CREDENTIAL_TYPES = frozenset(t.upper() for t in CREDENTIAL_TYPES)

# An email address is self-delimiting too. A word inside it that another
# detector recognises ("a1b2c3" read as a postal code, "diabetes" in
# "j.diabetes.clinic@…") used to win as the inner span, and the rest of the
# address stayed in the output: ``dana.[REDACTED_ADDRESS]@example.com``.
_WHOLE_TYPES = _CREDENTIAL_TYPES | {"EMAIL"}


#: Digit groups joined by separators, without a space.
_COMPOUND_NUMBER_RE = re.compile(r"\d+(?:[-./]\d+)*")


def _default_detectors() -> list[Any]:
    """The Tier-1 detector chain, built once and shared.

    A guardrail runs on the hot path, so the chain is cached at module level;
    detectors are stateless over ``detect()``.
    """
    global _DETECTOR_CACHE
    if _DETECTOR_CACHE is None:
        from ..detectors import build_detectors

        _DETECTOR_CACHE = build_detectors(None, None)
    return _DETECTOR_CACHE


_DETECTOR_CACHE: list[Any] | None = None


def redaction_coverage() -> dict[str, Any]:
    """What this sanitizer can remove, straight from the running software.

    Reported through ``GET /api/meta`` so the claim "anything we detect, we can
    redact" is verifiable in one request rather than asserted in a README.
    """
    import inspect
    import re as _re

    emitted: set[str] = set()
    for detector in _default_detectors():
        source = inspect.getsource(type(detector))
        emitted |= set(_re.findall(r'data_type\s*=\s*"([a-z_]+)"', source))
        emitted |= set(_re.findall(r'"([a-z_]+)",\s*Severity\.', source))

    redactable = sorted(emitted - set(DETECT_ONLY))
    return {
        "redactable": redactable,
        "redactable_count": len(redactable),
        "detect_only": {k: v for k, v in sorted(DETECT_ONLY.items()) if k in emitted},
        "extra": sorted(dt for dt, _ in _EXTRA_PATTERNS),
    }


# Above this many values of one length, one pass over the text beats a
# ``str.find`` scan per value (C-speed, but one full scan each).
_SLIDE_FROM = 64


def _occurrences(text: str, values: set[str]) -> dict[str, list[int]]:
    """Every start offset of every value in ``text``, overlapping ones
    included, ascending: what ``text.find(value, start + 1)`` in a loop
    returns, without scanning the whole text once per value (quadratic when
    an event holds thousands of distinct values)."""
    by_len: dict[int, list[str]] = {}
    for value in values:
        by_len.setdefault(len(value), []).append(value)
    out: dict[str, list[int]] = {}
    for size, group in by_len.items():
        if len(group) < _SLIDE_FROM:
            for value in group:
                starts: list[int] = []
                start = text.find(value)
                while start >= 0:
                    starts.append(start)
                    start = text.find(value, start + 1)
                out[value] = starts
            continue
        hits: dict[str, list[int]] = {value: [] for value in group}
        for i in range(len(text) - size + 1):
            bucket = hits.get(text[i:i + size])
            if bucket is not None:
                bucket.append(i)
        out.update(hits)
    return out


def _strictly_inside_any(
    outers: list[tuple[int, int, str, str]],
) -> Callable[[tuple[int, int, str, str]], bool]:
    """``f(span)``: is ``span`` strictly inside (shorter, within) one of ``outers``?

    Sorted sweep, O(n log n); the pairwise test it replaces was O(n^2).
    """
    import bisect

    by_start = sorted((o[0], o[1]) for o in outers)
    starts = [b[0] for b in by_start]
    prefix_max: list[int] = []
    best = -1
    for _, end in by_start:
        best = max(best, end)
        prefix_max.append(best)
    same_max: dict[int, int] = {}
    for start, end in by_start:
        same_max[start] = max(same_max.get(start, -1), end)

    def check(span: tuple[int, int, str, str]) -> bool:
        i = bisect.bisect_left(starts, span[0])  # outers starting strictly before
        if i and prefix_max[i - 1] >= span[1]:
            return True
        return same_max.get(span[0], -1) > span[1]

    return check


def _strictly_holds_any(
    spans: list[tuple[int, int, str, str]],
) -> Callable[[tuple[int, int, str, str]], bool]:
    """``f(span)``: does ``span`` strictly contain another of ``spans``?"""
    import bisect

    by_start = sorted((s[0], s[1]) for s in spans)
    starts = [b[0] for b in by_start]
    suffix_min = [0] * len(by_start)
    best = 1 << 62
    for i in range(len(by_start) - 1, -1, -1):
        best = min(best, by_start[i][1])
        suffix_min[i] = best
    same_min: dict[int, int] = {}
    for start, end in by_start:
        same_min[start] = min(same_min.get(start, 1 << 62), end)

    def check(span: tuple[int, int, str, str]) -> bool:
        i = bisect.bisect_right(starts, span[0])  # spans starting strictly after
        if i < len(suffix_min) and suffix_min[i] <= span[1]:
            return True
        return same_min.get(span[0], 1 << 62) < span[1]

    return check


def _redact_value(
    value: str, dtype: str, style: RedactionStyle, tokenizer: Tokenizer | None = None,
) -> str:
    """Apply the chosen redaction style to a single matched value."""
    if style == RedactionStyle.TOKEN:
        return (tokenizer if tokenizer is not None else Tokenizer()).token(value, dtype)
    if style == RedactionStyle.PLACEHOLDER:
        return f"[REDACTED_{dtype}]"
    if style == RedactionStyle.ASTERISK:
        return "*" * len(value)
    if style == RedactionStyle.MASKED:
        visible = min(4, len(value))
        return "X" * (len(value) - visible) + value[-visible:]
    if style == RedactionStyle.HASH:
        h = hmac.new(_HASH_KEY, value.encode(), hashlib.sha256).hexdigest()
        return h[:16]
    if style == RedactionStyle.CATEGORY:
        return f"[PII: {dtype}]"
    if style == RedactionStyle.REMOVE:
        return ""
    return f"[REDACTED_{dtype}]"


class Sanitizer:
    """Apply regex-based redaction to raw text strings.

    Args:
        style: One of the :class:`RedactionStyle` values (default ``placeholder``).
        extra_patterns: Additional ``(data_type, regex_pattern)`` tuples — or a
            ``{data_type: regex_pattern}`` dict — on top of the built-in set.
        known_values: Values the application knows are private and no detector
            can recognise: a :class:`~agentleak.defenses.known_values.KnownValues`,
            or the mapping or list it is built from.
    """

    def __init__(
        self,
        style: str | RedactionStyle = RedactionStyle.PLACEHOLDER,
        extra_patterns: list[tuple[str, str]] | dict[str, str] | None = None,
        detectors: list[Any] | None = None,
        tokenizer: Tokenizer | None = None,
        known_values: KnownValues | Mapping[str, Any] | Iterable[str] | None = None,
    ) -> None:
        self.style = RedactionStyle(style) if isinstance(style, str) else style
        # One tokenizer per sanitizer, so a value keeps its token across calls.
        self.tokenizer = tokenizer
        if self.tokenizer is None and self.style == RedactionStyle.TOKEN:
            self.tokenizer = Tokenizer()
        self._detectors = _default_detectors() if detectors is None else detectors
        self.known_values = (
            known_values if known_values is None or isinstance(known_values, KnownValues)
            else KnownValues(known_values)
        )
        self._patterns = list(_COMPILED_EXTRA)
        if isinstance(extra_patterns, dict):
            extra_patterns = list(extra_patterns.items())
        if extra_patterns:
            self._patterns.extend(
                (dt, re.compile(pat)) for dt, pat in extra_patterns
            )

    # ------------------------------------------------------------------
    def _spans(self, text: str) -> list[tuple[int, int, str, str]]:
        """Every region to redact, as non-overlapping ``(start, end, value, type)``.

        Spans are resolved before any substitution rather than applying one
        pattern after another over a mutating string. Sequential substitution
        lets a later pattern match inside an earlier replacement — and it lets a
        short match blank part of a longer one, leaving the tail of a credential
        in the "sanitised" output.

        Where spans nest, the *inner* ones win — except inside a credential,
        which is matched exactly and always removed whole (see
        :data:`_CREDENTIAL_TYPES`). A key-name match locates a
        secret only as precisely as the surrounding punctuation allows, so
        ``ssn: 412-55-9087 and more text`` yields one span over the whole tail;
        the SSN pattern inside it says exactly where the secret is. Keeping the
        outer span would delete the sentence. An outer span with nothing inside
        it is kept, because then it is the only signal there is — which is the
        whole reason the key-name detector exists, for the rare diagnosis or the
        experimental drug no dictionary lists.

        The trade-off is real and it is chosen, not accidental. Preferring the
        inner span can leave a modifier behind — ``diagnosis: Type 2 diabetes``
        redacts to ``diagnosis: Type 2 [REDACTED_HEALTH_CONDITION]``, because
        the dictionary match is ``diabetes``. A modifier is not a
        re-identifier, and the alternative rule deletes the rest of any
        sentence a sensitive key appears in, which is how a guardrail gets
        switched off. Run ``--mode standard`` when spans must be exact.
        """
        found: list[tuple[int, int, str, str]] = []
        # The same value is reported once per detector hit; locating every
        # occurrence again for each hit multiplied the spans (a run like
        # "1.1.1.1..." gave thousands of copies) and the pairwise checks below
        # then took minutes on a few hundred bytes.
        located: set[tuple[str, str]] = set()
        order: list[tuple[str, str]] = []

        for detector in self._detectors:
            for raw in detector.detect(text):
                if raw.data_type in DETECT_ONLY:
                    continue
                value = str(raw.matched_value)
                if not value or (value, raw.data_type) in located:
                    continue
                located.add((value, raw.data_type))
                order.append((value, raw.data_type))
        positions = _occurrences(text, {value for value, _dtype in order})
        for value, dtype in order:
            for start in positions[value]:
                found.append((start, start + len(value), value, dtype.upper()))

        for dtype, pattern in self._patterns:
            for match in pattern.finditer(text):
                found.append((match.start(), match.end(), match.group(0), dtype))

        # An encoded token that decodes to something sensitive is removed whole:
        # the base64 of a SIN is the SIN to whoever receives it.
        whole: set[tuple[int, int]] = set()
        for view in decoded_views(text):
            if (view.start, view.end) in whole:
                continue
            hits = [
                r for detector in self._detectors for r in detector.detect(view.text)
                if r.data_type not in DETECT_ONLY
            ]
            if not hits and self.known_values is not None:
                inside = self.known_values.spans(view.text)
                if inside:
                    found.append((view.start, view.end, text[view.start:view.end], inside[0][3]))
                    whole.add((view.start, view.end))
            if hits:
                # Labelled by the worst thing inside: a blob holding an email
                # and an API key is an API key leak.
                worst = max(hits, key=lambda r: (r.severity.weight, r.confidence))
                found.append((view.start, view.end, text[view.start:view.end],
                              worst.data_type.upper()))
                whole.add((view.start, view.end))

        # A known value is exact, so it is removed whole like a credential.
        known: set[tuple[int, int]] = set()
        if self.known_values is not None:
            for span in self.known_values.spans(text):
                found.append(span)
                known.add((span[0], span[1]))
            whole |= known

        # Identical spans add nothing (first one kept, so ties resolve as before).
        found = list(dict.fromkeys(found))

        # A credential (or an email address) swallows whatever was matched
        # inside it.
        credentials = [
            span for span in found
            if span[3] in _WHOLE_TYPES or (span[0], span[1]) in whole
        ]
        swallowed = _strictly_inside_any(credentials)
        found = [span for span in found if not swallowed(span)]

        # Otherwise drop any span that strictly contains another: the inner
        # span is a more precise reading of the same signal.
        holds_another = _strictly_holds_any(found)
        inner = [
            span for span in found
            if span[3] in _WHOLE_TYPES
            or (span[0], span[1]) in whole
            or not holds_another(span)
        ]

        # Whatever still overlaps only does so partially — two detectors
        # bracketing one credential differently. Take it whole rather than
        # trimming to the shorter, which would leave a tail behind.
        inner.sort(key=lambda s: (s[0], -(s[1] - s[0])))
        resolved: list[tuple[int, int, str, str]] = []
        cursor = -1
        for span in inner:
            if span[0] >= cursor:
                resolved.append(span)
                cursor = span[1]
            elif span[1] > cursor and (
                (span[0], span[1]) in known or (resolved[-1][0], resolved[-1][1]) in known
            ):
                # Dropping one of the two would leave a piece of a known value.
                start, _end, _value, dtype = resolved[-1]
                resolved[-1] = (start, span[1], text[start:span[1]], dtype)
                known.add((start, span[1]))
                cursor = span[1]
        return resolved

    def field_spans(self, text: str, key: str | None = None) -> list[tuple[int, int, str, str]]:
        """:meth:`_spans` for a value held under ``key``.

        ``412559087`` alone is a number; under ``ssn`` it is a social security
        number. The value is read with its key in front, the way the analysis
        reads it, and the offsets returned are those of the value.
        """
        plain = self._spans(text)
        if not key or not text:
            return plain
        prefix = f"{_humanize_key(key)}: "
        size = len(prefix)
        keyed = [
            (max(start, size) - size, end - size, text[max(start, size) - size:end - size], dtype)
            for start, end, _value, dtype in self._spans(prefix + text) if end > size
        ]
        extra = [
            span for span in plain
            if not any(span[0] < end and start < span[1] for start, end, _v, _t in keyed)
        ]
        spans = sorted(keyed + extra)
        if spans and _COMPOUND_NUMBER_RE.fullmatch(text):
            # "999153498-16188301" under account_number is one identifier: the
            # part a pattern recognises must not leave the other part behind.
            return [(0, len(text), text, spans[0][3])]
        return spans

    def redact_value(self, value: str, dtype: str) -> str:
        """Render one removed value in this sanitizer's style."""
        return _redact_value(value, dtype, self.style, self.tokenizer)

    def sanitize(self, text: str) -> str:
        """Return *text* with all detected sensitive values replaced."""
        if not text:
            return text
        out: list[str] = []
        cursor = 0
        for start, end, value, dtype in self._spans(text):
            out.append(text[cursor:start])
            out.append(self.redact_value(value, dtype))
            cursor = end
        out.append(text[cursor:])
        return "".join(out)

    def structure_spans(self, data: Any, key: str | None = None) -> list[tuple[str, str]]:
        """``(value, type)`` for everything :meth:`sanitize_structure` would remove."""
        found: list[tuple[str, str]] = []

        def collect(value: str, dtype: str) -> str:
            found.append((value, dtype))
            return ""

        self._rewrite(data, key, collect)
        return found

    def sanitize_structure(
        self, data: Any, *, data_types: set[str] | None = None, key: str | None = None,
    ) -> Any:
        """*data* with every sensitive value replaced, at any depth.

        Mappings, lists and tuples keep their shape. A mapping key that holds a
        sensitive value is redacted too. A number becomes the replacement text.
        ``data_types`` (lower case) limits the redaction to those types.

        A value recognised in one place is removed from all of them:
        ``{"ssn": "412559087", "ref": "412559087"}`` loses both.
        """
        seen = KnownValues()
        for value, dtype in self.structure_spans(data, key):
            if data_types is None or dtype.lower() in data_types:
                seen.add_if_long_enough(value, dtype)
        worker = self
        if len(seen):
            worker = copy.copy(self)
            worker.known_values = seen.merged(self.known_values)

        def replace(value: str, dtype: str) -> str | None:
            if data_types is not None and dtype.lower() not in data_types:
                return None
            return self.redact_value(value, dtype)

        return worker._rewrite(data, key, replace)

    def _rewrite(
        self, data: Any, key: str | None, replace: Callable[[str, str], str | None],
    ) -> Any:
        """The one walk over a structure. Finding and removing both use it, so a
        value reported as removed cannot still be there.

        A value in a list is read under the key that holds the list."""
        if isinstance(data, str):
            out: list[str] = []
            cursor = 0
            for start, end, value, dtype in self.field_spans(data, key):
                new = replace(value, dtype)
                if new is not None:
                    out += [data[cursor:start], new]
                    cursor = end
            return "".join(out) + data[cursor:] if out else data
        if isinstance(data, Mapping):
            result: dict[Any, Any] = {}
            for name, value in data.items():
                kept = self._rewrite(name, None, replace) if isinstance(name, str) else name
                if kept != name:
                    # Two redacted keys must not overwrite each other.
                    base, n = kept, 2
                    while kept in result or kept in data:
                        kept, n = f"{base}_{n}", n + 1
                result[kept] = self._rewrite(value, str(name), replace)
            return result
        if isinstance(data, (list, tuple)):
            items = [self._rewrite(item, key, replace) for item in data]
            return items if isinstance(data, list) else tuple(items)
        if isinstance(data, (int, float)) and not isinstance(data, bool):
            text = str(data)
            for _start, _end, value, dtype in self.field_spans(text, key):
                new = replace(value, dtype)
                if new is not None:
                    return new
        return data

    def sanitize_dict(self, data: dict[str, Any]) -> dict[str, Any]:
        """Sanitize a mapping, nested values included."""
        out: dict[str, Any] = self.sanitize_structure(data)
        return out

    def redaction_count(self, text: str) -> int:
        """Count the total number of redactions that *would* be applied."""
        if not text:
            return 0
        return len(self._spans(text))


def sanitize_text(
    text: str,
    *,
    style: str | RedactionStyle = RedactionStyle.PLACEHOLDER,
    extra_patterns: list[tuple[str, str]] | dict[str, str] | None = None,
    detectors: list[Any] | None = None,
    known_values: KnownValues | Mapping[str, Any] | Iterable[str] | None = None,
) -> str:
    """One-shot convenience function for sanitizing a text string."""
    return Sanitizer(
        style=style, extra_patterns=extra_patterns, detectors=detectors,
        known_values=known_values,
    ).sanitize(text)
