# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""``agentleak evidence-pack`` and ``agentleak pia``, registered by :func:`register`."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import typer

from .._console import echo, secho
from ..attest.canonical import sha256_bytes
from .facts import PackError
from .pack import build_pack, verify_pack
from .pia import TEMPLATES, build_pia
from .render import to_html, to_markdown

_PACK_HELP = """Write the evidence pack of a report: one dossier per framework, an attestation, a manifest.

\b
  agentleak evidence-pack report.json --framework law25 --framework gdpr -o pack/
  agentleak evidence-pack report.json --all-in-scope --sign-key key.pem -o pack/
  agentleak evidence-pack verify pack/ --public-key key.pem.pub

\b
Each dossier lists the framework's controls with their citation, what was
tested, the masked findings, the action plan and what the test does not cover.
Evidence of testing for a compliance file, not a statement of compliance.
"""


def _fail(message: str, code: int = 2) -> typer.Exit:
    secho(f"✗ {message}", fg=typer.colors.RED, err=True)
    return typer.Exit(code=code)


def register(app: typer.Typer) -> None:
    @app.command("evidence-pack", help=_PACK_HELP)
    def evidence_pack(
        target: str = typer.Argument(..., metavar="REPORT|verify", help="A report JSON, or the word `verify`."),
        pack_dir: str | None = typer.Argument(None, metavar="[PACK_DIR]", help="With `verify`: the pack directory."),
        framework: list[str] = typer.Option([], "--framework", help="Framework id, e.g. gdpr, law25, eu_ai_act, hipaa, iso_42001 (repeatable)."),
        all_in_scope: bool = typer.Option(False, "--all-in-scope", help="Every framework the report assessed."),
        lang: str = typer.Option("en", "--lang", help="Dossier and index language (fr or en)."),
        export: list[str] = typer.Option([], "--export", help="Additional evidence files (csv | oscal, repeatable)."),
        output: str | None = typer.Option(None, "--output", "-o", help="New or empty directory to write the pack to."),
        sign_key: str | None = typer.Option(None, "--sign-key", envvar="AGENTLEAK_ATTEST_KEY",
                                            help="Ed25519 private key (PEM): signs the attestation and the manifest."),
        trace: str | None = typer.Option(None, "--trace", "-t", help="The trace that was analysed (attestation subject)."),
        commit: str | None = typer.Option(None, "--commit", help="Full git commit id of the tested agent."),
        subject: list[str] = typer.Option([], "--subject", help="A file of the tested agent (repeatable)."),
        threshold: int | None = typer.Option(None, "--threshold", min=0, max=100, help="Also claim privacy_score >= this."),
        config: str | None = typer.Option(None, "--config", "-c", help="Config of the original run, for the re-analysis."),
        no_reproduce: bool = typer.Option(False, "--no-reproduce", help="Do not analyse the trace again before attesting."),
        public_key: str | None = typer.Option(None, "--public-key", help="verify: also check the signatures with this key."),
    ) -> None:
        if target == "verify":
            if not pack_dir:
                raise _fail("verify needs the pack directory: agentleak evidence-pack verify PACK_DIR")
            try:
                key = None
                if public_key:
                    from ..core.signing import load_public_key

                    key = load_public_key(public_key)
                result = verify_pack(pack_dir, key)
            except PackError as exc:
                secho(f"✗ not valid: {exc}", fg=typer.colors.RED, err=True)
                raise typer.Exit(code=1) from exc
            except (OSError, ValueError, RuntimeError) as exc:
                raise _fail(str(exc)) from exc
            secho(f"✓ {result['files']} file(s) match manifest.json (sha256 {result['manifest_sha256']})",
                  fg=typer.colors.GREEN)
            if result["signatures_checked"]:
                secho(f"✓ manifest and attestation signed by key {result['keyid']}", fg=typer.colors.GREEN)
            elif result["signed"]:
                echo("  Signatures not checked: pass --public-key KEY.pub.")
            else:
                echo("  The pack is not signed: the manifest shows the files agree with each other, "
                     "not who wrote them.")
            return
        if pack_dir is not None:
            raise _fail(f"unexpected argument {pack_dir!r}")
        if not framework and not all_in_scope:
            raise _fail("name at least one --framework, or pass --all-in-scope")
        if framework and all_in_scope:
            raise _fail("use --framework or --all-in-scope, not both")
        if not output:
            raise _fail("name the output directory with -o")
        try:
            manifest = build_pack(
                target, output, frameworks=None if all_in_scope else framework, sign_key=sign_key,
                trace=trace, commit=commit, files=subject, threshold=threshold, config=config,
                check_reproduction=not no_reproduce, lang=lang, exports=export,
            )
        except (PackError, OSError, ValueError, RuntimeError) as exc:
            raise _fail(str(exc)) from exc
        secho(f"✓ evidence pack: {output} ({len(manifest['files'])} files, "
              f"{len(manifest['frameworks'])} framework(s))", fg=typer.colors.GREEN)
        echo(f"  attestation: {manifest['attestation']['file']} "
             f"({'signed' if manifest['attestation']['signed'] else 'not signed; add --sign-key KEY.pem'})")
        echo(f"  check it later with: agentleak evidence-pack verify {output}")

    @app.command()
    def pia(
        report: str = typer.Argument(..., help="A report JSON written by `agentleak run`."),
        template: str = typer.Option(..., "--template", help="law25 (Québec EFVP) | gdpr-dpia (GDPR Art. 35)."),
        lang: str | None = typer.Option(None, "--lang", help="fr | en. Default: fr for law25, en for gdpr-dpia."),
        fmt: str = typer.Option("markdown", "--format", "-f", help="markdown | html | json."),
        output: str | None = typer.Option(None, "--output", "-o", help="Output file, or - for stdout."),
        config: str | None = typer.Option(None, "--config", "-c", help="agentleak.yaml, to prefill the defences configured."),
    ) -> None:
        """Prefill a draft privacy impact assessment from a report.

        Fills in what the run shows (data categories, flows per channel and
        recipient, sensitive categories, measures, risks from the findings)
        and marks every field the organisation must write. A draft prepared
        from test evidence, not legal advice.
        """
        formats = {"markdown": "md", "md": "md", "html": "html", "json": "json"}
        if template not in TEMPLATES:
            raise _fail(f"unknown --template {template!r}: use {', '.join(TEMPLATES)}")
        if lang is not None and lang not in {"fr", "en"}:
            raise _fail("--lang is fr or en")
        if fmt not in formats:
            raise _fail("--format is markdown, html or json")
        path = Path(report)
        try:
            raw = path.read_bytes()
            cfg = None
            if config:
                from ..core.config import Config

                cfg = Config.load(config)
            draft = build_pia(json.loads(raw.decode("utf-8")), sha256_bytes(raw), template, lang, cfg)
        except (OSError, ValueError) as exc:
            raise _fail(str(exc)) from exc
        extension = formats[fmt]
        if extension == "md":
            text = to_markdown(draft["document"])
        elif extension == "html":
            text = to_html(draft["document"])
        else:
            text = json.dumps(draft, indent=2, ensure_ascii=False) + "\n"
        if output == "-":
            sys.stdout.write(text)
            return
        target = Path(output) if output else path.with_name(
            f"{path.name.removesuffix('.json')}.pia-{template}.{draft['lang']}.{extension}"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        secho(f"✓ draft ({template}, {draft['lang']}): {target}", fg=typer.colors.GREEN)
        echo(f"  {len(draft['blanks'])} field(s) left for the organisation. "
             "Draft prepared from test evidence, not legal advice.")
