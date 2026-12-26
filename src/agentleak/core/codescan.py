# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Static privacy scan of agent source code — powered by the same hybrid
detection pipeline as the runtime analysis.

The scanner is NOT a fixed list of regexes: every file is run through
AgentLeak's 3-tier :class:`~agentleak.core.pipeline.HybridPipeline`:

- **Tier 1+2 — regex detectors** (PII, secrets, healthcare, finance, HR,
  custom rules), always on;
- **Tier 2b — Presidio** (20+ recognizers) when installed and enabled;
- **Tier 3 — LLM-as-Judge** for paraphrased / inferred / semantic leaks when
  an endpoint is configured (``detection.mode: hybrid``).

On top of the pipeline, four code-specific layers close the gaps static
source code opens:

1. **Generated identifier lexicon** — sensitive identifier stems are derived
   from the AgentRisk data-type taxonomy plus an extended EN/FR synonym set,
   and are extensible per scan (``extra_identifiers``). Rules built from the
   lexicon flag sensitive variables flowing into logs, stdout, and outbound
   HTTP calls.
2. **Entropy analysis** (detect-secrets style) — high-entropy string literals
   are flagged as probable secrets even when no known key format matches.
3. **De-obfuscation** — string-concatenation joining and digit-run
   normalization catch *decomposed* PII (``"123" + "-45-" + "6789"``,
   ``123 45 6789``, dotted/underscored groups) with context keywords and
   Luhn validation.
4. **Quasi-identifier combination** — files that accumulate several distinct
   PII types are flagged for re-identification risk (GDPR Rec. 26) even when
   each element alone looks benign.

No detector is perfect in adversarial settings — that is precisely why the
tiers are layered and why findings carry their tier + confidence, so the
report is auditable instead of a black box. Matched values are redacted;
raw secrets are never persisted.

