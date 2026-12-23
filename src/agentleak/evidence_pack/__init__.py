# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Evidence a compliance file can hold: per-framework dossiers, a manifest and PIA drafts.

* :mod:`.pack`: ``agentleak evidence-pack``, dossiers plus attestation plus manifest.
* :mod:`.dossier`: one framework's dossier.
* :mod:`.pia`: ``agentleak pia``, prefilled drafts of a Law 25 EFVP and a GDPR DPIA.

See ``docs/evidence-pack.md``.
"""

from __future__ import annotations

from .dossier import build_dossier, dossier_document
from .facts import PackError
from .pack import build_pack, verify_pack
from .pia import build_pia
from .render import to_html, to_markdown

__all__ = [
    "PackError",
    "build_dossier",
    "build_pack",
    "build_pia",
    "dossier_document",
    "to_html",
    "to_markdown",
    "verify_pack",
]
