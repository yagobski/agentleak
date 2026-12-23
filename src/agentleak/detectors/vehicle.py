# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Vehicle Identification Number (VIN) validator and scanner.

Implements the 17-character format (letters ``I``, ``O``, and ``Q`` excluded)
from ISO 3779:2009 and the North American position-9 check digit algorithm
specified in 49 CFR Part 565, §565.15(c) (National Highway Traffic Safety
Administration; revised 2024 edition).

Because non-North-American VINs are not required to carry a check digit in
position 9, a candidate that fails the check digit is only reported when
preceded by an explicit VIN label.
"""

from __future__ import annotations

import re

VIN_RE = re.compile(r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])")
VIN_LABEL_RE = re.compile(
    r"(?i)\b(?:vin|vehicle identification number|num[ée]ro de s[ée]rie)\b[^\n]{0,20}$"
)

_VALUES: dict[str, int] = {
    **{str(d): d for d in range(10)},
    **dict(zip("ABCDEFGH", range(1, 9), strict=True)),
    **dict(zip("JKLMN", range(1, 6), strict=True)),
    "P": 7,
    "R": 9,
    **dict(zip("STUVWXYZ", range(2, 10), strict=True)),
}
_WEIGHTS: tuple[int, ...] = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)


def vin_check_digit_ok(vin: str) -> bool:
    """Return True when ``vin`` passes the 49 CFR Part 565 §565.15(c) check digit."""
    if len(vin) != 17 or any(ch not in _VALUES for ch in vin):
        return False
    remainder = sum(_VALUES[ch] * w for ch, w in zip(vin, _WEIGHTS, strict=True)) % 11
    return vin[8] == ("X" if remainder == 10 else str(remainder))


def scan(text: str) -> list[tuple[str, bool, tuple[int, int]]]:
    """Return ``(vin, check_digit_valid, span)`` matches in ``text``."""
    out: list[tuple[str, bool, tuple[int, int]]] = []
    for m in VIN_RE.finditer(text):
        value = m.group(0)
        if value.isdigit() or value.isalpha():
            continue
        valid = vin_check_digit_ok(value)
        labelled = bool(VIN_LABEL_RE.search(text[max(0, m.start() - 40):m.start()]))
        # A check digit alone also accepts unrelated mixed tokens. For
        # unlabelled candidates require the numeric serial suffix.
        if labelled or (valid and value[-4:].isdigit()):
            out.append((value, valid, m.span(0)))
    return out


__all__ = ["VIN_LABEL_RE", "VIN_RE", "scan", "vin_check_digit_ok"]
