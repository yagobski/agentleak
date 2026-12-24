# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Machine-Readable Zone (MRZ) detector for TD3 passports.

Implements the two-line, 44-character TD3 passport MRZ format and check-digit
algorithm published in ICAO Doc 9303, Part 4 (Eighth Edition, 2021) and
Part 3, Section 4.9 (check digits: repeating 7-3-1 weights modulo 10).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Two consecutive 44-character TD3 MRZ lines:
#   Line 1: document code 'P' + subtype + 3-char issuing state + 39-char name
#   Line 2: 9-char doc no + check + 3-char nationality + 6-char DOB + check
#           + sex (M/F/<) + 6-char expiry + check + 14-char optional data
#           + optional check (0-9 or '<') + composite check
MRZ_TD3_RE = re.compile(
    r"(?<![A-Z0-9<])"
    r"(P[A-Z<][A-Z<]{3}[A-Z<]{39})"
    r"[ \t]*\r?\n[ \t]*"
    r"([A-Z0-9<]{9}\d[A-Z<]{3}[0-9<]{6}\d[MF<]\d{6}\d[A-Z0-9<]{14}[0-9<]\d)"
    r"(?![A-Z0-9<])"
)

_WEIGHTS = (7, 3, 1)


def _char_value(ch: str) -> int:
    if ch == "<":
        return 0
    if "0" <= ch <= "9":
        return ord(ch) - ord("0")
    return ord(ch) - ord("A") + 10


def check_digit(field: str) -> str:
    """Compute the ICAO Doc 9303 Part 3 §4.9 check digit for ``field``."""
    total = sum(_char_value(ch) * _WEIGHTS[i % 3] for i, ch in enumerate(field))
    return str(total % 10)


def _valid_yymmdd(raw: str, *, allow_filler: bool = False) -> bool:
    if allow_filler and "<" in raw:
        return True
    if not raw.isdigit():
        return False
    month = int(raw[2:4])
    day = int(raw[4:6])
    return 1 <= month <= 12 and 1 <= day <= 31


def is_valid_td3(line1: str, line2: str) -> bool:
    """Validate structure, date ranges, and all five check digits of a TD3 MRZ."""
    if len(line1) != 44 or len(line2) != 44:
        return False
    if not line1.startswith("P") or "<<" not in line1[5:]:
        return False

    doc_num = line2[0:9]
    doc_cd = line2[9]
    dob = line2[13:19]
    dob_cd = line2[19]
    expiry = line2[21:27]
    expiry_cd = line2[27]
    optional = line2[28:42]
    optional_cd = line2[42]
    composite_cd = line2[43]

    if not doc_num.rstrip("<"):
        return False
    if check_digit(doc_num) != doc_cd:
        return False
    if not _valid_yymmdd(dob, allow_filler=True) or check_digit(dob) != dob_cd:
        return False
    if not _valid_yymmdd(expiry, allow_filler=False) or check_digit(expiry) != expiry_cd:
        return False

    # Per ICAO Doc 9303 Part 4, when the optional data field is all '<', its
    # check digit may be either '<' or '0'; otherwise it must match the digit.
    if optional == "<" * 14:
        if optional_cd not in ("<", "0"):
            return False
    elif check_digit(optional) != optional_cd:
        return False

    composite_input = line2[0:10] + line2[13:20] + line2[21:43]
    return check_digit(composite_input) == composite_cd


@dataclass(frozen=True)
class MRZMatch:
    """Validated fields extracted from a two-line TD3 passport MRZ."""

    doc_number: str
    name: str
    dob: str
    span: tuple[int, int]


def scan_fields(text: str) -> list[MRZMatch]:
    """Return validated TD3 passport MRZ fields and spans found in ``text``."""
    if "<" not in text:
        return []
    out: list[MRZMatch] = []
    for m in MRZ_TD3_RE.finditer(text):
        line1, line2 = m.group(1), m.group(2)
        if is_valid_td3(line1, line2):
            doc_number = line2[0:9].rstrip("<")
            name = line1[5:44].rstrip("<")
            dob_raw = line2[13:19]
            dob = dob_raw if dob_raw.isdigit() else ""
            out.append(MRZMatch(doc_number=doc_number, name=name, dob=dob, span=m.span()))
    return out


def scan(text: str) -> list[tuple[str, tuple[int, int]]]:
    """Return ``(document_number, full_mrz_span)`` for valid TD3 passport MRZs."""
    return [(hit.doc_number, hit.span) for hit in scan_fields(text)]


__all__ = ["MRZMatch", "MRZ_TD3_RE", "check_digit", "is_valid_td3", "scan", "scan_fields"]