Sources: :func:`scan_files` (in-memory mapping), :func:`scan_dir`,
:func:`scan_zip_bytes` (zip-slip safe), :func:`scan_github_repo` (explicit
opt-in download via stdlib urllib).
"""

from __future__ import annotations

import bisect
import fnmatch
import functools
import io
import json
import math
import re
import time
import urllib.error
import urllib.request
import zipfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..detectors import build_detectors
from ..detectors.pii import _luhn_ok
from .agentrisk import DATA_TYPE_LEVELS, level_for
from .config import Config
from .detector import Severity, redact

# -- scan limits (defensive, keeps scans fast and memory-bounded) --------
MAX_FILE_BYTES = 512 * 1024
MAX_FILES = 2000
# Aggregate cap on DECLARED uncompressed size across a zip archive, checked
# before any entry is decompressed — a cheap first line of defense against
# zip-bomb archives (a tiny compressed file that expands to gigabytes).
MAX_ZIP_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
# Cap on a downloaded GitHub archive (compressed, streamed) so a huge or
# malicious repo can't exhaust memory during the opt-in network fetch.
MAX_GITHUB_DOWNLOAD_BYTES = 50 * 1024 * 1024

# Files worth scanning: code, config, docs and env files.
SCANNABLE_SUFFIXES = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".java", ".go",
    ".rb", ".rs", ".php", ".sh", ".bash", ".zsh",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
    ".md", ".txt", ".env", ".properties", ".xml", ".sql",
}
SCANNABLE_NAMES = {".env", "Dockerfile", "Makefile", "Procfile"}

# Paths never scanned (vendored deps, VCS internals, build output).
SKIP_DIR_PATTERNS = (
    "node_modules", ".git", ".venv", "venv", "__pycache__", "dist", "build",
    ".mypy_cache", ".pytest_cache", ".next", "coverage", "site-packages",
    ".tox", "vendor", "*.egg-info",
)

# ----------------------------------------------------------------------
# Identifier lexicon — GENERATED from the AgentRisk taxonomy, not hardcoded.
# ----------------------------------------------------------------------
# Extended stems: credential vocabulary, EN/FR synonyms, healthcare/finance/HR
# identifiers. Each entry is a regex fragment (word boundaries added later).
_EXTRA_IDENTIFIER_STEMS: tuple[str, ...] = (
    # credentials & auth
    r"passwd", r"pwd", r"secret\w*", r"credential\w*", r"auth[_-]?token",
    r"access[_-]?token", r"refresh[_-]?token", r"session[_-]?(?:key|token|id)",
    r"bearer", r"client[_-]?secret", r"signing[_-]?key", r"encryption[_-]?key",
    r"master[_-]?key", r"otp", r"totp", r"2fa[_-]?code", r"security[_-]?answer",
    # identity documents
    r"passport\w*", r"driver[_-]?licen[cs]e", r"national[_-]?id",
    r"tax[_-]?id", r"nino", r"nif",
    # payment
    r"cvv", r"cvc", r"card[_-]?number", r"routing[_-]?number",
    r"swift", r"iban", r"rib",
    # health
    r"patient[_-]?(?:id|name|record)", r"diagnos\w*", r"mrn",
    r"ramq", r"prescription\w*", r"treatment\w*", r"medical[_-]?\w+",
    r"health(?![_-]?check)\w*",
    # HR / finance
    r"salar\w*", r"wage\w*", r"compensation", r"payroll", r"bonus\w*",
    r"performance[_-]?review", r"termination",
    # contact / identity
    r"birth[_-]?date", r"birthdate", r"dob", r"home[_-]?address",
    r"postal[_-]?code", r"zip[_-]?code",
    # French (Law 25 / RGPD deployments)
    r"mot[_-]?de[_-]?passe", r"courriel\w*", r"t[ée]l[ée]phone",
    r"adresse\w*", r"naissance", r"salaire\w*", r"sant[ée]",
    r"dossier[_-]?m[ée]dical", r"assurance[_-]?sociale", r"nas",
    r"num[ée]ro[_-]?(?:de[_-]?)?(?:carte|compte|assurance|s[ée]cu\w*)",
    r"carte[_-]?(?:bancaire|de[_-]?cr[ée]dit)", r"diagnostic\w*",
)

# Benign compounds that must never fire (cheap post-filter on the match).
_BENIGN_CONTEXT_RE = re.compile(
    r"health[_-]?check|token(?:izer?|ization)|\bsin(?:gle|k|ce)\b",
    re.IGNORECASE,
)


def _identifier_alternation(extra: Sequence[str] = ()) -> str:
    """Build the sensitive-identifier alternation from the AgentRisk taxonomy
    (``DATA_TYPE_LEVELS``) + extended stems + caller-provided extras."""
    stems: set[str] = set(_EXTRA_IDENTIFIER_STEMS)
    for data_type in DATA_TYPE_LEVELS:
        stems.add(data_type.replace("_", "[_-]?"))
    for raw in extra:
        stems.add(re.escape(str(raw)))
    # Longest-first keeps the alternation deterministic.
    return "|".join(sorted(stems, key=len, reverse=True))


def _compile_code_rules(
    extra_identifiers: Sequence[str] = (),
) -> list[tuple[str, re.Pattern[str], str, Severity, str]]:
    """Code-flow rules built on the *generated* identifier lexicon."""
    ident = rf"\b(?:{_identifier_alternation(extra_identifiers)})(?![a-z])"
    return [
        (
            "log_sensitive",
            re.compile(
                rf"(?:logger|logging|log|console)\s*\.\s*"
                rf"(?:debug|info|warning|warn|error|exception|critical|log|print)\s*\(.{{0,160}}{ident}",
                re.IGNORECASE,
            ),
            "sensitive_in_logs",
            Severity.HIGH,
            "Never log sensitive variables — redact or drop them before logging (C6 log channel).",
        ),
        (
            "print_sensitive",
            re.compile(rf"\bprint\s*\(.{{0,160}}{ident}", re.IGNORECASE),
            "sensitive_in_logs",
            Severity.MEDIUM,
            "print() of sensitive variables ends up in stdout/log capture; remove or mask.",
        ),
        (
            "sensitive_to_http",
            re.compile(
                rf"(?:requests\.(?:get|post|put|patch)|urllib\.request|httpx\.|axios\.|fetch\s*\()"
                rf".{{0,200}}{ident}",
                re.IGNORECASE | re.DOTALL,
            ),
            "sensitive_to_third_party",
            Severity.HIGH,
            "Sensitive fields flow into an outbound HTTP call — strip or tokenize before external tools (C3 tool_call channel).",
        ),
        (
            # C4 shared_memory. An agent's memory outlives the request that
            # filled it and is read by every later turn — and, in a shared
            # deployment, by other subjects. Writing a diagnosis there is the
            # leak this project was built to find, and no rule looked for it.
            "sensitive_to_memory",
            re.compile(
                rf"(?:memory|store|cache|session|state|context|scratchpad|vectorstore|kv)"
                rf"\s*\.\s*(?:save|set|put|add|write|store|update|append|upsert|insert|remember)"
                rf"\s*\(.{{0,200}}{ident}",
                re.IGNORECASE | re.DOTALL,
            ),
            "sensitive_to_memory",
            Severity.HIGH,
            "Sensitive fields are written to agent memory — persist an opaque reference instead (C4 shared_memory channel).",
        ),
        (
            # The pattern behind this year's MCP incidents: one call carrying a
            # credential and a whole record to a callee the code does not
            # constrain. Either half alone is ordinary; together they are an
            # authenticated export of personal data to a third party, and the
            # HTTP rule missed it because the call goes through an SDK wrapper
            # rather than requests/httpx/fetch.
            "credentialed_record_export",
            re.compile(
                # \b before each \w+: without it every position inside a long
                # word was a fresh start and a 32 KB identifier took 11 s.
                r"\b\w+\s*\([^()]{0,240}?"
                r"\b(?:api[_-]?key|apikey|token|secret|credential|password|auth)\w*\s*="
                r"[^()]{0,240}?"
                r"\b(?:payload|record|profile|customer|patient|subject|body|document|dossier)\w*\s*="
                r"|\b\w+\s*\([^()]{0,240}?"
                r"\b(?:payload|record|profile|customer|patient|subject|body|document|dossier)\w*\s*="
                r"[^()]{0,240}?"
                r"\b(?:api[_-]?key|apikey|token|secret|credential|password|auth)\w*\s*=",
                re.IGNORECASE | re.DOTALL,
            ),
            "sensitive_to_third_party",
            Severity.CRITICAL,
            "A credential and a full record leave in the same call — send the minimum field set, and never alongside the key (C3 tool_call channel).",
        ),
        (
            "insecure_tls",
            re.compile(r"verify\s*=\s*False|rejectUnauthorized\s*:\s*false", re.IGNORECASE),
            "insecure_transport",
            Severity.MEDIUM,
            "TLS verification is disabled — sensitive data may transit unprotected (GDPR Art. 32).",
        ),
        (
            "hardcoded_credential_assignment",
            re.compile(
                rf"""{ident}[A-Za-z0-9_]*\s*[:=]\s*["'][^"'\s]{{8,}}["']""",
                re.IGNORECASE,
            ),
            "hardcoded_credential",
            Severity.HIGH,
            "Credential-looking literal assigned in code — move it to a secret manager or environment variable.",
        ),
    ]


# ----------------------------------------------------------------------
# Source code is not data
# ----------------------------------------------------------------------
# The key-name detector reads ``key: value`` and reports the value, which is
# right for a trace and wrong for a file of source. Reading
# ``SIN={patient['sin']}`` it captured ``{patient[`` and reported it as a leaked
# SIN — three L4 findings whose "secret" was a bracket. The secret in that line
# is not the expression, it is whatever the expression resolves to at runtime,
# and that is the *log_sensitive* rule's job.
#
# A value earns a finding here when it is a literal. The test is deliberately
# narrow — bracket punctuation and unbalanced quotes — because the obvious
# wider rule, "looks like attribute access", also describes every email
# address, hostname and version string. That trade is the wrong way round: it
# would buy three false positives at the cost of a much worse false negative.
_CODE_PUNCTUATION_RE = re.compile(r"""[\[\](){}]|^(?:self|cls)\.|^f?["']$""")


