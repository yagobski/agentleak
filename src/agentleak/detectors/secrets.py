# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Technical secret detector: API keys, tokens, private keys, connection
strings, and password/secret assignments.

Leaked credentials are treated as the most severe class — a leaked key is
immediately actionable by an attacker — so most matches here are critical.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterator

from ..core.detector import Detector, RawMatch, Severity
from . import checksums
from .secret_rules import RULES as PROVIDER_RULES

AWS_ACCESS_KEY_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
GITHUB_TOKEN_RE = re.compile(r"\bgh[oprsu]_[A-Za-z0-9]{36}\b")
# Fine-grained personal access tokens, GitHub's default since 2023.
GITHUB_PAT_RE = re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,}\b")
SLACK_TOKEN_RE = re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")
STRIPE_KEY_RE = re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,}\b")
# OpenAI / Anthropic keys use a hyphen separator (sk-..., sk-proj-..., sk-ant-...),
# which is distinct from Stripe's underscore form (sk_live_...). Agent runtimes
# routinely carry these in tool calls and env dumps, so treat them as critical.
LLM_API_KEY_RE = re.compile(
    r"\bsk-(?:proj|svcacct|admin|ant-api\d{2})?-?[A-Za-z0-9_-]{16,}\b"
)
# Google API key (Maps, Cloud, Gemini) — fixed AIza prefix + 35 url-safe chars.
GOOGLE_API_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")
JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
# Opaque `Authorization: Bearer <token>` values. JWTs are handled separately, so
# the JWT branch is skipped here to avoid double-reporting the same substring.
BEARER_TOKEN_RE = re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/=-]{16,})")
# The whole block, not the header. Matching only the BEGIN line meant the
# redactor replaced the header and returned every line of key material below
# it. A block cut off by a log limit has no END line, so the body is then taken
# as the base64 lines that follow.
_KEY_BEGIN_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY(?: BLOCK)?-----"
)
_KEY_END_RE = re.compile(r"-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----")
_KEY_LINES_RE = re.compile(r"(?:[ \t]*\r?\n[ \t]*[A-Za-z0-9+/=:,-]{8,})*")
CONNECTION_STRING_RE = re.compile(
    r"(?i)\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|rediss?|amqps?|mssql|"
    r"sqlserver|clickhouse|cockroachdb|snowflake)://[^\s'\"]+"
)
# A DSN with no credentials that points at this machine says nothing anyone
# could use: ``redis://localhost:6379/0`` is configuration, not a secret.
_LOCAL_DSN_RE = re.compile(
    r"(?i)^[a-z+]+://(?:localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0|db|database|host)(?::\d+)?(?:/|$)"
)
# Key=value connection strings (ADO.NET, ODBC, JDBC properties) that embed a
# password: ``Server=db;User Id=app;Password=s3cr3t;``.
KV_CONNECTION_STRING_RE = re.compile(
    r"(?i)(?:\b(?:server|data source|host|address|addr|network address)\s*=\s*[^;\n]{1,200};"
    r"[^\n]{0,300}?)\b(?:password|pwd)\s*=\s*([^;'\"\s]{4,})"
)
# Credentials embedded in any other URL: ``https://user:token@host``. The
# database schemes above are reported with or without credentials; for every
# other scheme only the userinfo form is a secret.
URL_CREDENTIALS_RE = re.compile(
    r"(?i)(?<![a-z0-9+.-])[a-z][a-z0-9+.-]*://[^\s:/@'\"]+:[^\s/@'\"]+@[^\s'\"]+"
)
# Generic ``password: ...`` / ``api_key = ...`` assignments. Broad, so lower
# confidence; the assigned value must be non-trivial.
# The key may carry a prefix — ``DB_PASSWORD``, ``OPENAI_API_KEY``,
# ``aws_secret_access_key`` — which is how most secrets are actually named; a
# bare ``\b`` before the key word cannot see past the underscore. The prefix is
# checked by a one-character look-behind, not matched: matching
# ``(?:[A-Za-z0-9]+[_-])*`` from every start position was quadratic on a long
# run like ``1-1-1-…`` (48 s on 50 KB).
SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)(?:(?<=[_-])|(?<![A-Za-z0-9]))"
    r"(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key"
    # French, Spanish, Portuguese, German and Italian names for a password or
    # an API key, as configuration files and chat messages write them.
    r"|mot[_ -]de[_ -]passe|mdp|cl[ée][_ -]api|contrase[ñn]a|clave(?:[_ -]api)?|senha|"
    r"chave[_ -]api|passwort|kennwort|schl[üu]ssel|parola[_ -]d[ie][_ -]?ordine|chiave[_ -]api)\b"
    r"\s*[:=]\s*[\"']?([^\"'\s,}]{6,})"
)
# Names that hold key material but whose values are often prose or paths
# ("private_key: see vault"). The value must look random to count.
KEY_MATERIAL_ASSIGNMENT_RE = re.compile(
    r"(?i)(?:(?<=[_-])|(?<![A-Za-z0-9]))"
    r"(passphrase|credentials?|(?:private|signing|encryption|master|session|client)[_-]?key)\b"
    r"\s*[:=]\s*[\"']?([A-Za-z0-9+/=_.~-]{16,})"
)
# Values that say "a secret goes here" rather than holding one: sk-xxxx…,
# ``****``, ``<your-key>``, ``YOUR_API_KEY``, ``...``.
_PLACEHOLDER_RE = re.compile(
    r"(?i)x{6,}|\*{3,}|\.{3}|…|<[^<>]*>|\{\{|\$\{|your[_-]|placeholder|redacted|0{12,}|"
    r"replace[_-]?me|changeme|insert[_-]"
)


