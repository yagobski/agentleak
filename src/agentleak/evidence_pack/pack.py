# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Build and verify an evidence pack: dossiers, attestation and a manifest.

Layout of a pack directory::

    report.json                       the report, byte for byte
    attestation.intoto.dsse.json      the signed Statement (attestation.intoto.json when unsigned)
    evidence.cdx.json                 CycloneDX 1.7 declarations for the chosen frameworks
    controls.csv                      optional control inventory
    assessment-results.oscal.json     optional OSCAL assessment results
    frameworks/<id>.json|.md|.html    one dossier per framework
    index.md                          what the pack holds
    manifest.json                     SHA-256 and size of every file above
    manifest.dsse.json                the manifest signed with the same key (signed packs only)

The manifest is canonical JSON and names the tool, its version and the
report's own timestamp, so the same report gives the same pack.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from .. import __version__
from ..attest import cyclonedx, dsse
from ..attest.canonical import canonical_json, sha256_bytes, sha256_file
from ..attest.statement import (
    PREDICATE_TYPE,
    AttestError,
    build_statement,
    check_statement,
    statement_bytes,
)
from .dossier import LABEL, LABEL_FR, build_dossier, dossier_document
from .exports import controls_csv, oscal_assessment_results
from .facts import PackError, ensure_report
from .render import to_html, to_markdown

__all__ = ["MANIFEST_SCHEMA", "MANIFEST_PAYLOAD_TYPE", "build_pack", "verify_pack"]

MANIFEST_SCHEMA = "agentleak.evidence-pack/1"
MANIFEST_PAYLOAD_TYPE = "application/vnd.agentleak.evidence-pack-manifest+json"


#: A framework id becomes a file name (``frameworks/<id>.md``). The report is
#: an input: an id is used as a name only if it is one of these characters.
_FRAMEWORK_ID = re.compile(r"[a-z0-9_]+")


def _inside(root: Path, relative: str) -> Path:
    """``root / relative``, refused unless it resolves to a path under ``root``."""
    target = root / relative
    if not target.resolve().is_relative_to(root.resolve()):
        raise PackError(f"refusing to write outside the pack directory: {relative!r}")
    return target


def _pretty(data: Any) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")