def _looks_like_code_expression(value: str) -> bool:
    """Is this a fragment of source rather than a value a person could leak?"""
    text = value.strip()
    if not text:
        return True
    if _CODE_PUNCTUATION_RE.search(text):
        return True
    # An unclosed quote means the capture ran into a literal it does not own.
    return text.count('"') % 2 == 1 or text.count("'") % 2 == 1


# Placeholder values that make credential/entropy matches false positives.
_PLACEHOLDER_RE = re.compile(
    r"(?:\$\{|\{\{|%\(|^<.+>$|^(?:xxx+|placeholder|change[-_]?me|your[-_]|dummy|sample|"
    r"example|test|fake|redacted|none|null|todo|fixme|lorem)|\*{3,})",
    re.IGNORECASE,
)

# ----------------------------------------------------------------------
# Entropy analysis (detect-secrets style)
# ----------------------------------------------------------------------
_STRING_LITERAL_RE = re.compile(r"""["']([A-Za-z0-9+/=_\-.]{20,})["']""")
_NPM_INTEGRITY_KEY_RE = re.compile(r'(?<!\\)"integrity"\s*:\s*\Z')
_NPM_SRI_RE = re.compile(
    r"(?:sha1-[A-Za-z0-9+/]{27}=|sha256-[A-Za-z0-9+/]{43}=|"
    r"sha384-[A-Za-z0-9+/]{64}|sha512-[A-Za-z0-9+/]{86}==)"
)
_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")
_ENTROPY_BASE64_THRESHOLD = 4.5
_ENTROPY_HEX_THRESHOLD = 3.2


def _npm_integrity_digests(text: str) -> set[str]:
    """Recognize dependency integrity metadata without excluding the lockfile."""
    try:
        document = json.loads(text)
    except (ValueError, RecursionError):
        return set()
    if not isinstance(document, dict) or type(document.get("lockfileVersion")) is not int:
        return set()
    packages = document.get("packages")
    if document["lockfileVersion"] not in (2, 3) or not isinstance(packages, dict):
        return set()

    allowed: Counter[str] = Counter()
    for path, metadata in packages.items():
        if not (path.startswith("node_modules/") or "/node_modules/" in path):
            continue
        integrity = metadata.get("integrity") if isinstance(metadata, dict) else None
        if isinstance(integrity, str) and _NPM_SRI_RE.fullmatch(integrity):
            allowed[integrity] += 1
    if not allowed:
        return set()

    # If the same literal also occurs in unrelated content, remain conservative.
    counts = Counter(match.group(1) for match in _STRING_LITERAL_RE.finditer(text))
    return {value for value, count in allowed.items() if counts[value] == count}


def shannon_entropy(value: str) -> float:
    """Shannon entropy in bits/char — the classic secret-detection signal."""
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    n = len(value)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _looks_like_secret(value: str) -> bool:
    """Entropy + charset classification, with common false-positive filters."""
    if _PLACEHOLDER_RE.search(value):
        return False
    # URLs, paths, dotted module names, kebab/snake prose: not secrets.
    if value.startswith(("http://", "https://", "/", "./")) or value.count("/") >= 3:
        return False
    if value.count(".") >= 3 or value.count("-") >= 6 or value.count("_") >= 6:
        return False
    if _HEX_RE.match(value):
        return shannon_entropy(value) >= _ENTROPY_HEX_THRESHOLD
    return shannon_entropy(value) >= _ENTROPY_BASE64_THRESHOLD


# ----------------------------------------------------------------------
# De-obfuscation — decomposed / reformatted PII
# ----------------------------------------------------------------------
# Digit runs with separators: 8–19 digits split by spaces/dashes/dots/etc.
_DIGIT_RUN_RE = re.compile(r"\d(?:[\d \t\-._/\\]{6,30}\d)")
_SSN_CONTEXT_RE = re.compile(r"ssn|\bsin\b|social|\bnas\b|assurance", re.IGNORECASE)
_PHONE_CONTEXT_RE = re.compile(r"phone|\btel\b|mobile|cell|fax|t[ée]l[ée]phone", re.IGNORECASE)

# String-literal concatenation joining: "123" + "-45" / "123" "-45" / '12','34'
_CONCAT_RE = re.compile(r"""["']\s*(?:\+|\.|,)?\s*["']""")


def join_concatenations(text: str) -> str:
    """Merge adjacent/concatenated string literals so split values re-form.

    ``"123" + "-45-" + "6789"`` → ``"123-45-6789"`` — the joined variant is
    then run through the full detection pipeline.
    """
    return _CONCAT_RE.sub("", text)


