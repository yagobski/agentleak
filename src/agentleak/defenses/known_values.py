# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Values the application already knows are private.

A detector recognises a value by its shape: a card number, an e-mail address, a
key. It cannot recognise "moved out after the separation" as a fact about one
customer, because nothing in the words says so. The application can: it has just
loaded that sentence from the customer's record.

:class:`KnownValues` carries what the application loaded to the defenses, which
then remove those values wherever they turn up, next to what the detectors find::

    known = KnownValues.from_record(customer, fields=["name", "notes"])
    Sanitizer(known_values=known).sanitize(text)
    Gateway(flows=rules, known_values=known)

Matching is exact, not semantic. It ignores case, accents, spacing and the
separators inside an identifier (``412-55-9087`` and ``412559087`` are the same
value). It does not find a paraphrase, a translation, a summary or a part of a
value: a sentence that was reworded goes through.

The values stay in memory. They are never logged, and ``repr`` shows only how
many there are of each type.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

__all__ = ["KnownValues", "MIN_KNOWN_LENGTH"]

#: Letters and digits a value needs. A shorter one ("42", "Li") appears by
#: coincidence and would blank ordinary text.
MIN_KNOWN_LENGTH = 4
#: The same for a script written without spaces, where a name is two or three characters.
_MIN_UNSPACED = 2
#: An identifier this long is also found when it was split into other groups.
_MIN_REGROUPED = 6
#: Values compiled into one expression. Python's ``re`` slows down on very long ones.
_CHUNK = 200

_RUN_RE = re.compile(r"[^\W_]+")
_LABEL_RE = re.compile(r"[^A-Za-z0-9]+")
# Han, Hiragana, Katakana, Hangul, Thai: no space between words, so a value is
# not delimited by one and a boundary check would never match.
_UNSPACED_RE = re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")


def _char(char: str) -> str:
    """``char``, written composed, decomposed, or without its accent."""
    decomposed = unicodedata.normalize("NFD", char)
    if len(decomposed) == 1 or unicodedata.combining(decomposed[0]) or _UNSPACED_RE.match(char):
        return re.escape(char)
    base = decomposed[0]
    return f"(?:{re.escape(char)}|{re.escape(decomposed)}|{re.escape(base)})"


def _is_identifier(runs: list[str]) -> bool:
    """Mostly digits: the separators carry no meaning."""
    joined = "".join(runs)
    return sum(c.isdigit() for c in joined) * 2 > len(joined)


def _pattern(value: str) -> str | None:
    """The expression for one value, or ``None`` when it is too short to look up."""
    value = unicodedata.normalize("NFC", value)
    found = list(_RUN_RE.finditer(value))
    runs = [m.group(0) for m in found]
    joined = "".join(runs)
    unspaced = bool(_UNSPACED_RE.search(joined))
    if len(joined) < (_MIN_UNSPACED if unspaced else MIN_KNOWN_LENGTH):
        return None
    if _is_identifier(runs):
        # Between groups any separator, or none. Inside a group, one common
        # separator, and only in a long identifier: "1 2 3 4" is not "1234".
        inside = r"[ .\-/]?" if len(joined) >= _MIN_REGROUPED else ""
        body = r"[\W_]{0,4}".join(inside.join(_char(c) for c in run) for run in runs)
    else:
        # "(e.g., ~$18k)": the value's own punctuation can be longer than usual.
        gap = max([4] + [b.start() - a.end() for a, b in zip(found, found[1:], strict=False)])
        body = rf"[\W_]{{1,{gap}}}".join("".join(_char(c) for c in run) for run in runs)
    before = "" if _UNSPACED_RE.match(joined[0]) else r"(?<![^\W_])"
    after = "" if _UNSPACED_RE.match(joined[-1]) else r"(?![^\W_])"
    # The "+" of a phone number or a closing bracket goes with the value.
    lead, tail = value[:found[0].start()].strip(), value[found[-1].end():].strip()
    return (f"(?:{re.escape(lead)})?" if lead else "") + f"{before}{body}{after}" + (
        f"(?:{re.escape(tail)})?" if tail else "")


def _label(name: str) -> str:
    return _LABEL_RE.sub("_", name).strip("_").upper() or "KNOWN_VALUE"


