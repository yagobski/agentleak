# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Read native SDK records and their serialized forms without importing an SDK."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..core.trace import Content
from ..interop.convert import maybe_json


def field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def content(value: Any) -> Content:
    """Keep argument keys searchable and structured output JSON serializable."""
    if callable(getattr(value, "model_dump", None)):
        value = value.model_dump(mode="json", exclude_none=True)
    if isinstance(value, list):
        return [content(item) if hasattr(item, "model_dump") else item for item in value]
    if isinstance(value, (str, dict)):
        return value
    return "" if value is None else str(value)


def arguments(value: Any) -> Content:
    """Some SDKs expose the original JSON string, including incomplete calls."""
    parsed = maybe_json(value)
    return content(parsed if isinstance(parsed, (dict, list)) else value)