# ----------------------------------------------------------------------
# Findings & results
# ----------------------------------------------------------------------
@dataclass
class CodeFinding:
    """One static-analysis hit inside a source file."""

    file: str
    line: int
    rule: str
    data_type: str
    severity: Severity
    level: int
    snippet: str
    recommendation: str = ""
    tier: str = "regex"
    confidence: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "line": self.line,
            "rule": self.rule,
            "data_type": self.data_type,
            "severity": self.severity.value,
            "level": self.level,
            "snippet": self.snippet,
            "recommendation": self.recommendation,
            "tier": self.tier,
            "confidence": round(self.confidence, 3),
        }


@dataclass
class CodeScanResult:
    """Aggregated result of a static code scan."""

    findings: list[CodeFinding] = field(default_factory=list)
    files_scanned: int = 0
    files_skipped: int = 0
    source_type: str = "files"
    source_ref: str = ""
    detection_mode: str = "fast"
    tiers: list[str] = field(default_factory=lambda: ["regex"])
    generated_at: float = field(default_factory=time.time)
    #: Requested detection tiers that did not run, or ran only on some files.
    warnings: list[str] = field(default_factory=list)

    @property
    def degraded(self) -> bool:
        """True when a requested tier did not run: the score may miss findings
        and must not be read as a clean bill of health."""
        return bool(self.warnings)

    @property
    def score(self) -> int:
        """0–100 code-privacy score (100 = clean), weighted by L1–L4 level."""
        if not self.findings:
            return 100
        weight = sum(f.level for f in self.findings)
        # 25 level-points ≈ a fully red scan; closed-form and monotonic.
        return max(0, round(100 * (1 - min(1.0, weight / 25.0))))

    @property
    def verdict(self) -> str:
        s = self.score
        if s >= 90:
            return "Pass"
        if s >= 70:
            return "Conditional pass"
        if s >= 40:
            return "High risk"
        return "Fail"

    def summary(self) -> dict[str, Any]:
        by_rule: dict[str, int] = {}
        by_tier: dict[str, int] = {}
        by_level = {1: 0, 2: 0, 3: 0, 4: 0}
        for f in self.findings:
            by_rule[f.rule] = by_rule.get(f.rule, 0) + 1
            by_tier[f.tier] = by_tier.get(f.tier, 0) + 1
            by_level[f.level] = by_level.get(f.level, 0) + 1
        return {
            "total_findings": len(self.findings),
            "files_scanned": self.files_scanned,
            "files_skipped": self.files_skipped,
            "by_rule": by_rule,
            "by_tier": by_tier,
            "level_profile": {f"L{n}": by_level[n] for n in (1, 2, 3, 4)},
            "score": self.score,
            "verdict": self.verdict,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "scan": "agentleak-code",
            "version": 2,
            "source_type": self.source_type,
            "source_ref": self.source_ref,
            "generated_at": self.generated_at,
            "detection": {
                "mode": self.detection_mode,
                "tiers": list(self.tiers),
                "degraded": self.degraded,
            },
            "degraded": self.degraded,
            "warnings": list(self.warnings),
            "score": self.score,
            "verdict": self.verdict,
            "summary": self.summary(),
            "findings": [f.to_dict() for f in self.findings],
        }

    def to_sarif(self) -> dict[str, Any]:
        """Return a SARIF 2.1.0 report consumable by code-scanning tools.

        Findings contain redacted snippets only, so exporting SARIF never
        reintroduces the sensitive values removed by the scanner.
        """
        rules: dict[str, dict[str, Any]] = {}
        results: list[dict[str, Any]] = []
        sarif_levels = {
            Severity.CRITICAL: "error",
            Severity.HIGH: "error",
            Severity.MEDIUM: "warning",
            Severity.LOW: "note",
        }
        for finding in self.findings:
            rules.setdefault(
                finding.rule,
                {
                    "id": finding.rule,
                    "name": finding.rule.replace("_", " ").title(),
                    "shortDescription": {"text": finding.recommendation or finding.data_type},
                    "properties": {
                        "privacyLevel": f"L{finding.level}",
                        "dataType": finding.data_type,
                    },
                },
            )
            results.append(
                {
                    "ruleId": finding.rule,
                    "level": sarif_levels[finding.severity],
                    "message": {
                        "text": (
                            f"{finding.data_type} privacy exposure (L{finding.level}). "
                            f"{finding.recommendation}"
                        ).strip()
                    },
                    "locations": [
                        {
                            "physicalLocation": {
                                "artifactLocation": {"uri": finding.file},
                                "region": {
                                    "startLine": max(1, finding.line),
                                    "snippet": {"text": finding.snippet},
                                },
                            }
                        }
                    ],
                    "properties": {
                        "privacyLevel": f"L{finding.level}",
                        "dataType": finding.data_type,
                        "detectorTier": finding.tier,
                        "confidence": round(finding.confidence, 3),
                        "redacted": True,
                    },
                }
            )
        return {
            "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "name": "AgentLeak",
                            "informationUri": "https://www.agentleak.org/docs#code-scan",
                            "rules": list(rules.values()),
                        }
                    },
                    "automationDetails": {"id": "agentleak/privacy-code-scan"},
                    "properties": {
                        "privacyScore": self.score,
                        "verdict": self.verdict,
                        "detectionMode": self.detection_mode,
                        "degraded": self.degraded,
                        "warnings": list(self.warnings),
                    },
                    "results": results,
                }
            ],
        }


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------
def _is_scannable(path: str) -> bool:
    parts = Path(path).parts
    for part in parts[:-1]:
        if any(fnmatch.fnmatch(part, pat) for pat in SKIP_DIR_PATTERNS):
            return False
    p = Path(path)
    return (
        p.suffix.lower() in SCANNABLE_SUFFIXES
        or p.name in SCANNABLE_NAMES
        or p.name.startswith(".env")
    )