def build_pack(
    report_path: str | os.PathLike[str],
    out_dir: str | os.PathLike[str],
    *,
    frameworks: list[str] | None = None,
    sign_key: str | None = None,
    trace: str | None = None,
    commit: str | None = None,
    files: list[str] | None = None,
    threshold: int | None = None,
    config: str | None = None,
    check_reproduction: bool = True,
    lang: str = "en",
    exports: list[str] | None = None,
) -> dict[str, Any]:
    """Write the pack for ``report_path`` into ``out_dir`` and return its manifest.

    ``frameworks`` are framework ids of the report's scope; ``None`` means
    every framework the report assessed.
    """
    if lang not in {"en", "fr"}:
        raise PackError("--lang is fr or en")
    formats = set(exports or [])
    if formats - {"csv", "oscal"}:
        raise PackError("--export accepts csv and oscal")
    raw = Path(report_path).read_bytes()
    try:
        report = ensure_report(json.loads(raw.decode("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PackError(f"{report_path} is not JSON: {exc}") from exc
    in_scope = [str(fw.get("id")) for fw in report["compliance"].get("frameworks") or []]
    chosen = list(dict.fromkeys(frameworks)) if frameworks else in_scope
    unknown = [fw for fw in chosen if fw not in in_scope]
    if unknown:
        raise PackError(
            f"not in the report's framework scope: {', '.join(unknown)} (in scope: {', '.join(in_scope)})"
        )
    unusable = [fw for fw in chosen if not _FRAMEWORK_ID.fullmatch(fw)]
    if unusable:
        raise PackError(
            "framework id(s) that cannot name a file (a-z, 0-9 and '_' only): "
            + ", ".join(repr(fw) for fw in unusable)
        )
    out = Path(out_dir)
    if out.exists() and any(out.iterdir()):
        raise PackError(f"{out} is not empty: a pack is written to a new or empty directory")
    (out / "frameworks").mkdir(parents=True, exist_ok=True)
    report_sha = sha256_bytes(raw)
    written: dict[str, bytes] = {"report.json": raw}

    try:
        statement = build_statement(
            report_path, trace=trace, commit=commit, files=files, threshold=threshold,
            config=config, check_reproduction=check_reproduction,
        )
    except AttestError as exc:
        raise PackError(str(exc)) from exc
    # In the pack the report is always called report.json.
    for entry in statement["subject"] + statement["predicate"]["evidence"]:
        if entry.get("digest", {}).get("sha256") == report_sha:
            entry["name"] = "report.json"
    payload = statement_bytes(statement)
    attestation: dict[str, Any] = {"present": True, "predicate_type": PREDICATE_TYPE}
    if sign_key:
        envelope = dsse.sign(payload, sign_key)
        name, body = "attestation.intoto.dsse.json", canonical_json(envelope) + b"\n"
        attestation.update(signed=True, keyid=envelope["signatures"][0]["keyid"])
    else:
        name, body = "attestation.intoto.json", payload + b"\n"
        attestation.update(signed=False)
    written[name] = body
    attestation.update(file=name, sha256=sha256_bytes(body))

    bom = cyclonedx.build_bom(report, raw, report_name="report.json", frameworks=chosen)
    written["evidence.cdx.json"] = _pretty(bom)

    fr = lang == "fr"
    dossiers = []
    index_rows = []
    for framework_id in chosen:
        dossier = build_dossier(report, framework_id, report_sha, attestation)
        dossiers.append(dossier)
        document = dossier_document(dossier, lang)
        written[f"frameworks/{framework_id}.json"] = _pretty(dossier)
        written[f"frameworks/{framework_id}.md"] = to_markdown(document).encode("utf-8")
        written[f"frameworks/{framework_id}.html"] = to_html(document).encode("utf-8")
        summary = dossier["summary"]
        index_rows.append([
            dossier["framework"]["name"], f"frameworks/{framework_id}.md", summary["controls"],
            summary["at_risk"], summary["ok"], summary["not_assessed"],
        ])
    if "csv" in formats:
        written["controls.csv"] = controls_csv(dossiers, str(report.get("agentleak_version") or ""))
    if "oscal" in formats:
        written["assessment-results.oscal.json"] = _pretty(oscal_assessment_results(dossiers, report_sha))

    signature_label = ("signée" if sign_key else "non signée") if fr else ("signed" if sign_key else "not signed")
    written["index.md"] = to_markdown({
        "title": (f"Preuves d'essai pour l'exécution {report.get('run_id')}" if fr else
                  f"Evidence pack: run {report.get('run_id')}"),
        "label": LABEL_FR if fr else LABEL,
        "lang": lang,
        "facts": [["Outil" if fr else "Tool", f"agentleak {__version__}"],
                  ["Empreinte SHA-256 du rapport" if fr else "Report SHA-256", report_sha],
                  ["Date de création" if fr else "Generated at", str(report.get("generated_at"))],
                  ["Attestation", f"{name} ({signature_label})"]],
        "sections": [
            {"title": "Dossiers", "blocks": [{
                "type": "table",
                "columns": (["Cadre", "Dossier", "Contrôles", "À risque", "Sans constat", "Non évalués"] if fr
                            else ["Framework", "Dossier", "Controls", "At risk", "Without finding", "Not assessed"]),
                "rows": index_rows,
            }]},
            {"title": "Vérification" if fr else "Verify", "blocks": [{"type": "p", "text": (
                "Depuis ce répertoire, exécutez `agentleak evidence-pack verify .` pour vérifier chaque "
                "fichier à partir de manifest.json. Ajoutez `--public-key KEY.pub` pour vérifier les signatures."
                if fr else
                "Run `agentleak evidence-pack verify <this directory>` to check every file against "
                "manifest.json; add `--public-key KEY.pub` to also check the signatures."
            )}]},
        ],
    }).encode("utf-8")

    for relative, data in written.items():
        target = _inside(out, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "tool": {"name": "agentleak", "version": __version__},
        "label": LABEL,
        "run_id": str(report.get("run_id") or ""),
        "generated_at": str(report.get("generated_at") or ""),
        "frameworks": chosen,
        "attestation": {"file": name, "signed": bool(sign_key), "predicateType": PREDICATE_TYPE},
        "files": [
            {"path": relative, "sha256": sha256_bytes(data), "bytes": len(data)}
            for relative, data in sorted(written.items())
        ],
    }
    # A missing language means English in the original pack format.
    if fr or formats:
        manifest["lang"] = lang
    manifest_bytes = canonical_json(manifest)
    (out / "manifest.json").write_bytes(manifest_bytes + b"\n")
    if sign_key:
        signed = dsse.sign(manifest_bytes, sign_key, MANIFEST_PAYLOAD_TYPE)
        (out / "manifest.dsse.json").write_bytes(canonical_json(signed) + b"\n")
    return manifest


def verify_pack(pack_dir: str | os.PathLike[str], public_key: Any = None) -> dict[str, Any]:
    """Check a pack directory. Raises :class:`PackError` on the first problem.

    Without a key: every file listed in the manifest exists with the listed
    SHA-256, and the directory holds no file the manifest does not list. With
    a key: also the signature on the manifest and on the attestation, and the
    attestation's digest of ``report.json``.
    """
    root = Path(pack_dir)
    try:
        manifest_bytes = (root / "manifest.json").read_bytes().rstrip(b"\n")
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PackError(f"no readable manifest.json in {root}: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
        raise PackError(f"manifest.json is not an {MANIFEST_SCHEMA} manifest")
    listed: dict[str, str] = {}
    for entry in manifest.get("files") or []:
        relative = str(entry.get("path") or "")
        target = (root / relative).resolve()
        if not relative or root.resolve() not in target.parents:
            raise PackError(f"the manifest names a path outside the pack: {relative!r}")
        if not target.is_file():
            raise PackError(f"{relative} is listed in the manifest and missing")
        actual = sha256_file(target)
        if actual != entry.get("sha256"):
            raise PackError(f"{relative} was changed: sha256 {actual}, manifest {entry.get('sha256')}")
        listed[relative] = actual
    own = {"manifest.json", "manifest.dsse.json"}
    present = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    extra = sorted(present - set(listed) - own)
    if extra:
        raise PackError("file(s) not listed in the manifest: " + ", ".join(extra))
    result: dict[str, Any] = {
        "files": len(listed), "signatures_checked": False,
        "signed": bool((manifest.get("attestation") or {}).get("signed")),
        "manifest_sha256": sha256_bytes(manifest_bytes),
    }
    if public_key is None:
        return result
    if not result["signed"]:
        raise PackError("the pack is not signed: there is no signature to check with this key")
    try:
        envelope = json.loads((root / "manifest.dsse.json").read_text(encoding="utf-8"))
        signed_manifest, keyid = dsse.verify(envelope, public_key, MANIFEST_PAYLOAD_TYPE)
        if signed_manifest != manifest_bytes:
            raise PackError("manifest.json differs from the signed manifest")
        attestation = json.loads((root / str(manifest["attestation"]["file"])).read_text(encoding="utf-8"))
        payload, _ = dsse.verify(attestation, public_key)
        check_statement(payload, artifacts=[str(root / "report.json")])
    except (OSError, json.JSONDecodeError, KeyError, dsse.EnvelopeError, AttestError) as exc:
        raise PackError(f"signature check failed: {exc}") from exc
    result.update(signatures_checked=True, keyid=keyid)
    return result
