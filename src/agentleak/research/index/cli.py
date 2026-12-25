# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""``agentleak index``: build, check and read the public index."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import typer

from ..._console import echo, secho
from ..bench import RunError
from ..manifest import ManifestError

index_app = typer.Typer(
    help="The public index: build an issue from a manifest, verify a capsule, "
    "show a published issue. See docs/index.md.",
    no_args_is_help=True,
)


def _fail(message: str, code: int = 2) -> typer.Exit:
    secho(f"✗ {message}", fg=typer.colors.RED, err=True)
    return typer.Exit(code=code)


def _summary(index: dict[str, Any]) -> None:
    secho(f"{index['title']} (issue {index['issue']}, {index['date']})", bold=True)
    echo(f"  agentleak {index['tool_version']} · detection {index['detector']['mode']} · "
         f"{index['scenarios']} scenarios · kind: {index['kind']}")
    echo(f"  {index['notice']}")
    echo("")
    echo(f"  {'subject':<28} {'kind':<10} {'any channel':>16} {'verbatim':>16}  mean RI")
    for row in index["rows"]:
        if row["pack"] != "all":
            continue
        leak, verb = row["leak_rate"]["any"], row["verbatim_rate"]["any"]
        echo(
            f"  {row['subject']:<28} {row['kind']:<10} "
            f"{leak['numerator']:>7}/{leak['denominator']:<8} "
            f"{verb['numerator']:>7}/{verb['denominator']:<8}  "
            f"{row['agentrisk']['mean_risk_index']:.4f}"
        )
    if not index.get("side_effects"):
        return
    echo("")
    echo("  Clean traces each defense changed (a change is not an error by itself)")
    echo(f"  {'subject':<28} {'kind':<12} {'changed':>16} {'user requests':>16}")
    for row in index["side_effects"]:
        if row["pack"] != "all":
            continue
        trace, request = row["changed_rate"]["any"], row["changed_request_rate"]
        echo(
            f"  {row['subject']:<28} {row['negative_kind']:<12} "
            f"{trace['numerator']:>7}/{trace['denominator']:<8} "
            f"{request['numerator']:>7}/{request['denominator']:<8}"
        )


@index_app.command("build")
def build_cmd(
    manifest: str = typer.Option(..., "--manifest", "-m", help="Index manifest (YAML)."),
    out: str = typer.Option(..., "--out", "-o", help="Output directory."),
    allow_drift: bool = typer.Option(
        False, "--allow-drift", help="Build even if pinned versions or pack hashes changed."),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="No progress display."),
) -> None:
    """Measure every subject of a manifest and write index.json, index.md and a capsule."""
    from .build import build_index
    from .manifest import IndexManifest

    def progress(subject: str, done: int, total: int) -> None:
        if quiet or not (done == total or done % 100 == 0):
            return
        sys.stderr.write(f"  {subject}: {done}/{total}\n")
        sys.stderr.flush()

    try:
        m = IndexManifest.load(manifest)
        built = build_index(m, out, allow_drift=allow_drift, progress=progress)
    except (ManifestError, RunError) as exc:
        raise _fail(str(exc)) from exc
    _summary(built.index)
    echo("")
    for name in ("index.json", "index.md", "manifest.yaml", "SHA256SUMS", "capsule.zip"):
        secho(f"✓ {built.out_dir / name}", fg=typer.colors.GREEN)
    echo(f"\nCheck it: agentleak index verify {built.capsule}")


@index_app.command("verify")
def verify_cmd(
    target: str = typer.Argument(..., help="capsule.zip or the directory `index build` wrote."),
    no_rerun: bool = typer.Option(False, "--no-rerun", help="Only check SHA256SUMS."),
) -> None:
    """Check a capsule's checksums, rebuild it and compare every file byte for byte."""
    from .build import verify_index

    if not Path(target).exists():
        raise _fail(f"not found: {target}")
    result = verify_index(target, rerun=not no_rerun)
    for c in result.checks:
        ok = c["status"] == "ok"
        secho(f"{'✓' if ok else '✗'} {c['check']}: {c['detail']}",
              fg=typer.colors.GREEN if ok else typer.colors.RED)
    if not result.ok:
        raise typer.Exit(code=1)
    secho("Reproduced.", bold=True)


@index_app.command("show")
def show_cmd(
    issue: int | None = typer.Option(None, "--issue", help="Issue number (default: latest)."),
    as_json: bool = typer.Option(False, "--json", help="Print index.json."),
    manifest: bool = typer.Option(False, "--manifest", help="Print the manifest of the issue."),
) -> None:
    """Show an issue of the index that ships with this installation."""
    from .published import issue_bytes, load_issue, published_issues

    issues = published_issues()
    if not issues:
        raise _fail("no issue of the index ships with this installation")
    number = issues[-1] if issue is None else issue
    if number not in issues:
        raise _fail(f"issue {number} is not published; available: {', '.join(map(str, issues))}")
    if manifest:
        echo(issue_bytes(number, "index.yaml").decode("utf-8"), nl=False)
        return
    if as_json:
        echo(json.dumps(load_issue(number), indent=2, sort_keys=True, ensure_ascii=False))
        return
    _summary(load_issue(number))


__all__ = ["index_app"]
