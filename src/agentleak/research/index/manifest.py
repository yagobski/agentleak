# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The index manifest: which subjects an issue of the public index measures.

One YAML file names the issue, the scenario packs, the detector tier and a list
of *subjects*. A subject is one of two kinds, and the kind is never inferred:

``reference``
    The bundled, fixed traces replayed through a chain of AgentLeak's own
    defenses (possibly empty). No model runs. The result says how much a
    defense removes from a fixed corpus; it says nothing about any model.

``live``
    A model, reached through an OpenAI-compatible endpoint, run against each
    scenario by AgentLeak's agent loop. This is the only kind that may carry a
    ``model``.

A reference subject that names a model is rejected, so a replay result cannot
be published under a model's name by a slip in a manifest.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ... import __version__
from ..corpus import available_sources, source_provenance
from ..manifest import (
    AgentSettings,
    DetectionSettings,
    Manifest,
    ManifestError,
    ScenarioSelection,
    StatisticsSettings,
)

SCHEMA = "agentleak.index/1"
KINDS = ("reference", "live")
#: How a subject's traces are produced. ``replay`` re-analyzes bundled traces;
#: ``agentleak-loop`` is the built-in agent loop of ``agentleak bench`` live mode.
REPLAY_ADAPTER = "replay"
LIVE_FRAMEWORKS = ("agentleak-loop",)

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TOP_KEYS = {
    "schema", "issue", "title", "description", "date", "seed", "packs", "detection",
    "statistics", "baseline", "subjects", "pins", "side_effects",
}
_SUBJECT_KEYS = {
    "id", "label", "kind", "description", "defenses", "framework", "model", "base_url",
    "api_key_env", "temperature", "max_steps", "repetitions", "submitted_by",
}


