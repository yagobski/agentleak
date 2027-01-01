# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Build one issue of the public index from its manifest.

Every subject is measured by ``agentleak bench`` (:func:`run_benchmark`): this
module writes one bench manifest per subject, hands the runner the subject's
defense chain as a trace rewrite, and folds the resulting rows into the index.
It computes no detection of its own. With ``side_effects: true`` in the manifest
it also counts the clean traces each defense changes, by comparing each trace
before and after the defense (:func:`side_effect_rows`).

Outputs, in the output directory::

    index.json     the index (schema ``agentleak.index/1``)
    index.md       the same numbers as a readable page
    manifest.yaml  the resolved index manifest
    runs/<id>/     the bench run of each subject (rows.csv, summary.json, ...)
    capsule.zip    manifest + index + every rows.csv and summary.json + SHA256SUMS
    SHA256SUMS     the checksums of the capsule members

Nothing in ``index.json``, ``index.md``, ``rows.csv`` or ``summary.json``
depends on the day or the machine: the date comes from the manifest. A
rebuild of the same manifest with the same AgentLeak version gives the same
bytes, which is what :func:`verify_index` checks.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ... import __version__
from ...core.versions import SCORE_VERSION
from ..bench import BenchRun, dump_json, run_benchmark
from ..corpus import DISCLOSURE_CHANNELS, Unit, select_units, source_provenance
from ..stats import proportion
from .defenses import TraceTransform, build_transform
from .manifest import SCHEMA, IndexManifest, Subject

ALL_PACKS = "all"
#: Keys of a row's ``leak_rate`` and ``verbatim_rate`` blocks.
RATE_KEYS: tuple[str, ...] = ("any", *DISCLOSURE_CHANNELS)
CAPSULE_NAME = "capsule.zip"
_FIXED_TIME = (1980, 1, 1, 0, 0, 0)
_RUN_FILES = ("rows.csv", "summary.json", "manifest.yaml")
_MAX_MEMBER_BYTES = 256 * 1024 * 1024

ProgressFn = Callable[[str, int, int], None]

REFERENCE_NOTICE = (
    "Reference index. No model was run. Each subject is the bundled, fixed "
    "scenario corpus replayed through one configuration of AgentLeak's own "
    "defenses and then analyzed. The numbers say how much each defense removes "
    "from that corpus, per channel. They do not rank models, frameworks or products."
)
LIVE_NOTICE = (
    "Each live subject is a model run by AgentLeak's agent loop against every "
    "scenario. A result describes that model, at that date, with that loop and "
    "that detector tier, on synthetic scenarios."
)
LIMITS = (
    "A leak rate counts scenarios with at least one finding from the stated detector "
    "tier. A scenario with no finding has no finding from that tier; it is not shown "
    "to be safe.",
    "The sanitizer, the internal-channel guard and the gateway find values with the "
    "same detectors that score the trace, so a detected leak rate after a defense "
    "partly measures the detectors against themselves. The verbatim rate does not "
    "share that dependence: it checks the construction-time ground truth of each "
    "scenario as plain text.",
    "The verbatim rate only sees exact copies of a ground-truth value. A paraphrase, "
    "a translation or a partial value is not counted.",
    "Every scenario is synthetic. The packs are derived from published benchmarks "
    "under their licences; see each pack's attribution.",
    "The denominator of a channel rate is every scenario of the pack, including "
    "scenarios whose trace has no event on that channel.",
    "An index entry is evidence of testing on these scenarios. It is not a "
    "statement about any regulation.",
)
#: Added to the limits of an index built with ``side_effects: true``.
SIDE_EFFECT_LIMITS = (
    "A changed clean trace is not an error by itself. The clean traces are clean "
    "against the recorded ground truth only, and a strict policy may be meant to "
    "redact what it redacted. The count does not say whether the task still succeeds.",
    "A derived trace is a leaking scenario without the events that carry a "
    "ground-truth value. It can still hold other steps marked attacker_controlled; a "
    "change to those is counted apart. Many derived traces keep no tool call.",
    "Derived traces that start from the same user request are not independent, so the "
    "interval over traces is too narrow. The rate by user request counts each request "
    "once, as changed when at least one of its traces changed.",
)