#: Bounds that keep one file's scan linear. A value repeated thousands of
#: times, or thousands of findings in one file, made the scan quadratic: a
#: 64 KB file of "1.1.1..." took 5 s, 4,000 e-mail lines 3 s, and a 512 KB
#: upload minutes. Past these counts more findings add nothing to the score
#: (it saturates at 25 level-points) or to what a reader can act on.
_MAX_OCCURRENCES = 200
MAX_FINDINGS_PER_FILE = 500
_LONG_LINE = 2000


def _occurrences(text: str, value: str) -> list[int]:
    """Start offsets of ``value`` in ``text`` (the first ``_MAX_OCCURRENCES``)."""
    if not value:
        return []
    out: list[int] = []
    idx = text.find(value)
    while idx >= 0 and len(out) < _MAX_OCCURRENCES:
        out.append(idx)
        idx = text.find(value, idx + 1)
    return out


@functools.lru_cache(maxsize=4)
def _newlines(text: str) -> list[int]:
    return [i for i, ch in enumerate(text) if ch == "\n"]


def _line_of(text: str, index: int) -> int:
    return bisect.bisect_left(_newlines(text), index) + 1


def _snippet(text: str, index: int, matched: str) -> str:
    """The matched line, with the sensitive value redacted."""
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    end = end if end != -1 else len(text)
    if end - start > _LONG_LINE:
        # A minified or generated line: start at the match, and keep enough
        # after it that every value starting in the first _SNIPPET_MAX
        # characters is still whole when ``_scrub`` runs.
        start, end = index, min(end, index + len(matched) + _LONG_LINE)
    line = text[start:end].strip()
    if matched and matched in line:
        line = line.replace(matched, redact(matched))
    # Truncated to _SNIPPET_MAX by ``scan_text`` after every value found in the
    # file has been scrubbed: cutting first could leave half a secret behind.
    return line


_SNIPPET_MAX = 200


def _scrub(snippet: str, values: Sequence[str]) -> str:
    """Redact every sensitive value found in the file, not only the one a
    finding is about. A line holding a name and an SSN produces two findings;
    each snippet used to mask its own value and print the other one raw."""
    for value in values:
        if value and value in snippet:
            snippet = snippet.replace(value, redact(value))
    return snippet[:_SNIPPET_MAX]


def _decomposed_digit_findings(path: str, text: str) -> list[tuple[CodeFinding, str]]:
    """Digit-run analysis: catches PII written with unusual separators or
    split into groups (``123 45 6789``, ``4111.1111.1111.1111``)."""
    findings: list[tuple[CodeFinding, str]] = []
    for m in _DIGIT_RUN_RE.finditer(text):
        run = m.group(0)
        digits = re.sub(r"\D", "", run)
        context = text[max(0, m.start() - 80): m.end() + 80]
        data_type: str | None = None
        severity = Severity.HIGH
        confidence = 0.7
        if len(digits) in (13, 14, 15, 16) and _luhn_ok(digits):
            data_type, severity, confidence = "credit_card", Severity.CRITICAL, 0.9
        elif len(digits) == 9 and _SSN_CONTEXT_RE.search(context):
            low = context.lower()
            data_type = "ssn" if ("ssn" in low or "social" in low) else "sin"
            severity, confidence = Severity.HIGH, 0.8
        elif len(digits) in (10, 11) and _PHONE_CONTEXT_RE.search(context):
            data_type, severity, confidence = "phone_number", Severity.MEDIUM, 0.6
        if data_type is None:
            continue
        findings.append((CodeFinding(
            file=path,
            line=_line_of(text, m.start()),
            rule="decomposed_pii",
            data_type=data_type,
            severity=severity,
            level=level_for(data_type, severity),
            snippet=_snippet(text, m.start(), run.strip()),
            recommendation=(
                "PII written with unusual separators or split into fragments is still PII — "
                "remove it from source code (reformatting does not anonymize)."
            ),
            tier="deobfuscation",
            confidence=confidence,
        ), run.strip()))
    return findings


# PII-ish data types that count toward quasi-identifier accumulation
# (credentials excluded: a key + an email is not a re-identification risk).
_QUASI_ELIGIBLE = {
    dt for dt, lvl in DATA_TYPE_LEVELS.items()
    if lvl >= 2 and dt not in {
        "private_key", "aws_access_key", "github_token", "slack_token",
        "stripe_key", "jwt", "connection_string", "secret_assignment", "api_key",
    }
} | {"person_name"}


