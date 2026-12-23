# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""IMEI (International Mobile Equipment Identity) detector.

An IMEI is a 15-digit device identifier whose last digit is a Luhn check digit
(3GPP TS 23.003, clause 6.2.1 and Annex B). A random 15-digit number passes one
time in ten, so the detector requires a nearby label as well.
"""

from __future__ import annotations

import re

from . import checksums

# 15 digits, optionally grouped with spaces or dashes (e.g. 49-015420-323751-8).
IMEI_RE = re.compile(r"(?<![\d-])(\d(?:[ -]?\d){14})(?![ -]?\d)")
IMEI_LABEL_RE = re.compile(
    r"(?i)\b(?:imei|international mobile equipment identity)\b[^\n]{0,20}$"
)


def scan(text: str) -> list[tuple[str, tuple[int, int]]]:
    """Return ``(imei, span)`` matches in ``text`` that are labelled and Luhn-valid."""
    out: list[tuple[str, tuple[int, int]]] = []
    for m in IMEI_RE.finditer(text):
        value = m.group(1)
        if (checksums.luhn(checksums.compact(value))
                and IMEI_LABEL_RE.search(text[max(0, m.start() - 40):m.start()])):
            out.append((value, m.span(1)))
    return out


__all__ = ["IMEI_LABEL_RE", "IMEI_RE", "scan"]