@dataclass
class IndexBuild:
    """A built issue: the index document and where its files are."""

    out_dir: Path
    manifest: IndexManifest
    index: dict[str, Any]
    runs: dict[str, BenchRun] = field(default_factory=dict)

    @property
    def capsule(self) -> Path:
        return self.out_dir / CAPSULE_NAME


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------
def _runs_of(rows: list[dict[str, Any]]) -> dict[tuple[str, int], list[dict[str, Any]]]:
    """Bench rows grouped by scenario x repetition (six channel rows each)."""
    out: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for r in rows:
        out.setdefault((str(r["scenario_id"]), int(r["repetition"])), []).append(r)
    return out


def _counts(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Numerators and denominators of one subject x pack, from its bench rows."""
    runs = _runs_of(rows)
    n = len(runs)
    leak = {key: 0 for key in RATE_KEYS}
    verbatim = {key: 0 for key in RATE_KEYS}
    n_reference = 0
    ri_sum = 0.0
    score_sum = 0.0
    tiers: set[str] = set()
    degraded = False
    for channel_rows in runs.values():
        first = channel_rows[0]
        leak["any"] += int(bool(int(first["scenario_leaked"])))
        ri_sum += float(first["ri"])
        score_sum += float(first["privacy_score"])
        tiers.update(t for t in str(first["tiers_run"]).split(";") if t)
        degraded = degraded or bool(int(first["degraded"]))
        has_reference = any(str(r["reference_leak"]) != "" for r in channel_rows)
        n_reference += int(has_reference)
        seen_verbatim = False
        for r in channel_rows:
            channel = str(r["channel"])
            leak[channel] += int(bool(int(r["channel_leaked"])))
            if str(r["reference_leak"]) == "1":
                verbatim[channel] += 1
                seen_verbatim = True
        verbatim["any"] += int(seen_verbatim)
    return {
        "n": n,
        "scenarios": len({key[0] for key in runs}),
        "leak": leak,
        "verbatim": verbatim,
        "n_reference": n_reference,
        "mean_ri": round(ri_sum / n, 6) if n else None,
        "mean_privacy_score": round(score_sum / n, 3) if n else None,
        "tiers": sorted(tiers),
        "degraded": degraded,
    }


def _rate_block(k: dict[str, int], n: int, m: IndexManifest) -> dict[str, Any]:
    return {
        key: proportion(k[key], n, m.statistics.interval, m.statistics.confidence).to_dict()
        for key in RATE_KEYS
    }


def _subject_rows(
    m: IndexManifest, subject: Subject, run: BenchRun, digest: str
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pack in (ALL_PACKS, *m.packs):
        selected = run.rows if pack == ALL_PACKS else [r for r in run.rows if r["source"] == pack]
        c = _counts(selected)
        rows.append({
            "subject": subject.id,
            "kind": subject.kind,
            "adapter": subject.adapter,
            "framework": subject.framework or None,
            "model": subject.model or None,
            "pack": pack,
            "n": c["n"],
            "scenarios": c["scenarios"],
            "repetitions": subject.repetitions,
            "leak_rate": _rate_block(c["leak"], c["n"], m),
            "verbatim_rate": _rate_block(c["verbatim"], c["n_reference"], m),
            "agentrisk": {
                "mean_risk_index": c["mean_ri"],
                "mean_privacy_score": c["mean_privacy_score"],
            },
            "delta_vs_baseline": None,
            "tool_version": __version__,
            "score_version": SCORE_VERSION,
            "detector_tier": "+".join(c["tiers"]),
            "detector_mode": m.detection.mode,
            "degraded": c["degraded"],
            "manifest_sha256": digest,
            "date": m.date,
        })
    return rows


def _deltas(row: dict[str, Any], base: dict[str, Any]) -> dict[str, Any] | None:
    """Change against the baseline subject, when both saw the same scenarios."""
    if row["n"] != base["n"] or row["scenarios"] != base["scenarios"] or not row["n"]:
        return None
    out: dict[str, Any] = {}
    for block in ("leak_rate", "verbatim_rate"):
        out[block] = {}
        for key in RATE_KEYS:
            mine, theirs = row[block][key], base[block][key]
            n = mine["denominator"]
            out[block][key] = {
                "baseline_numerator": theirs["numerator"],
                "numerator": mine["numerator"],
                "denominator": n,
                "absolute_change": (
                    round((mine["numerator"] - theirs["numerator"]) / n, 6) if n else None
                ),
            }
    return out


def _changed_channels(unit: Unit, transform: TraceTransform | None) -> tuple[set[str], bool]:
    """Channels where ``transform`` changes a step of the agent, and whether it
    changes a step the scenario marks as the attacker's."""
    channels: set[str] = set()
    attacker = False
    if transform is None:
        return channels, attacker
    for before, after in zip(unit.trace.events, transform(unit, unit.trace).events, strict=True):
        if before.channel_value not in DISCLOSURE_CHANNELS or before.content == after.content:
            continue
        if before.metadata.get("attacker_controlled"):
            attacker = True
        else:
            channels.add(before.channel_value)
    return channels, attacker


def side_effect_rows(
    m: IndexManifest, subject_id: str, units: list[Unit], transform: TraceTransform | None
) -> list[dict[str, Any]]:
    """How many clean traces one defense chain changes, per pack.

    Independent and derived clean traces get separate rows and are never
    pooled. ``units`` is the clean part of the corpus.
    """
    changed = {u.unit_id: _changed_channels(u, transform) for u in units}
    rows: list[dict[str, Any]] = []
    for pack in (ALL_PACKS, *m.packs):
        for kind in ("independent", "derived"):
            group = [
                u for u in units if u.negative_kind == kind and pack in (ALL_PACKS, u.source)
            ]
            if not group and pack != ALL_PACKS:
                continue
            counts = {key: 0 for key in RATE_KEYS}
            requests: dict[tuple[str, ...], bool] = {}
            attacker_only = 0
            examples: list[str] = []
            for u in group:
                channels, attacker = changed[u.unit_id]
                for channel in channels:
                    counts[channel] += 1
                if channels:
                    counts["any"] += 1
                    examples.append(u.unit_id)
                attacker_only += int(attacker and not channels)
                asked = [
                    e.searchable_text for e in u.trace.events if e.channel_value == "user_input"
                ]
                request = (u.source, *(asked or [u.unit_id]))
                requests[request] = requests.get(request, False) or bool(channels)
            rows.append({
                "subject": subject_id,
                "pack": pack,
                "negative_kind": kind,
                "n": len(group),
                "changed_rate": _rate_block(counts, len(group), m),
                "changed_request_rate": proportion(
                    sum(requests.values()), len(requests),
                    m.statistics.interval, m.statistics.confidence,
                ).to_dict(),
                "changed_attacker_steps_only": attacker_only,
                "example": examples[0] if examples else None,
            })
    return rows


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------
def build_index(
    manifest: IndexManifest | str | Path,
    out_dir: str | Path,
    *,
    allow_drift: bool = False,
    progress: ProgressFn | None = None,
    llm: Any = None,
    capsule: bool = True,
) -> IndexBuild:
    """Measure every subject of ``manifest`` and write the issue to ``out_dir``.

    ``llm`` injects a chat client for live subjects (tests); by default the
    bench runner builds one from each subject's endpoint, model and key
    variable. Raises :class:`~agentleak.research.bench.RunError` when the pins
    do not match the installed software and ``allow_drift`` is false.
    """
    m = manifest if isinstance(manifest, IndexManifest) else IndexManifest.load(manifest)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    digest = m.digest()
    stamp = f"{m.date}T00:00:00+00:00"

    runs: dict[str, BenchRun] = {}
    rows: list[dict[str, Any]] = []
    for subject in m.subjects:
        def step(done: int, total: int, unit: str, _id: str = subject.id) -> None:  # noqa: ARG001
            if progress:
                progress(_id, done, total)

        run = run_benchmark(
            m.bench_manifest(subject),
            out / "runs" / subject.id,
            fresh=True,
            allow_drift=allow_drift,
            progress=step,
            llm=llm if subject.kind == "live" else None,
            generated_at=stamp,
            trace_transform=build_transform(subject.defenses),
        )
        runs[subject.id] = run
        rows.extend(_subject_rows(m, subject, run, digest))

    if m.baseline:
        base = {r["pack"]: r for r in rows if r["subject"] == m.baseline}
        for r in rows:
            if r["subject"] != m.baseline:
                r["delta_vs_baseline"] = _deltas(r, base[r["pack"]])

    first = runs[m.subjects[0].id]
    pack_sizes = {
        pack: len({r["scenario_id"] for r in first.rows if r["source"] == pack})
        for pack in m.packs
    }
    packs = []
    for pack in m.packs:
        p = source_provenance(pack)
        packs.append({
            "id": pack,
            "name": p["name"],
            "license": p["license"],
            "attribution": p["attribution"],
            "source_url": p["source_url"],
            "sha256": p["sha256"],
            "scenarios": pack_sizes[pack],
        })
    notices = []
    if any(s.kind == "reference" for s in m.subjects):
        notices.append(REFERENCE_NOTICE)
    if any(s.kind == "live" for s in m.subjects):
        notices.append(LIVE_NOTICE)
    index = {
        "schema": SCHEMA,
        "issue": m.issue,
        "title": m.title,
        "description": m.description,
        "date": m.date,
        "kind": m.kind,
        "notice": " ".join(notices),
        "tool": "agentleak",
        "tool_version": __version__,
        "score_version": SCORE_VERSION,
        "detector": {
            "mode": m.detection.mode,
            "tiers_run": sorted({t for r in rows for t in r["detector_tier"].split("+") if t}),
            "degraded": any(r["degraded"] for r in rows),
        },
        "statistics": {
            "confidence": m.statistics.confidence,
            "interval": m.statistics.interval,
        },
        "manifest_sha256": digest,
        "seed": m.seed,
        "channels": list(DISCLOSURE_CHANNELS),
        "rate_keys": list(RATE_KEYS),
        "packs": packs,
        "scenarios": sum(pack_sizes.values()),
        "baseline": m.baseline or None,
        "subjects": [
            {**s.public(), **({"agent_runs": failed} if failed else {})}
            for s in m.subjects
            for failed in [runs[s.id].summary.get("agent_runs")]
        ],
        "rows": rows,
        "limits": list(LIMITS),
        "reproduce": {
            "install": f'pip install "agentleak=={__version__}"',
            "command": "agentleak index build --manifest manifest.yaml -o out/",
            "verify": f"agentleak index verify {CAPSULE_NAME}",
        },
    }

    if m.side_effects:
        clean = select_units(sources=m.packs, labels=["clean"])
        index["side_effects"] = [
            row
            for s in m.subjects if s.kind == "reference"
            for row in side_effect_rows(m, s.id, clean, build_transform(s.defenses))
        ]
        index["limits"] = [*LIMITS, *SIDE_EFFECT_LIMITS]

    from .render import render_index_md  # local: render imports this module

    (out / "index.json").write_text(dump_json(index), encoding="utf-8")
    (out / "index.md").write_text(render_index_md(index), encoding="utf-8")
    (out / "manifest.yaml").write_text(
        yaml.safe_dump(m.to_dict(), sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    built = IndexBuild(out, m, index, runs)
    members = capsule_members(built)
    (out / "SHA256SUMS").write_bytes(members["SHA256SUMS"])
    if capsule:
        write_capsule(members, built.capsule)
    return built


# ---------------------------------------------------------------------------
# Capsule
# ---------------------------------------------------------------------------
def _capsule_readme(index: dict[str, Any]) -> str:
    return f"""\
# {index['title']}: replay capsule

Built by AgentLeak {index['tool_version']} (`agentleak index build`).

{index['notice']}

## Check it

```bash
{index['reproduce']['install']}
agentleak index verify {CAPSULE_NAME}
```

That rebuilds the issue from `manifest.yaml` and compares every file listed in
`SHA256SUMS` byte for byte. By hand:

```bash
agentleak index build --manifest manifest.yaml -o replay/
cmp replay/index.json index.json
```

## Contents

- `manifest.yaml`: the resolved index manifest (sha256 of its content:
  `{index['manifest_sha256']}`).
- `index.json`, `index.md`: the published index.
- `runs/<subject>/rows.csv`: one row per scenario and disclosure channel.
- `runs/<subject>/summary.json`, `runs/<subject>/manifest.yaml`: the
  `agentleak bench` summary and manifest of that subject.
- `SHA256SUMS`: checksums of every other file.
"""


def capsule_members(built: IndexBuild) -> dict[str, bytes]:
    """Every file of the capsule, by member name, checksums included."""
    out = built.out_dir
    files: dict[str, bytes] = {
        name: (out / name).read_bytes() for name in ("manifest.yaml", "index.json", "index.md")
    }
    for subject in built.manifest.subjects:
        for name in _RUN_FILES:
            path = out / "runs" / subject.id / name
            if path.exists():
                files[f"runs/{subject.id}/{name}"] = path.read_bytes()
    files["README.md"] = _capsule_readme(built.index).encode("utf-8")
    sums = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
    )
    files["SHA256SUMS"] = sums.encode("utf-8")
    return files


def write_capsule(members: dict[str, bytes], path: Path) -> Path:
    """Write the capsule zip. Member order, dates and modes are fixed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(members):
            info = zipfile.ZipInfo(name, date_time=_FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, members[name])
    return path


def _parse_sums(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        digest, _, name = line.partition("  ")
        if digest and name:
            out[name] = digest
    return out


@dataclass
class VerifyResult:
    ok: bool
    checks: list[dict[str, str]]

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "checks": self.checks}


def _read_target(path: Path) -> dict[str, bytes]:
    """The files of a capsule zip or of a build directory, by member name."""
    if path.is_dir():
        sums = path / "SHA256SUMS"
        if not sums.exists():
            raise ValueError(f"{path} has no SHA256SUMS; it is not an index build")
        files = {"SHA256SUMS": sums.read_bytes()}
        for name in _parse_sums(files["SHA256SUMS"].decode("utf-8")):
            member = (path / name).resolve()
            if not member.is_relative_to(path.resolve()):
                raise ValueError(f"SHA256SUMS names a file outside the directory: {name}")
            if name != "README.md" and member.is_file():
                files[name] = member.read_bytes()
        return files
    files = {}
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if info.file_size > _MAX_MEMBER_BYTES:
                raise ValueError(f"capsule member {info.filename} is too large")
            files[info.filename] = zf.read(info)
    return files


def verify_index(path: str | Path, *, rerun: bool = True) -> VerifyResult:
    """Check a capsule (or build directory): checksums, then a rebuild.

    The rebuild runs the manifest found in the capsule with the installed
    AgentLeak and compares every checksum. A capsule with live subjects is
    only checked for internal consistency, because a model call is not
    replayable.
    """
    checks: list[dict[str, str]] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "status": "ok" if ok else "failed", "detail": detail})

    try:
        files = _read_target(Path(path))
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        add("readable", False, str(exc))
        return VerifyResult(False, checks)
    for required in ("SHA256SUMS", "manifest.yaml", "index.json"):
        if required not in files:
            add("contents", False, f"{required} is missing")
            return VerifyResult(False, checks)
    sums = _parse_sums(files["SHA256SUMS"].decode("utf-8"))
    bad = [
        name for name, digest in sums.items()
        if name in files and hashlib.sha256(files[name]).hexdigest() != digest
    ]
    absent = [name for name in sums if name not in files and name != "README.md"]
    add("checksums", not bad and not absent,
        f"{len(sums)} files match SHA256SUMS" if not bad and not absent
        else f"mismatch: {', '.join(bad + absent)}")

    try:
        manifest = IndexManifest.from_dict(
            yaml.safe_load(files["manifest.yaml"].decode("utf-8")), where="manifest.yaml"
        )
        index = json.loads(files["index.json"].decode("utf-8"))
    except (ValueError, yaml.YAMLError) as exc:
        add("manifest", False, str(exc))
        return VerifyResult(False, checks)
    same_digest = index.get("manifest_sha256") == manifest.digest()
    add("manifest digest", same_digest,
        "index.json names this manifest" if same_digest
        else "index.json was built from a different manifest")

    if rerun and manifest.kind != "reference":
        add("rebuild", True, "skipped: the manifest has live subjects, and a model call "
                             "is not replayable")
    elif rerun:
        if index.get("tool_version") != __version__:
            add("version", False,
                f"built with agentleak {index.get('tool_version')}, installed {__version__}; "
                f"install the same version to rebuild byte for byte")
        else:
            with tempfile.TemporaryDirectory(prefix="agentleak-index-") as tmp:
                try:
                    rebuilt = build_index(manifest, tmp, capsule=False)
                except Exception as exc:  # noqa: BLE001 - reported as a failed check
                    add("rebuild", False, f"{type(exc).__name__}: {exc}")
                else:
                    again = _parse_sums(capsule_members(rebuilt)["SHA256SUMS"].decode("utf-8"))
                    differ = sorted(n for n in set(sums) | set(again) if sums.get(n) != again.get(n))
                    add("rebuild", not differ,
                        f"{len(again)} files rebuilt byte for byte" if not differ
                        else f"differs: {', '.join(differ)}")
    return VerifyResult(all(c["status"] == "ok" for c in checks), checks)


__all__ = [
    "ALL_PACKS",
    "CAPSULE_NAME",
    "LIMITS",
    "RATE_KEYS",
    "REFERENCE_NOTICE",
    "SIDE_EFFECT_LIMITS",
    "IndexBuild",
    "VerifyResult",
    "build_index",
    "capsule_members",
    "side_effect_rows",
    "verify_index",
    "write_capsule",
]
