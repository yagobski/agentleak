# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Canonical JSON and digests shared by the attestation code.

The signed payload has to be byte-identical every time the same report is
attested, on every platform. The rules are those of RFC 8785 (JSON
Canonicalization Scheme) for the subset used here: object keys sorted, no
insignificant whitespace, UTF-8 output, strings escaped minimally. RFC 8785
also fixes how numbers are written; that part is avoided instead of
implemented: a payload may hold integers only, and every non-integer quantity
(a risk index, a threshold) is a decimal string. :func:`canonical_json`
refuses a float, so this cannot be broken by accident.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

__all__ = ["canonical_json", "decimal_str", "rfc3339", "sha256_bytes", "sha256_file"]


def _check(value: Any, path: str) -> None:
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return
    if isinstance(value, float):
        raise TypeError(f"float at {path}: write non-integer numbers as decimal strings")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"non-string key at {path}")
            _check(item, f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _check(item, f"{path}[{index}]")
        return
    raise TypeError(f"{type(value).__name__} at {path} is not JSON")


def canonical_json(value: Any) -> bytes:
    """The one byte string that stands for ``value``."""
    _check(value, "$")
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")


def decimal_str(value: Any) -> str:
    """A number as a decimal string that survives any JSON round trip.

    ``0.44`` gives ``"0.44"``, ``11`` and ``11.0`` give ``"11"``. The float is
    read through its shortest ``repr``, so no binary noise is written.
    """
    if isinstance(value, bool):
        raise TypeError("a boolean is not a number")
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError(f"not a finite number: {value!r}")
    text = format(number.normalize(), "f")
    return "0" if text in {"-0", ""} else text


def rfc3339(value: Any) -> str:
    """A timestamp as RFC 3339 in UTC with a ``Z`` suffix."""
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value).strip()
        moment = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    spec = "microseconds" if moment.microsecond else "seconds"
    return moment.isoformat(timespec=spec).replace("+00:00", "Z")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()