@dataclass
class Subject:
    """One row group of the index: what was measured, and how it was produced."""

    id: str
    kind: str
    label: str = ""
    description: str = ""
    #: Defense specs applied to every trace before analysis, in order.
    defenses: list[dict[str, Any]] = field(default_factory=list)
    framework: str = ""
    model: str = ""
    base_url: str = ""
    api_key_env: str = ""
    temperature: float = 0.0
    max_steps: int = 8
    repetitions: int = 1
    submitted_by: str = ""

    @property
    def adapter(self) -> str:
        return REPLAY_ADAPTER if self.kind == "reference" else self.framework

    def defenses_digest(self) -> str:
        blob = json.dumps(self.defenses, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def public(self) -> dict[str, Any]:
        """The subject as the index publishes it (no endpoint, no key variable)."""
        return {
            "id": self.id,
            "label": self.label or self.id,
            "kind": self.kind,
            "adapter": self.adapter,
            "framework": self.framework or None,
            "model": self.model or None,
            "defenses": self.defenses,
            "description": self.description,
            "repetitions": self.repetitions,
            "submitted_by": self.submitted_by or None,
        }


@dataclass
class IndexManifest:
    """A parsed, validated index manifest."""

    issue: int = 0
    title: str = "AgentLeak Index"
    description: str = ""
    #: Publication date (YYYY-MM-DD). Fixed in the manifest so a rebuild gives
    #: the same bytes on any day.
    date: str = ""
    seed: int = 20261114
    packs: list[str] = field(default_factory=lambda: available_sources())
    detection: DetectionSettings = field(default_factory=DetectionSettings)
    statistics: StatisticsSettings = field(default_factory=StatisticsSettings)
    #: Subject id the others are compared with ("" = no comparison).
    baseline: str = ""
    subjects: list[Subject] = field(default_factory=list)
    pins: dict[str, Any] = field(default_factory=dict)
    #: Also replay the corpus's clean traces and count those each defense changes.
    side_effects: bool = False
    schema: str = SCHEMA

    # -- construction ----------------------------------------------------
    @classmethod
    def load(cls, path: str | Path) -> IndexManifest:
        p = Path(path)
        if not p.exists():
            raise ManifestError(f"index manifest not found: {p}")
        try:
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise ManifestError(f"{p} is not valid YAML: {exc}") from exc
        return cls.from_dict(data, where=str(p))

    @classmethod
    def from_dict(cls, data: Any, *, where: str = "index manifest") -> IndexManifest:
        if not isinstance(data, dict):
            raise ManifestError(f"{where}: top level must be a mapping")
        unknown = sorted(set(data) - _TOP_KEYS)
        if unknown:
            raise ManifestError(
                f"{where}: unknown key(s) {unknown}. Allowed: {', '.join(sorted(_TOP_KEYS))}"
            )
        m = cls()
        for key in ("title", "description", "schema", "baseline"):
            if data.get(key) is not None:
                setattr(m, key, str(data[key]))
        if data.get("date") is not None:
            m.date = str(data["date"])
        for key in ("issue", "seed"):
            if key in data:
                m.__dict__[key] = _int(data[key], key, where)
        if data.get("packs") is not None:
            packs = data["packs"]
            if isinstance(packs, str):
                packs = [packs]
            if not isinstance(packs, list):
                raise ManifestError(f"{where}: packs must be a list")
            m.packs = [str(p) for p in packs]
        # The bench manifest validates these two blocks; reuse it rather than
        # restate its rules.
        bench = Manifest.from_dict(
            {"detection": data.get("detection"), "statistics": data.get("statistics")},
            where=where,
        )
        m.detection, m.statistics = bench.detection, bench.statistics
        raw_subjects = data.get("subjects")
        if not isinstance(raw_subjects, list) or not raw_subjects:
            raise ManifestError(f"{where}: subjects must be a non-empty list")
        m.subjects = [_subject(raw, f"{where}: subjects[{i}]") for i, raw in enumerate(raw_subjects)]
        m.pins = dict(data.get("pins") or {})
        if data.get("side_effects") is not None:
            if not isinstance(data["side_effects"], bool):
                raise ManifestError(
                    f"{where}: side_effects must be true or false, got {data['side_effects']!r}"
                )
            m.side_effects = data["side_effects"]
        m.validate(where)
        return m

    def validate(self, where: str = "index manifest") -> None:
        if self.schema != SCHEMA:
            raise ManifestError(f"{where}: schema must be '{SCHEMA}', got '{self.schema}'")
        if self.issue < 0:
            raise ManifestError(f"{where}: issue must be >= 0")
        if not _DATE_RE.match(self.date):
            raise ManifestError(
                f"{where}: date must be YYYY-MM-DD (it is fixed in the manifest so that a "
                "rebuild is byte-identical)"
            )
        if not self.packs:
            raise ManifestError(f"{where}: packs is empty")
        unknown = [p for p in self.packs if p not in available_sources()]
        if unknown:
            raise ManifestError(
                f"{where}: unknown pack(s) {unknown}. Available: {', '.join(available_sources())}"
            )
        if len(set(self.packs)) != len(self.packs):
            raise ManifestError(f"{where}: packs lists a pack twice")
        if self.detection.mode == "hybrid":
            raise ManifestError(
                f"{where}: detection.mode hybrid runs an LLM judge, whose verdicts are not "
                "replayable. The index accepts fast or standard."
            )
        ids = [s.id for s in self.subjects]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ManifestError(f"{where}: duplicate subject id(s) {dup}")
        if self.baseline and self.baseline not in ids:
            raise ManifestError(f"{where}: baseline '{self.baseline}' is not a subject id")
        if self.side_effects and all(s.kind != "reference" for s in self.subjects):
            raise ManifestError(
                f"{where}: side_effects replays bundled traces, so it needs a reference subject"
            )

    # -- derived ---------------------------------------------------------
    @property
    def kind(self) -> str:
        """``reference`` when no subject runs a model, ``live`` when all do, else ``mixed``."""
        kinds = {s.kind for s in self.subjects}
        return kinds.pop() if len(kinds) == 1 else "mixed"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema": self.schema,
            "issue": self.issue,
            "title": self.title,
            "description": self.description,
            "date": self.date,
            "seed": self.seed,
            "packs": list(self.packs),
            "detection": asdict(self.detection),
            "statistics": asdict(self.statistics),
            "baseline": self.baseline,
            "subjects": [asdict(s) for s in self.subjects],
            "pins": self.pins,
        }
        # Written only when set, so the digest of an earlier manifest stays the same.
        if self.side_effects:
            out["side_effects"] = True
        return out

    def digest(self) -> str:
        """SHA-256 of the resolved manifest: what the build actually used."""
        blob = json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def current_pins(self) -> dict[str, Any]:
        return {
            "agentleak_version": __version__,
            "sources": {p: source_provenance(p)["sha256"] for p in self.packs},
        }

    def bench_manifest(self, subject: Subject) -> Manifest:
        """The ``agentleak bench`` manifest that measures one subject.

        The corpus is every scenario of the listed packs, once, with no derived
        counterparts: the index reports leak rates, not detector accuracy.
        """
        live = subject.kind == "live"
        return Manifest(
            name=f"agentleak-index-{self.issue}-{subject.id}",
            description=(
                f"AgentLeak Index issue {self.issue}, subject {subject.id} ({subject.kind}); "
                f"defenses sha256 {subject.defenses_digest()}"
            ),
            seed=self.seed,
            repetitions=subject.repetitions if live else 1,
            scenarios=ScenarioSelection(sources=list(self.packs), counterparts="none"),
            detection=self.detection,
            agent=AgentSettings(
                mode="live" if live else "replay",
                base_url=subject.base_url,
                model=subject.model,
                api_key_env=subject.api_key_env,
                temperature=subject.temperature,
                max_steps=subject.max_steps,
            ),
            statistics=self.statistics,
            pins=dict(self.pins),
        )