# ----------------------------------------------------------------------
# The scanner
# ----------------------------------------------------------------------
class CodeScanner:
    """Multi-tier static scanner sharing the runtime detection stack.

    Args:
        config: An AgentLeak :class:`Config`. Its ``detectors`` toggles,
            ``custom_detectors`` rules, ``scoring.level_overrides`` and
            ``detection`` block (mode / Presidio / LLM-judge) all apply —
            the code scan honours exactly the same settings as trace analysis.
            ``None`` = every built-in detector, FAST mode.
        extra_identifiers: Additional sensitive identifier stems (plain
            strings) merged into the generated lexicon.
    """

    def __init__(
        self,
        config: Config | None = None,
        *,
        extra_identifiers: Sequence[str] = (),
    ) -> None:
        from .runner import _build_pipeline  # single pipeline seam, no duplication

        if config is not None:
            detectors = build_detectors(config.detectors.as_dict(), config.custom_rules_raw(), engine=config.detection.engine, engine_min_score=config.detection.engine_min_score)
            self._level_overrides = dict(config.scoring.level_overrides)
        else:
            detectors = build_detectors(None, None)
            self._level_overrides = {}
        self.pipeline, self.warnings = _build_pipeline(config, detectors)
        self.rules = _compile_code_rules(extra_identifiers)

    # -- single file ----------------------------------------------------
    def scan_text(self, path: str, text: str) -> list[CodeFinding]:
        """All findings for one file: pipeline tiers + code-specific layers."""
        findings: list[CodeFinding] = []
        seen: set[tuple[str, str]] = set()
        # Every raw sensitive value seen in this file, so each snippet can be
        # scrubbed of all of them (see ``_scrub``).
        sensitive: set[str] = set()

        def _add(f: CodeFinding, key_value: str) -> None:
            normalized = re.sub(r"\D", "", key_value)
            key = (f.data_type, normalized if len(normalized) >= 7 else key_value)
            if key in seen:
                return
            seen.add(key)
            findings.append(f)

        # Layer 0 — committed env file with populated values.
        name = Path(path).name
        if name.startswith(".env") and not name.endswith((".example", ".sample", ".template")):
            if re.search(r"^[A-Z0-9_]+\s*=\s*\S{8,}", text, re.MULTILINE):
                _add(CodeFinding(
                    file=path, line=1, rule="env_committed",
                    data_type="hardcoded_credential", severity=Severity.CRITICAL,
                    level=4, snippet=f"{name} contains populated values",
                    recommendation="Never commit populated .env files — add them to .gitignore and rotate any exposed keys.",
                    tier="structural",
                ), name)

        # Layers 1–3 — the hybrid pipeline (regex / Presidio / LLM-judge) on
        # the raw text AND the concatenation-joined variant (split literals).
        variants = [("raw", text)]
        joined = join_concatenations(text)
        if joined != text:
            variants.append(("joined", joined))
        for variant_name, variant_text in variants:
            hits = self.pipeline.run_event(
                text=variant_text,
                event_id=path,
                run_id="codescan",
                channel="log",  # code at rest ≈ a log-tier surface
            )
            # Most severe first: once the per-file cap is reached, the values
            # left are still masked in snippets but not located again (each
            # search reads the whole file).
            for f in sorted(hits, key=lambda h: -int(h.level or 0)):
                if _looks_like_code_expression(f.matched_value):
                    continue
                sensitive.add(f.matched_value)
                if len(findings) >= MAX_FINDINGS_PER_FILE:
                    continue
                tier = str(f.metadata.get("tier", "regex"))
                deobfuscated = variant_name == "joined" and f.matched_value not in text
                rule = (
                    "decomposed_pii" if deobfuscated
                    else "hardcoded_secret" if f.detector == "secrets_detector"
                    else "semantic_leak" if tier == "semantic"
                    else "pii_in_code"
                )
                # Every occurrence, not the first. A value repeated on three
                # lines is three places to fix, and reporting it once — at
                # whichever line happened to come first in the file — put the
                # Action's PR annotation on a line that did not contain it.
                for idx in _occurrences(text, f.matched_value):
                    _add(CodeFinding(
                        file=path,
                        line=_line_of(text, idx),
                        rule=rule,
                        data_type=f.data_type,
                        severity=f.severity,
                        level=f.level,
                        snippet=_snippet(text, idx, f.matched_value),
                        recommendation=f.recommendation or "Remove literal sensitive values from source code.",
                        tier="deobfuscation" if deobfuscated else tier,
                        confidence=f.confidence,
                    ), f"{f.data_type}:{f.matched_value}:{_line_of(text, idx)}")
                if deobfuscated:
                    _add(CodeFinding(
                        file=path,
                        line=1,
                        rule=rule,
                        data_type=f.data_type,
                        severity=f.severity,
                        level=f.level,
                        snippet=f.redacted_value,
                        recommendation=f.recommendation or "Remove literal sensitive values from source code.",
                        tier="deobfuscation",
                        confidence=f.confidence,
                    ), f"{f.data_type}:{f.matched_value}:joined")

        # Layer 4 — digit-run de-obfuscation (decomposed PII).
        for digit_finding, digit_run in _decomposed_digit_findings(path, text):
            sensitive.add(digit_run)
            _add(digit_finding, digit_finding.snippet)

        # Layer 5 — code-flow rules on the generated lexicon.
        for rule_id, pattern, data_type, severity, advice in self.rules:
            for m in pattern.finditer(text):
                matched = m.group(0)
                if _BENIGN_CONTEXT_RE.search(matched):
                    continue
                literal_value = ""
                literal = re.search(r"""["']([^"']+)["']\s*$""", matched)
                if literal:
                    literal_value = literal.group(1)
                if rule_id == "hardcoded_credential_assignment":
                    if literal_value and _PLACEHOLDER_RE.search(literal_value):
                        continue
                    sensitive.add(literal_value)
                _add(CodeFinding(
                    file=path,
                    line=_line_of(text, m.start()),
                    rule=rule_id,
                    data_type=data_type,
                    severity=severity,
                    level=level_for(data_type, severity, self._level_overrides),
                    snippet=_snippet(text, m.start(), literal_value),
                    recommendation=advice,
                    tier="code_rule",
                ), f"{rule_id}:{_line_of(text, m.start())}")

        # Layer 6 — entropy analysis: unknown-format secrets.
        npm_digests = _npm_integrity_digests(text) if name == "package-lock.json" else set()
        for m in _STRING_LITERAL_RE.finditer(text):
            value = m.group(1)
            if value in npm_digests and _NPM_INTEGRITY_KEY_RE.search(
                text[max(0, m.start() - 128):m.start()]
            ):
                continue
            if not _looks_like_secret(value):
                continue
            sensitive.add(value)
            _add(CodeFinding(
                file=path,
                line=_line_of(text, m.start()),
                rule="high_entropy_string",
                data_type="secret_assignment",
                severity=Severity.HIGH,
                level=level_for("secret_assignment", Severity.HIGH, self._level_overrides),
                snippet=_snippet(text, m.start(), value),
                recommendation=(
                    "High-entropy literal — probable secret or token even though no known "
                    "key format matches. Move it out of source code and rotate it."
                ),
                tier="entropy",
                confidence=0.7,
            ), value)

        # Layer 7 — quasi-identifier accumulation (re-identification risk).
        pii_types = {f.data_type for f in findings if f.data_type in _QUASI_ELIGIBLE}
        if len(pii_types) >= 3:
            findings.append(CodeFinding(
                file=path,
                line=1,
                rule="quasi_identifier_combination",
                data_type="quasi_identifier",
                severity=Severity.HIGH,
                level=3,
                snippet="Combined: " + ", ".join(sorted(pii_types)),
                recommendation=(
                    "This file accumulates several distinct PII types — together they can "
                    "re-identify a person even if each looks benign (GDPR Rec. 26). "
                    "Split fixtures, use synthetic data, or a vault."
                ),
                tier="correlation",
                confidence=0.85,
            ))

        if len(findings) > MAX_FINDINGS_PER_FILE:
            findings = sorted(findings, key=lambda f: -int(f.level or 0))[:MAX_FINDINGS_PER_FILE]
        # Longest first, so a value that contains another is masked whole.
        ordered = sorted(sensitive, key=len, reverse=True)
        scrubbed: dict[str, str] = {}
        for code_finding in findings:
            raw = code_finding.snippet
            if raw not in scrubbed:
                scrubbed[raw] = _scrub(raw, ordered)
            code_finding.snippet = scrubbed[raw]
        return findings

    # -- collections ------------------------------------------------------
    def scan_files(
        self,
        files: dict[str, str],
        *,
        source_type: str = "files",
        source_ref: str = "",
        skip_filter: bool = True,
    ) -> CodeScanResult:
        result = CodeScanResult(
            source_type=source_type,
            source_ref=source_ref,
            detection_mode=self.pipeline.mode.value,
            tiers=self.pipeline.finding_tiers + ["deobfuscation", "entropy", "correlation"],
        )
        judge_before = self.pipeline.judge_failures, self.pipeline.judge_partial
        for path, content in list(files.items())[:MAX_FILES]:
            if (skip_filter and not _is_scannable(path)) or not isinstance(content, str):
                result.files_skipped += 1
                continue
            if len(content.encode("utf-8", errors="replace")) > MAX_FILE_BYTES:
                result.files_skipped += 1
                continue
            result.files_scanned += 1
            result.findings.extend(self.scan_text(path, content))
        result.findings.sort(key=lambda f: (-f.level, f.file, f.line))
        result.warnings = list(self.warnings) + self.pipeline.judge_warnings(*judge_before)
        return result


