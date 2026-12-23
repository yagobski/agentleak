# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Turn an AgentLeak report into evidence other tools can verify.

* :mod:`.statement`: the report as an in-toto Statement v1.
* :mod:`.dsse`: the Statement in a DSSE envelope signed with Ed25519.
* :mod:`.cyclonedx`: the same evidence as CycloneDX 1.7 declarations.

See ``docs/attestation.md``.
"""

from __future__ import annotations

from .canonical import canonical_json, sha256_bytes, sha256_file
from .cyclonedx import build_bom
from .dsse import PAYLOAD_TYPE, EnvelopeError, pae, sign, verify
from .statement import (
    PREDICATE_TYPE,
    STATEMENT_TYPE,
    AttestError,
    build_statement,
    check_statement,
    statement_bytes,
)

__all__ = [
    "PAYLOAD_TYPE",
    "PREDICATE_TYPE",
    "STATEMENT_TYPE",
    "AttestError",
    "EnvelopeError",
    "build_bom",
    "build_statement",
    "canonical_json",
    "check_statement",
    "pae",
    "sha256_bytes",
    "sha256_file",
    "sign",
    "statement_bytes",
    "verify",
]
