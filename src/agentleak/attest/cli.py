# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""``agentleak attest``, registered on the main Typer app by :func:`register`."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import typer

from .._console import echo, secho
from . import cyclonedx, dsse
from .canonical import canonical_json
from .statement import (
    ASSURANCE_LEVELS,
    DEFAULT_EVALUATOR,
    AttestError,
    build_statement,
    check_statement,
    statement_bytes,
)

_HELP = """Turn a report into a signed attestation, or verify one.

\b
  agentleak attest report.json --sign-key key.pem      in-toto Statement in a DSSE envelope
  agentleak attest report.json                         the unsigned Statement
  agentleak attest report.json --format cyclonedx      CycloneDX 1.7 declarations
  agentleak attest verify report.intoto.dsse.json --public-key key.pem.pub --artifact report.json

\b
Name what was tested with --trace, --commit and --subject; they become the
subject of the Statement. Create a key pair with `agentleak evidence --keygen
key.pem`. The result is evidence of testing, not a statement of compliance.
"""

_FORMATS = {
    "intoto": ".intoto.dsse.json",
    "statement": ".intoto.json",
    "predicate": ".predicate.json",
    "cyclonedx": ".cdx.json",
}


def _fail(message: str, code: int = 2) -> typer.Exit:
    secho(f"✗ {message}", fg=typer.colors.RED, err=True)
    return typer.Exit(code=code)


def _write(output: str | None, default: Path, data: bytes) -> str:
    if output == "-":
        sys.stdout.write(data.decode("utf-8") + "\n")
        return "-"
    path = Path(output) if output else default
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data + b"\n")
    return str(path)