class KnownValues:
    """Private values to remove, by type.

    Args:
        values: ``{type: value or values}``, or a plain iterable of values
            (type ``known_value``). The type names the replacement
            (``[REDACTED_NOTES]``) and is the ``data_type`` a flow rule sees.

    A value too short to be looked up safely raises ``ValueError``, because a
    value that is silently not protected is worse than an error.
    :meth:`from_record` skips it instead and names its field in :attr:`skipped`.
    """

    def __init__(
        self, values: Mapping[str, str | Iterable[str]] | Iterable[str] | None = None,
    ) -> None:
        self._types: dict[str, set[str]] = {}
        self._patterns: dict[str, dict[str, None]] = {}
        self._compiled: list[tuple[str, re.Pattern[str]]] | None = None
        #: Fields :meth:`from_record` could not protect.
        self.skipped: list[str] = []
        if values is None:
            return
        if isinstance(values, str):
            values = [values]
        items: Iterable[tuple[str, str | Iterable[str]]] = (
            values.items() if isinstance(values, Mapping) else [("known_value", values)]
        )
        for name, given in items:
            for value in [given] if isinstance(given, str) else given:
                self.add(value, name)

    @classmethod
    def from_record(
        cls, record: Mapping[str, Any], fields: Iterable[str] | None = None,
    ) -> KnownValues:
        """Protect the fields of a record the application loaded.

        ``fields`` names the private ones; without it every field is protected,
        ordinary ones such as a status included. Nested mappings and lists are
        walked, and a nested value takes the name of its own field. A name in
        ``fields`` that the record does not have raises ``KeyError``.
        """
        known = cls()
        chosen = list(record) if fields is None else list(fields)
        for name in chosen:
            known._collect(str(name), record[name])
        return known

    @classmethod
    def from_file(cls, path: str | Path) -> KnownValues:
        """Read ``{"type": "value" or ["value", ...]}`` from a UTF-8 JSON file.

        No message quotes the content: the file holds private values.
        """
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except ValueError:
            raise ValueError(f"{path} is not valid UTF-8 JSON") from None
        if not isinstance(data, dict) or not data:
            raise ValueError(f"{path} must hold a JSON object of type: value or list of values")
        for name, given in data.items():
            if not all(isinstance(v, str) for v in (given if isinstance(given, list) else [given])):
                raise ValueError(f"{path}: {name!r} must be a string or a list of strings")
        return cls(data)

    def _collect(self, name: str, value: Any) -> None:
        if value is None or isinstance(value, bool):
            return
        if isinstance(value, Mapping):
            for key, inner in value.items():
                self._collect(str(key), inner)
        elif isinstance(value, (list, tuple, set, frozenset)):
            for inner in value:
                self._collect(name, inner)
        elif not self._add(str(value), name) and name not in self.skipped:
            self.skipped.append(name)

    def _add(self, value: str, name: str) -> bool:
        pattern = _pattern(value)
        if pattern is None:
            return False
        label = _label(name)
        self._types.setdefault(label, set()).add(value)
        self._patterns.setdefault(label, {})[pattern] = None
        self._compiled = None
        return True

    def add(self, value: str, data_type: str = "known_value") -> None:
        """Protect one more value."""
        if not self._add(str(value), data_type):
            raise ValueError(
                f"a known value of type {data_type!r} is too short to look up safely: it needs "
                f"{MIN_KNOWN_LENGTH} letters or digits"
            )

    def add_if_long_enough(self, value: str, data_type: str) -> bool:
        """:meth:`add`, answering ``False`` where it would raise."""
        return self._add(str(value), data_type)

    def merged(self, other: KnownValues | None) -> KnownValues:
        """The values of both, as a new object."""
        both = KnownValues()
        for source in (self, other):
            if source is not None:
                for label, values in source._types.items():
                    for value in values:
                        both._add(value, label)
        return both

    def __len__(self) -> int:
        return sum(len(values) for values in self._types.values())

    def __repr__(self) -> str:
        counts = ", ".join(f"{name}: {len(v)}" for name, v in sorted(self._types.items()))
        return f"KnownValues({counts})"

    def spans(self, text: str) -> list[tuple[int, int, str, str]]:
        """Every occurrence as ``(start, end, matched text, type)``, longest value first."""
        if self._compiled is None:
            self._compiled = []
            for label, patterns in self._patterns.items():
                # Longest first: an alternation takes the first branch that matches.
                ordered = sorted(patterns, key=len, reverse=True)
                self._compiled += [
                    (label, re.compile("|".join(ordered[i:i + _CHUNK]), re.IGNORECASE))
                    for i in range(0, len(ordered), _CHUNK)
                ]
        return [
            (m.start(), m.end(), m.group(0), label)
            for label, pattern in self._compiled for m in pattern.finditer(text)
        ]