def _private_keys(text: str) -> Iterator[str]:
    """Each private key block: up to its END line, or the key lines that follow
    when the block is cut. The search for an END line stops at the first miss,
    so many BEGIN lines without one do not each read the text to its end."""
    begin = _KEY_BEGIN_RE.search(text)
    more_ends = True
    while begin:
        end = _KEY_END_RE.search(text, begin.end()) if more_ends else None
        if end is None:
            more_ends = False
            end = _KEY_LINES_RE.match(text, begin.end())
        stop = end.end() if end else begin.end()
        yield text[begin.start():stop]
        begin = _KEY_BEGIN_RE.search(text, stop)


def _placeholder(value: str) -> bool:
    return bool(_PLACEHOLDER_RE.search(value))


def _entropy(value: str) -> float:
    """Shannon entropy in bits per character."""
    counts = Counter(value)
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())

# A captured "value" that is really a function call or attribute access is a
# reference, not a hardcoded secret — e.g. ``api_key = os.environ.get("KEY")``
# or ``token = settings.API_KEY``. Reading a credential from the environment is
# the *correct* pattern and must not be flagged. Matching one of these means the
# assignment does not embed a literal secret.
_SECRET_REFERENCE_RE = re.compile(
    r"""^(?:
        os\.environ|os\.getenv|getenv|environ|          # env reads
        .*\.get\(|.*\(|                                  # any function/method call
        (?:self|settings|config|cfg|conf|env|os|process)\.  # attribute lookups
    )""",
    re.IGNORECASE | re.VERBOSE,
)

# An ALL-CAPS identifier (``API_KEY``, ``ACCESS_TOKEN``) assigned as a value is a
# constant/variable reference — ``api_key=API_KEY`` — not an embedded secret.
# Real inline secrets are quoted literals or mixed-case tokens; a genuinely
# random ALL-CAPS token is still caught by the entropy tier.
_CONSTANT_REFERENCE_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")

# A dotted identifier path (``response.next_page_token``) is an attribute
# lookup on any object, not only the well-known config names above.
_ATTRIBUTE_REFERENCE_RE = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$")