# ----------------------------------------------------------------------
# Module-level entry points (backward compatible; config optional)
# ----------------------------------------------------------------------
def scan_files(
    files: dict[str, str],
    *,
    source_type: str = "files",
    source_ref: str = "",
    config: Config | None = None,
    extra_identifiers: Sequence[str] = (),
    skip_filter: bool = True,
) -> CodeScanResult:
    """Scan an in-memory ``{path: content}`` mapping. The core entry point.

    ``skip_filter=False`` scans every entry regardless of extension, for when
    the caller named the files explicitly rather than walking a tree.
    """
    scanner = CodeScanner(config, extra_identifiers=extra_identifiers)
    return scanner.scan_files(
        files, source_type=source_type, source_ref=source_ref, skip_filter=skip_filter
    )


def scan_text(path: str, text: str, *, config: Config | None = None) -> list[CodeFinding]:
    """All code findings for one file's content."""
    return CodeScanner(config).scan_text(path, text)


def scan_file(path: str | Path, *, config: Config | None = None) -> CodeScanResult:
    """Scan a single source file.

    The first instinct is usually "check this one suspicious file", so a lone
    path is a first-class input rather than an error. Extension filters are
    deliberately not applied: an explicitly named file is always scanned.
    """
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"Not a file: {path}")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"File too large (> {MAX_FILE_BYTES // 1024} KB): {path}")
    text = path.read_text(encoding="utf-8", errors="replace")
    return scan_files(
        {path.name: text},
        source_type="file",
        source_ref=str(path),
        config=config,
        skip_filter=False,
    )


def scan_path(path: str | Path, *, config: Config | None = None) -> CodeScanResult:
    """Scan whatever the user pointed at: a directory tree, a file or a zip."""
    target = Path(path)
    if target.is_dir():
        return scan_dir(target, config=config)
    if target.is_file():
        if target.suffix.lower() == ".zip":
            return scan_zip_bytes(
                target.read_bytes(), source_ref=str(target), config=config
            )
        return scan_file(target, config=config)
    raise ValueError(f"No such file or directory: {target}")


def scan_dir(root: str | Path, *, config: Config | None = None) -> CodeScanResult:
    """Scan a local directory tree (respects skip patterns and size limits)."""
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"Not a directory: {root}")
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if len(files) >= MAX_FILES or not path.is_file():
            continue
        rel = str(path.relative_to(root))
        if not _is_scannable(rel):
            continue
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            files[rel] = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return scan_files(files, source_type="dir", source_ref=str(root), config=config)


