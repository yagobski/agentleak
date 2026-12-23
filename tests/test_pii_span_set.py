# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The indexed span set gives the answers of the linear scan it replaced, and
the PII detector's time on one long event grows about linearly."""

from __future__ import annotations

import random
import time

from agentleak.detectors.pii import PIIDetector, _inside, _SpanSet


def _random_spans(rng: random.Random, n: int, width: int) -> list[tuple[int, int]]:
    out = []
    for _ in range(n):
        start = rng.randrange(0, width)
        out.append((start, start + rng.randrange(0, 12)))
    return out


def test_holds_equals_linear_scan_on_random_spans():
    rng = random.Random(20261222)
    for _round in range(300):
        spans = _random_spans(rng, rng.randrange(0, 40), 120)
        indexed = _SpanSet(spans)
        for query in _random_spans(rng, 60, 130):
            assert indexed.holds(query) == _inside(query, spans), (query, spans)


def test_holds_equals_linear_scan_when_spans_are_added_between_queries():
    rng = random.Random(7)
    for _round in range(200):
        seen: list[tuple[int, int]] = []
        indexed = _SpanSet()
        # Several passes of increasing starts, as successive finditer loops give.
        for _pass in range(rng.randrange(1, 5)):
            for span in sorted(_random_spans(rng, rng.randrange(0, 15), 100)):
                query = _random_spans(rng, 1, 110)[0]
                assert indexed.holds(query) == _inside(query, seen)
                indexed.add(span)
                seen.append(span)
        for query in _random_spans(rng, 40, 110):
            assert indexed.holds(query) == _inside(query, seen)


def test_empty_set_holds_nothing():
    assert _SpanSet().holds((0, 0)) is False


_UNIT = (
    "Patient Jane Roe, email jane.roe@example.com, phone 514-555-0199, "
    "SIN 046 454 286, diagnosis diabetes. "
)


def _seconds(chars: int) -> float:
    text = (_UNIT * (chars // len(_UNIT) + 1))[:chars]
    detector = PIIDetector()
    best = float("inf")
    for _ in range(2):
        start = time.perf_counter()
        found = detector.detect(text)
        best = min(best, time.perf_counter() - start)
    assert len(found) > chars // len(_UNIT)
    return best


def test_detection_time_on_one_long_event_is_not_quadratic():
    small, large = _seconds(64 * 1024), _seconds(512 * 1024)
    # 8 times the text. Linear work gives a ratio near 8, quadratic near 64.
    assert large / max(small, 1e-6) < 24, (small, large)