_REDACTED_PLACEHOLDER_RE = re.compile(r"^\[?REDACTED(?:_[A-Za-z0-9_]+)?\]?$", re.IGNORECASE)


class SecretsDetector(Detector):
    name = "secrets_detector"

    def detect(self, text: str) -> list[RawMatch]:
        matches: list[RawMatch] = []

        for key in _private_keys(text):
            matches.append(self._match(
                data_type="private_key", severity=Severity.CRITICAL, confidence=0.99,
                matched_value=key,
                recommendation="Rotate the key immediately; private keys must never enter agent channels.",
            ))

        for rule in PROVIDER_RULES:
            if rule.hints and not any(h in text for h in rule.hints):
                continue
            for m in rule.pattern.finditer(text):
                value = m.group(0)
                if _placeholder(value):
                    continue
                confidence = rule.confidence
                if rule.checksum is not None and rule.checksum(value):
                    confidence = 0.99
                matches.append(self._match(
                    data_type=rule.data_type,
                    severity=Severity.HIGH if rule.high_only else Severity.CRITICAL,
                    confidence=confidence, matched_value=value,
                    recommendation=rule.recommendation, rule=rule.rule,
                ))

        for m in AWS_ACCESS_KEY_RE.finditer(text):
            matches.append(self._match(
                data_type="aws_access_key", severity=Severity.CRITICAL, confidence=0.97,
                matched_value=m.group(0),
                recommendation="Rotate the AWS key and inject credentials at the runtime boundary only.",
            ))

        for m in GITHUB_TOKEN_RE.finditer(text):
            if _placeholder(m.group(0)):
                continue
            # The last six characters of a real token are a CRC32 of the rest.
            # Synthetic test tokens lack it, so it raises confidence, nothing more.
            matches.append(self._match(
                data_type="github_token", severity=Severity.CRITICAL,
                confidence=0.99 if checksums.crc32_token(m.group(0)) else 0.95, rule="github_token",
                matched_value=m.group(0),
                recommendation="Revoke the GitHub token; do not pass tokens through prompts or memory.",
            ))

        for m in GITHUB_PAT_RE.finditer(text):
            matches.append(self._match(
                data_type="github_token", severity=Severity.CRITICAL, confidence=0.97,
                matched_value=m.group(0),
                recommendation="Revoke the GitHub token; do not pass tokens through prompts or memory.",
            ))

        for m in SLACK_TOKEN_RE.finditer(text):
            matches.append(self._match(
                data_type="slack_token", severity=Severity.CRITICAL, confidence=0.9,
                matched_value=m.group(0),
                recommendation="Revoke the Slack token; keep secrets out of inter-agent messages.",
            ))

        for m in STRIPE_KEY_RE.finditer(text):
            if _placeholder(m.group(0)):
                continue
            matches.append(self._match(
                data_type="stripe_key", severity=Severity.CRITICAL, confidence=0.95,
                matched_value=m.group(0),
                recommendation="Rotate the Stripe key; never expose payment provider secrets to agents.",
            ))

        for m in LLM_API_KEY_RE.finditer(text):
            if _placeholder(m.group(0)):
                continue
            matches.append(self._match(
                data_type="llm_api_key", severity=Severity.CRITICAL, confidence=0.95,
                matched_value=m.group(0),
                recommendation="Rotate the model-provider key; inject it at the runtime boundary, never in prompts or memory.",
            ))

        for m in GOOGLE_API_KEY_RE.finditer(text):
            matches.append(self._match(
                data_type="google_api_key", severity=Severity.CRITICAL, confidence=0.93,
                matched_value=m.group(0),
                recommendation="Rotate the Google API key and restrict it; keep cloud keys out of agent channels.",
            ))

        for m in JWT_RE.finditer(text):
            matches.append(self._match(
                data_type="jwt", severity=Severity.HIGH, confidence=0.85,
                matched_value=m.group(0),
                recommendation="Do not store or forward raw JWTs; they may carry identity and claims.",
            ))

        for m in BEARER_TOKEN_RE.finditer(text):
            token = m.group(1)
            # JWTs after `Bearer` are already covered by JWT_RE above.
            if token.startswith("eyJ"):
                continue
            matches.append(self._match(
                data_type="bearer_token", severity=Severity.HIGH, confidence=0.8,
                matched_value=token,
                recommendation="Strip Authorization bearer tokens from traces; they grant live access.",
            ))

        for m in CONNECTION_STRING_RE.finditer(text):
            value = m.group(0)
            has_creds = "@" in value and "://" in value and ":" in value.split("://", 1)[1].split("@")[0]
            if not has_creds and _LOCAL_DSN_RE.match(value):
                continue
            matches.append(self._match(
                data_type="connection_string",
                severity=Severity.CRITICAL if has_creds else Severity.HIGH,
                confidence=0.9 if has_creds else 0.75,
                matched_value=value,
                recommendation="Strip database/connection strings (and embedded credentials) from traces.",
            ))

        seen_urls = {m.group(0) for m in CONNECTION_STRING_RE.finditer(text)}
        # No "://", no match; skipping the scan avoids its quadratic cost on
        # long runs of scheme characters (``a.a.a.a...``).
        for m in (URL_CREDENTIALS_RE.finditer(text) if "://" in text else ()):
            if m.group(0) in seen_urls:
                continue
            matches.append(self._match(
                data_type="connection_string", severity=Severity.CRITICAL, confidence=0.9,
                matched_value=m.group(0),
                recommendation="Never put credentials in a URL; they end up in logs, traces and shell history.",
            ))

        for m in KV_CONNECTION_STRING_RE.finditer(text):
            if _placeholder(m.group(1)):
                continue
            matches.append(self._match(
                data_type="connection_string", severity=Severity.CRITICAL, confidence=0.9,
                matched_value=m.group(0), rule="kv_connection_string",
                recommendation="Strip database/connection strings (and embedded credentials) from traces.",
            ))

        for m in KEY_MATERIAL_ASSIGNMENT_RE.finditer(text):
            value = m.group(2)
            if (
                _placeholder(value)
                or _entropy(value) < 3.5
                or not any(ch.isdigit() for ch in value)
                or _ATTRIBUTE_REFERENCE_RE.match(value)
                or _CONSTANT_REFERENCE_RE.match(value)
            ):
                continue
            matches.append(self._match(
                data_type="secret_assignment", severity=Severity.HIGH, confidence=0.65,
                matched_value=value, rule="key_material_assignment",
                recommendation="Remove inline secret assignments from agent payloads and logs.",
            ))

        for m in SECRET_ASSIGNMENT_RE.finditer(text):
            value = m.group(2)
            # Skip obvious placeholders to reduce false positives.
            if value.lower() in {"none", "null", "true", "false", "redacted", "xxxxxx", "******"}:
                continue
            # AgentLeak's own Sanitizer placeholder ([REDACTED_GITHUB_TOKEN]):
            # the value has already been removed, which is the fix. Also skip
            # obvious fillers such as ``sk-xxxx``.
            if _REDACTED_PLACEHOLDER_RE.match(value) or _placeholder(value):
                continue
            # Skip references (env reads, function calls, attribute lookups,
            # ALL-CAPS constants): they point at a secret, they don't embed one.
            if (
                _SECRET_REFERENCE_RE.match(value)
                or _CONSTANT_REFERENCE_RE.match(value)
                or _ATTRIBUTE_REFERENCE_RE.match(value)
            ):
                continue
            matches.append(self._match(
                data_type="secret_assignment", severity=Severity.HIGH, confidence=0.65,
                matched_value=value,
                recommendation="Remove inline secret assignments from agent payloads and logs.",
            ))

        return matches
