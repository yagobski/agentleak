# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""The attestation and evidence-pack docs name real commands and options, and keep their claim limits."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import typer.main

from agentleak import aivss
from agentleak.attest.statement import PREDICATE_TYPE
from agentleak.cli import app
from agentleak.evidence_pack.pia import SOURCES

DOCS = Path(__file__).resolve().parent.parent / "docs"
PAGES = ["attestation.md", "evidence-pack.md", "aiuc-1-crosswalk.md"]


def _text(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def _commands() -> dict[str, set[str]]:
    group = typer.main.get_command(app)
    return {
        name: {opt for param in command.params for opt in getattr(param, "opts", []) if opt.startswith("--")}
        for name, command in group.commands.items()  # type: ignore[attr-defined]
    }


@pytest.mark.parametrize("page", PAGES)
def test_documented_commands_and_options_exist(page: str):
    commands = _commands()
    text = _text(page)
    blocks = re.findall(r"```(?:bash|yaml)\n(.*?)```", text, flags=re.DOTALL)
    for block in blocks:
        joined = block.replace("\\\n", " ")
        for line in joined.splitlines():
            match = re.search(r"\bagentleak ([a-z-]+)(.*)", line)
            if not match or "pip install" in line:
                continue
            name, rest = match.group(1), match.group(2)
            assert name in commands, f"{page}: unknown command {name!r}"
            for option in re.findall(r"(?<![\w-])(--[a-z][a-z-]*)", rest.split("|")[0].split("#")[0]):
                assert option in commands[name], f"{page}: `agentleak {name}` has no {option}"


@pytest.mark.parametrize("page", PAGES)
def test_pages_keep_the_claim_limits_and_the_prose_rules(page: str):
    text = _text(page)
    assert "\u2014" not in text and "\u2013" not in text  # no dashes used as punctuation
    lowered = text.lower()
    assert "evidence of testing" in lowered
    for phrase in ("is compliant with", "certified to iso", "guarantees"):
        assert phrase not in lowered


def test_the_specifications_are_pinned_where_the_code_pins_them():
    attestation = _text("attestation.md")
    assert PREDICATE_TYPE in attestation
    for pin in ("29674a5492e0ffed62a23c8f47a1111db86e6422",   # in-toto/attestation PR 575
                "e3812a5945cb419e3829a416ea7fbed3e725bae2",   # in-toto/attestation main, spec v1
                "52dc6af1178c975df9b4e880ed34fee682daa7de",   # CycloneDX/specification
                aivss.SPEC["commit"], aivss.SPEC["pdf_sha256"]):
        assert pin in attestation
    notice = (DOCS.parent / "tests" / "fixtures" / "cyclonedx" / "NOTICE.md").read_text(encoding="utf-8")
    assert "52dc6af1178c975df9b4e880ed34fee682daa7de" in notice and "Apache-2.0" in notice
    pack = _text("evidence-pack.md")
    for source in SOURCES.values():
        assert source["url"] in pack
    assert "2026-12-22" in pack
    crosswalk = _text("aiuc-1-crosswalk.md")
    assert "15 October 2026" in crosswalk and "never a" in crosswalk