def _verify(envelope_path: str | None, public_key: str | None, artifacts: list[str],
            commit: str | None, as_json: bool) -> None:
    if not envelope_path:
        raise _fail("verify needs the envelope: agentleak attest verify ENVELOPE --public-key KEY.pub")
    if not public_key:
        raise _fail("verify needs --public-key: without it nothing ties the envelope to a signer")
    try:
        envelope = json.loads(Path(envelope_path).read_text(encoding="utf-8"))
        from ..core.signing import load_public_key

        key = load_public_key(public_key)
    except (OSError, ValueError, RuntimeError) as exc:
        raise _fail(str(exc)) from exc
    try:
        payload, keyid = dsse.verify(envelope, key)
        result = check_statement(payload, artifacts=artifacts, commit=commit)
    except (dsse.EnvelopeError, AttestError, OSError) as exc:
        if as_json:
            echo(json.dumps({"valid": False, "error": str(exc)}, indent=2))
        else:
            secho(f"✗ not valid: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    predicate = result["statement"]["predicate"]
    summary: dict[str, Any] = {
        "valid": True,
        "keyid": keyid,
        "predicateType": result["statement"]["predicateType"],
        "passed": result["passed"],
        "privacyScore": predicate["result"]["privacyScore"],
        "verdict": predicate["result"]["verdict"],
        "evaluatedAt": predicate["evaluatedAt"],
        "checked": result["checked"],
        "unchecked": result["unchecked"],
    }
    if as_json:
        echo(json.dumps(summary, indent=2))
        return
    secho(f"✓ signature valid (key {keyid or 'unnamed'})", fg=typer.colors.GREEN)
    for item in result["checked"]:
        secho(f"✓ {item.get('file') or item.get('commit')} matches {item['matches']}", fg=typer.colors.GREEN)
    for label in result["unchecked"]:
        echo(f"  not checked: {label} (no file given for it)")
    echo(
        f"  score {summary['privacyScore']}, verdict {summary['verdict']}, "
        f"claims {'passed' if summary['passed'] else 'failed'}, evaluated {summary['evaluatedAt']}"
    )


def register(app: typer.Typer) -> None:
    @app.command(help=_HELP)
    def attest(
        target: str = typer.Argument(..., metavar="REPORT|verify", help="A report JSON, or the word `verify`."),
        envelope: str | None = typer.Argument(None, metavar="[ENVELOPE]", help="With `verify`: the DSSE envelope."),
        sign_key: str | None = typer.Option(
            None, "--sign-key", envvar="AGENTLEAK_ATTEST_KEY",
            help="Ed25519 private key (PEM) that signs the Statement (pip install 'agentleak\\[sign]').",
        ),
        fmt: str = typer.Option("intoto", "--format", "-f", help="intoto | statement | predicate | cyclonedx."),
        output: str | None = typer.Option(None, "--output", "-o", help="Output file, or - for stdout."),
        trace: str | None = typer.Option(None, "--trace", "-t", help="The trace that was analysed (a subject)."),
        commit: str | None = typer.Option(None, "--commit", help="Full git commit id of the tested agent (a subject)."),
        subject: list[str] = typer.Option([], "--subject", help="A file of the tested agent (repeatable)."),
        threshold: int | None = typer.Option(None, "--threshold", min=0, max=100,
                                             help="Also claim privacy_score >= this."),
        evaluator: str = typer.Option(DEFAULT_EVALUATOR, "--evaluator", help="URI of the party that ran the test."),
        assurance_level: str = typer.Option("self_attested", "--assurance-level",
                                            help=" | ".join(ASSURANCE_LEVELS) + " (your own declaration)."),
        config: str | None = typer.Option(None, "--config", "-c", help="Config of the original run, for the re-analysis."),
        no_reproduce: bool = typer.Option(False, "--no-reproduce", help="Do not analyse the trace again before attesting."),
        framework: list[str] = typer.Option([], "--framework", help="cyclonedx: only these framework ids (repeatable)."),
        public_key: str | None = typer.Option(None, "--public-key", help="verify: the signer's Ed25519 public key (PEM)."),
        artifact: list[str] = typer.Option([], "--artifact", help="verify: a file whose SHA-256 must be in the Statement (repeatable)."),
        as_json: bool = typer.Option(False, "--json", help="verify: print the result as JSON."),
    ) -> None:
        if target == "verify":
            _verify(envelope, public_key, artifact, commit, as_json)
            return
        if envelope is not None:
            raise _fail(f"unexpected argument {envelope!r}")
        if fmt not in _FORMATS:
            raise _fail(f"unknown --format {fmt!r}: use {', '.join(_FORMATS)}")
        if assurance_level not in ASSURANCE_LEVELS:
            raise _fail(f"--assurance-level must be one of {', '.join(ASSURANCE_LEVELS)}")
        if sign_key and fmt != "intoto":
            raise _fail("--sign-key signs the in-toto form only; drop it or use --format intoto")
        report_path = Path(target)
        default = report_path.with_name(report_path.name.removesuffix(".json") + _FORMATS[fmt])
        try:
            if fmt == "cyclonedx":
                raw = report_path.read_bytes()
                bom = cyclonedx.build_bom(
                    json.loads(raw.decode("utf-8")), raw, report_name=report_path.name,
                    frameworks=framework or None, evaluator_id=evaluator,
                    third_party=assurance_level == "third_party",
                )
                written = _write(output, default, json.dumps(bom, indent=2, ensure_ascii=False).encode("utf-8"))
                if written != "-":
                    secho(f"✓ CycloneDX {cyclonedx.SPEC_VERSION} declarations: {written}", fg=typer.colors.GREEN)
                return
            statement = build_statement(
                report_path, trace=trace, commit=commit, files=subject, threshold=threshold,
                evaluator_id=evaluator, assurance_level=assurance_level, config=config,
                check_reproduction=not no_reproduce,
            )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise _fail(str(exc)) from exc
        predicate = statement["predicate"]
        if fmt == "predicate":
            written = _write(output, default, canonical_json(predicate))
        elif sign_key:
            try:
                signed = dsse.sign(statement_bytes(statement), sign_key)
            except (OSError, ValueError, RuntimeError) as exc:
                raise _fail(str(exc)) from exc
            written = _write(output, default, canonical_json(signed))
        else:
            fallback = report_path.with_name(report_path.name.removesuffix(".json") + _FORMATS["statement"])
            written = _write(output, fallback, statement_bytes(statement))
        if written == "-":
            return
        kind = {"predicate": "predicate"}.get(fmt, "signed attestation" if sign_key else "unsigned Statement")
        secho(f"✓ {kind}: {written}", fg=typer.colors.GREEN)
        if fmt != "predicate" and not sign_key:
            echo("  Not signed. Add --sign-key KEY.pem, or sign it elsewhere (see docs/attestation.md).")
        reproduction = predicate["reproduction"]
        echo(
            f"  subject: {', '.join(s.get('name', '_') for s in statement['subject'])} "
            f"({predicate['subjectProfile']}); score {predicate['result']['privacyScore']}, "
            f"claims {'passed' if predicate['passed'] else 'failed'}; re-analysis "
            + ("matched" if reproduction.get("performed") else f"not performed ({reproduction.get('reason')})")
        )

    @app.command()
    def aivss(
        report: str = typer.Argument(..., help="A report JSON written by `agentleak run`."),
        assessment: str | None = typer.Option(
            None, "--assessment",
            help="JSON object: finding id -> {cvss_score, cvss_vector, LC, CP, AP, RH, ES} set by an assessor.",
        ),
        output: str | None = typer.Option(None, "--output", "-o", help="Output file, or - for stdout."),
    ) -> None:
        """Add the optional OWASP AIVSS v1.0 block to a report.

        Each finding gets its ASI identifiers and an AIVSS vector. A trace
        does not settle the five agentic metrics and carries no CVSS v4.0
        score, so they are X and no AIVSS value is given unless --assessment
        supplies them. The AgentRisk score and the verdict are not touched.
        """
        from .. import aivss as engine

        path = Path(report)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
                raise ValueError("not an AgentLeak report: expected the JSON written by `agentleak run`")
            given = json.loads(Path(assessment).read_text(encoding="utf-8")) if assessment else None
            if given is not None and not isinstance(given, dict):
                raise ValueError("the assessment file is a JSON object keyed by finding id")
            data["aivss"] = engine.evaluate(data, given)
        except (OSError, ValueError) as exc:
            raise _fail(str(exc)) from exc
        default = path.with_name(path.name.removesuffix(".json") + ".aivss.json")
        written = _write(output, default, json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
        if written != "-":
            block = data["aivss"]
            secho(f"✓ report with AIVSS block: {written}", fg=typer.colors.GREEN)
            echo(f"  status {block['status']}: {block['findings_scored']} of {block['findings_total']} finding(s) scored")