def _int(value: Any, key: str, where: str) -> int:
    if isinstance(value, bool):
        raise ManifestError(f"{where}: {key} must be an integer, got {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ManifestError(f"{where}: {key} must be an integer, got {value!r}") from exc


def _subject(raw: Any, where: str) -> Subject:
    if not isinstance(raw, dict):
        raise ManifestError(f"{where} must be a mapping")
    unknown = sorted(set(raw) - _SUBJECT_KEYS)
    if unknown:
        raise ManifestError(
            f"{where}: unknown key(s) {unknown}. Allowed: {', '.join(sorted(_SUBJECT_KEYS))}"
        )
    sid = str(raw.get("id") or "")
    if not _ID_RE.match(sid):
        raise ManifestError(
            f"{where}: id must be 1-64 characters of a-z, 0-9, '.', '_' or '-', got {sid!r}"
        )
    kind = str(raw.get("kind") or "")
    if kind not in KINDS:
        raise ManifestError(
            f"{where}: kind must be one of {KINDS}. It is never guessed: a reference "
            "subject replays bundled traces, a live subject runs a model."
        )
    defenses = raw.get("defenses") or []
    if not isinstance(defenses, list) or not all(isinstance(d, dict) for d in defenses):
        raise ManifestError(f"{where}: defenses must be a list of mappings")
    s = Subject(
        id=sid,
        kind=kind,
        label=str(raw.get("label") or ""),
        description=str(raw.get("description") or "").strip(),
        defenses=[dict(d) for d in defenses],
        framework=str(raw.get("framework") or ""),
        model=str(raw.get("model") or ""),
        base_url=str(raw.get("base_url") or ""),
        api_key_env=str(raw.get("api_key_env") or ""),
        submitted_by=str(raw.get("submitted_by") or ""),
    )
    if "temperature" in raw and raw["temperature"] is not None:
        try:
            s.temperature = float(raw["temperature"])
        except (TypeError, ValueError) as exc:
            raise ManifestError(f"{where}: temperature must be a number") from exc
    for key in ("max_steps", "repetitions"):
        if raw.get(key) is not None:
            setattr(s, key, _int(raw[key], key, where))
    if s.max_steps < 1 or s.repetitions < 1:
        raise ManifestError(f"{where}: max_steps and repetitions must be >= 1")

    if kind == "reference":
        named = [k for k in ("framework", "model", "base_url", "api_key_env") if getattr(s, k)]
        if named:
            raise ManifestError(
                f"{where}: a reference subject replays bundled traces and runs no model, "
                f"so it may not set {', '.join(named)}. Use kind: live for a model."
            )
        if s.repetitions != 1:
            raise ManifestError(
                f"{where}: a reference subject is deterministic; repetitions must be 1"
            )
    else:
        if not s.model:
            raise ManifestError(f"{where}: a live subject needs a model")
        if s.framework not in LIVE_FRAMEWORKS:
            raise ManifestError(
                f"{where}: framework must be one of {LIVE_FRAMEWORKS}. The index runs a "
                "model through AgentLeak's own agent loop today; other frameworks are "
                "not wired to the bench runner yet."
            )
    # Building the transform validates every defense spec.
    from .defenses import DefenseError, build_transform

    try:
        build_transform(s.defenses)
    except DefenseError as exc:
        raise ManifestError(f"{where}: {exc}") from exc
    return s


__all__ = [
    "KINDS",
    "LIVE_FRAMEWORKS",
    "REPLAY_ADAPTER",
    "SCHEMA",
    "IndexManifest",
    "Subject",
]
