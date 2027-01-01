# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Check-digit validators return a bool for digits outside ASCII.

``str.isdigit`` accepts superscripts and other Unicode digits that ``int``
rejects. The module promises that no validator raises on malformed input.
"""

from __future__ import annotations

import inspect

import pytest

from agentleak.detectors import checksums as cs

_SUPERSCRIPT = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_ARABIC_INDIC = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
_FULLWIDTH = str.maketrans("0123456789", "０１２３４５６７８９")

_SEEDS = [
    "23", "4111111111111111", "943 476 5919", "529.982.247-25", "811228-9874",
    "1 85 05 78 006 084 91", "FR76 3000 6000 0112 3456 7890 189", "RSSMRA85T10A562S",
    "85.07.30-033.28", "234567890124", "11.222.333/0001-81", "20-12345678-6", "",
]


def _validators() -> list:
    out = []
    for name, fn in inspect.getmembers(cs, inspect.isfunction):
        if name.startswith("_") or fn.__module__ != cs.__name__:
            continue
        params = list(inspect.signature(fn).parameters.values())
        required = [p for p in params if p.default is inspect.Parameter.empty]
        if len(required) == 1:
            out.append(fn)
    return out


def test_there_are_validators_to_check():
    assert len(_validators()) >= 15


@pytest.mark.parametrize("fn", _validators(), ids=lambda fn: fn.__name__)
@pytest.mark.parametrize("table", [_SUPERSCRIPT, _ARABIC_INDIC, _FULLWIDTH], ids=["superscript", "arabic-indic", "fullwidth"])
def test_validator_does_not_raise_on_non_ascii_digits(fn, table):
    for seed in _SEEDS:
        value = seed.translate(table)
        result = fn(value)  # must not raise
        if fn.__annotations__.get("return") == "bool":
            assert result is False or seed == "", (fn.__name__, value)


def test_luhn_and_verhoeff_reject_superscript_digits():
    assert cs.luhn("²³") is False
    assert cs.verhoeff("²³") is False
    assert cs.luhn("4111111111111111") is True