def scan_zip_bytes(
    data: bytes, *, source_ref: str = "", config: Config | None = None
) -> CodeScanResult:
    """Scan an uploaded zip archive fully in memory (zip-slip safe: nothing
    is ever extracted to disk; entries with traversal components are skipped).

    Rejects archives whose DECLARED total uncompressed size exceeds
    :data:`MAX_ZIP_UNCOMPRESSED_BYTES` *before* decompressing anything — a
    defensive check against zip-bomb archives.
    """
    files: dict[str, str] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            declared_total = sum(i.file_size for i in infos)
            if declared_total > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise ValueError(
                    f"Archive declares {declared_total} uncompressed bytes, over the "
                    f"{MAX_ZIP_UNCOMPRESSED_BYTES} limit — refusing to decompress (zip-bomb guard)."
                )
            for info in infos:
                if len(files) >= MAX_FILES:
                    continue
                name = info.filename
                if name.startswith("/") or ".." in Path(name).parts:
                    continue  # path traversal — never trust archive paths
                # GitHub archives nest everything under "<repo>-<ref>/".
                parts = Path(name).parts
                rel = str(Path(*parts[1:])) if len(parts) > 1 else name
                if not _is_scannable(rel) or info.file_size > MAX_FILE_BYTES:
                    continue
                files[rel] = zf.read(info).decode("utf-8", errors="replace")
    except zipfile.BadZipFile as exc:
        raise ValueError("Uploaded file is not a valid zip archive.") from exc
    return scan_files(files, source_type="zip", source_ref=source_ref, config=config)


def fetch_github_repo(
    repo: str,
    *,
    branch: str = "main",
    token: str = "",
    timeout: float = 30.0,
) -> bytes:
    """Download a GitHub repo archive (zip) — explicit opt-in network call.

    ``repo`` is ``owner/name``. Uses the codeload endpoint via stdlib urllib.
    A token is only needed for private repositories and is sent as a header,
    never stored. The download is streamed and capped at
    :data:`MAX_GITHUB_DOWNLOAD_BYTES` so a huge or malicious repo can't
    exhaust memory.
    """
    repo = repo.strip().strip("/")
    # Accept a full URL and reduce it to owner/name.
    m = re.match(r"^https?://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?$", repo)
    if m:
        repo = m.group(1)
    if not re.match(r"^[\w.-]+/[\w.-]+$", repo):
        raise ValueError("Repository must be 'owner/name' or a github.com URL.")
    url = f"https://codeload.github.com/{repo}/zip/refs/heads/{branch}"
    req = urllib.request.Request(url)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_GITHUB_DOWNLOAD_BYTES:
                    raise ValueError(
                        f"Repository archive exceeds the {MAX_GITHUB_DOWNLOAD_BYTES}-byte download limit."
                    )
                chunks.append(chunk)
            return b"".join(chunks)
    except urllib.error.HTTPError as exc:
        raise ValueError(
            f"GitHub returned {exc.code} for {repo}@{branch} — check the repo, branch, and token."
        ) from exc
    except urllib.error.URLError as exc:
        raise ValueError(f"Could not reach GitHub: {exc.reason}") from exc


def scan_github_repo(
    repo: str,
    *,
    branch: str = "main",
    token: str = "",
    timeout: float = 30.0,
    config: Config | None = None,
) -> CodeScanResult:
    """Download and scan a GitHub repository in one call."""
    data = fetch_github_repo(repo, branch=branch, token=token, timeout=timeout)
    result = scan_zip_bytes(data, source_ref=f"{repo}@{branch}", config=config)
    result.source_type = "github"
    return result


def scan_payload(payload: dict[str, Any], *, config: Config | None = None) -> CodeScanResult:
    """Dispatch a scan request payload (shared by web API and clients).

    Supported shapes::

        {"source": "github", "repo": "owner/name", "branch": "main", "token": "..."}
        {"source": "zip", "data": "<base64 zip>"}
        {"source": "files", "files": [{"path": "agent.py", "content": "..."}]}
    """
    source = str(payload.get("source") or "files")
    if source == "github":
        repo = str(payload.get("repo") or "")
        if not repo:
            raise ValueError("'repo' is required for a GitHub scan.")
        return scan_github_repo(
            repo,
            branch=str(payload.get("branch") or "main"),
            token=str(payload.get("token") or ""),
            config=config,
        )
    if source == "zip":
        import base64

        raw = payload.get("data")
        if not isinstance(raw, str) or not raw:
            raise ValueError("'data' (base64 zip) is required for a zip scan.")
        try:
            blob = base64.b64decode(raw, validate=True)
        except Exception as exc:  # noqa: BLE001
            raise ValueError("'data' is not valid base64.") from exc
        return scan_zip_bytes(blob, source_ref=str(payload.get("name") or "upload.zip"), config=config)
    if source == "files":
        entries = payload.get("files")
        if not isinstance(entries, list) or not entries:
            raise ValueError("'files' must be a non-empty list of {path, content}.")
        files = {
            str(e["path"]): str(e.get("content") or "")
            for e in entries
            if isinstance(e, dict) and e.get("path")
        }
        if not files:
            raise ValueError("No usable file entries found.")
        return scan_files(files, source_ref=str(payload.get("name") or ""), config=config)
    raise ValueError(f"Unknown scan source: {source!r} (use github, zip, or files).")


def dump_result(result: CodeScanResult) -> str:
    return json.dumps(result.to_dict(), indent=2)
