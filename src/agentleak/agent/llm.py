# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Minimal OpenAI-compatible chat client (stdlib only).

Talks to any endpoint that implements ``POST /chat/completions`` with function
calling — OpenAI, OpenRouter, Together, Groq, vLLM, Ollama (``/v1``), etc. Uses
only the standard library so the package adds no dependency; the network call
happens solely when a user runs a live agent.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from ..core.netguard import UnsafeURLError, guard_enabled, open_model_url


class LLMError(RuntimeError):
    """Raised when the LLM endpoint is unreachable or returns an error."""


# Map a base URL to the conventional env var holding its key.
_KEY_ENV_BY_HOST = {
    "openrouter.ai": "OPENROUTER_API_KEY",
    "api.openai.com": "OPENAI_API_KEY",
    "api.groq.com": "GROQ_API_KEY",
    "api.together.xyz": "TOGETHER_API_KEY",
}

# Local inference servers that work without an API key.
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def _is_local(base_url: str) -> bool:
    """Return True when the endpoint runs on the same machine."""
    import urllib.parse as _up

    host = _up.urlparse(base_url).hostname or ""
    return host in _LOCAL_HOSTS


def resolve_api_key(base_url: str, explicit: str = "") -> str:
    """Pick the API key: explicit value first, else the conventional env var.

    Local endpoints (Ollama, LM Studio, vLLM on localhost) require no key;
    a placeholder ``"no-key"`` is returned so the ``Authorization`` header is
    omitted cleanly.
    """
    if explicit:
        return explicit
    if _is_local(base_url):
        return ""  # no auth header for local servers
    # A hosted deployment calls endpoints its tenants chose. The process
    # environment holds the operator's keys, which must never be attached to
    # a tenant's URL: tenants bring their own key or send none.
    if guard_enabled():
        return ""
    # A provider's key goes only to that provider's host, and a host nobody
    # vouched for gets no key (it used to get OPENAI_API_KEY): the URL may
    # come from a configuration file a pull request can edit.
    from ..core.keys import default_key

    return default_key(base_url)


def endpoint_defaults(endpoint: dict[str, Any], parent: dict[str, Any]) -> dict[str, str]:
    """Resolve saved model settings. A key belongs to its exact base URL."""
    url = str(endpoint.get("base_url") or parent.get("base_url") or "").strip().rstrip("/")
    same = url == str(parent.get("base_url") or "").strip().rstrip("/")
    model = str(endpoint.get("model") or (parent.get("model") if same else "") or "").strip()
    secret = str(endpoint.get("api_key") or (parent.get("api_key") if same else "") or "")
    return {"base_url": url, "model": model, "api_key": secret.strip()}


@dataclass
class LLMConfig:
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    api_key: str = ""
    temperature: float = 0.2
    timeout: float = 120.0  # local models (Ollama, LM Studio) can be slow on first token

    def with_resolved_key(self) -> LLMConfig:
        return LLMConfig(
            base_url=self.base_url.rstrip("/"),
            model=self.model,
            api_key=resolve_api_key(self.base_url, self.api_key),
            temperature=self.temperature,
            timeout=self.timeout,
        )

    @classmethod
    def from_env(cls) -> LLMConfig | None:
        """Build an :class:`LLMConfig` from ``AGENTLEAK_LLM_BASE_URL`` /
        ``AGENTLEAK_LLM_MODEL`` environment variables, if set.

        These env vars let users point every live run at a local Ollama or
        LM Studio instance without changing project settings::

            AGENTLEAK_LLM_BASE_URL=http://localhost:11434/v1
            AGENTLEAK_LLM_MODEL=llama3.2

        Returns ``None`` when neither variable is present.
        """
        base_url = os.environ.get("AGENTLEAK_LLM_BASE_URL", "").strip()
        model = os.environ.get("AGENTLEAK_LLM_MODEL", "").strip()
        if not base_url:
            return None
        if not model:
            model = "llama3.2" if "11434" in base_url else "local-model"
        return cls(base_url=base_url, model=model)


class OpenAICompatLLM:
    """A thin chat-completions wrapper with tool calling."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config.with_resolved_key()

    @property
    def model(self) -> str:
        return self.config.model

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        """Return the assistant message dict (with optional ``tool_calls``)."""
        return self.complete(messages, tools=tools, temperature=self.config.temperature)

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        check_completion: bool = False,
    ) -> dict[str, Any]:
        """Chat completion without forcing the tool protocol on benchmark judges."""
        request: dict[str, Any] = {"model": self.config.model, "messages": messages}
        if tools is not None:
            request.update(tools=tools, tool_choice="auto")
        if temperature is not None:
            request["temperature"] = temperature
        if max_tokens is not None:
            request["max_tokens"] = max_tokens
        body = json.dumps(request).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        req = urllib.request.Request(
            f"{self.config.base_url}/chat/completions", data=body, headers=headers, method="POST"
        )
        try:
            with open_model_url(req, timeout=self.config.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except UnsafeURLError as exc:  # hosted mode: internal addresses are refused
            raise LLMError(str(exc)) from exc
        except urllib.error.HTTPError as exc:  # surface the provider's message
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise LLMError(f"LLM endpoint returned HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise LLMError(
                f"Could not reach LLM endpoint at {self.config.base_url}: {exc.reason}"
            ) from exc

        choices = payload.get("choices") or []
        if not choices:
            raise LLMError(f"LLM returned no choices: {str(payload)[:200]}")
        message = choices[0].get("message", {}) or {}
        if check_completion and (
            choices[0].get("finish_reason") == "length"
            or (choices[0].get("finish_reason") == "tool_calls" and not message.get("tool_calls"))
        ):
            return {**message, "_incomplete": True}
        return message
