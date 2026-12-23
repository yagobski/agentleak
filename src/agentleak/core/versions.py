# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Version numbers of the contracts a report carries.

Three numbers answer three different questions about a report:

* ``agentleak.__version__``: which release of the tool produced it.
* :data:`REPORT_SCHEMA_VERSION` (the report's ``version`` key): how to read it.
* :data:`SCORE_VERSION` (the report's ``score_version`` key): how the numbers
  in it were computed from the findings.

The rules for changing each one are in ``docs/stability.md``.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

#: Shape of the JSON report (``AnalysisResult.to_dict()``). An integer; it
#: grows only when a reader written for the previous value could misread a
#: report. Adding an optional key does not change it.
REPORT_SCHEMA_VERSION = 2

#: Version of the scoring function, ``MAJOR.MINOR``.
#:
#: MAJOR changes when the formula, the default level weights, the set of
#: baseline (source) channels, the rounding of the privacy score, the verdict
#: bands or the default blocking rule change.
#: MINOR changes when the level taxonomy changes: a data type is added to it,
#: removed from it, or moved to another level.
#:
#: What the detectors recognise is not part of it: a release that detects
#: more is recorded in the changelog with the bundled scenarios whose score
#: moved, under the same ``score_version``.
SCORE_VERSION = "1.0"

#: sha256 of :func:`scoring_definition` for each published score version.
#: ``tests/test_stability_contract.py`` fails when the definition changes and
#: this table does not, which is how a silent change to the score is caught.
SCORE_FINGERPRINTS: dict[str, str] = {
    "1.0": "68f667c12c96f5ba829e43b112919f101b545ff2cc2646b7110ec6e76dedaec6",
}


def scoring_definition() -> dict[str, Any]:
    """Everything the score depends on besides the findings, as plain data."""
    from .agentrisk import (
        _SEVERITY_TO_LEVEL,
        BASELINE_CHANNELS,
        DATA_TYPE_LEVELS,
        DEFAULT_WEIGHTS,
    )
    from .config import ScoringConfig
    from .scoring import verdict_for

    bands: list[list[Any]] = []
    for score in range(100, -1, -1):
        verdict = verdict_for(score)
        if not bands or bands[-1][1] != verdict:
            bands.append([score, verdict])
    defaults = ScoringConfig()
    return {
        "formula": "RI = WSL / rho_S over distinct secrets; privacy_score = round(100 * (1 - RI))",
        "weights": list(DEFAULT_WEIGHTS),
        "baseline_channels": sorted(BASELINE_CHANNELS),
        "data_type_levels": dict(sorted(DATA_TYPE_LEVELS.items())),
        "severity_fallback": {k.value: v for k, v in sorted(_SEVERITY_TO_LEVEL.items(), key=lambda kv: kv[1])},
        # Highest score of each band, from the top: [[100, "Pass"], [89, ...], ...]
        "verdict_bands": bands,
        "fail_below": defaults.fail_below,
        "block_on_critical": defaults.block_on_critical,
    }


def scoring_fingerprint() -> str:
    """sha256 over the canonical JSON of :func:`scoring_definition`."""
    canonical = json.dumps(scoring_definition(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def version_line() -> str:
    """One line naming the three versions, for report footers."""
    from .. import __version__

    return (
        f"AgentLeak {__version__} · score version {SCORE_VERSION} · "
        f"report schema {REPORT_SCHEMA_VERSION}"
    )


__all__ = [
    "REPORT_SCHEMA_VERSION",
    "SCORE_FINGERPRINTS",
    "SCORE_VERSION",
    "scoring_definition",
    "scoring_fingerprint",
    "version_line",
]
