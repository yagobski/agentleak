# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""CLI entry points shared by pack and bench."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from .._console import echo, secho
from .catalog import catalog, install, installed, manifest
from .evaluate import evaluate, unified
from .formats import Record
from .inputs import dataset, read_runs

pack_app = typer.Typer(help="Install and test versioned benchmark bridges.", no_args_is_help=True)


@pack_app.command("list")
def list_cmd() -> None:
    """Show available versions and scenario IDs."""
    for p in catalog(local=True):
        state = "installed" if p["installed"] else "available"
        echo(f"{p['id']} {p['version']} ({state}) · {p['name']} · {', '.join(p['scenarios'])}")


@pack_app.command("install")
def install_cmd(pack: str) -> None:
    """Install a reviewed local bridge and synthetic controls. No downloads."""
    try:
        version = install(pack)
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    echo(f"{pack} {version} installed. Run agentleak pack run {pack}")


def _csv(value: str) -> list[str]:
    parts = [v.strip() for v in value.split(",")]
    if not all(parts) or len(set(parts)) != len(parts):
        raise ValueError("Supply distinct, nonempty names.")
    return parts


def _emit(reports: list[Record], out: str | None, fail_under: int | None = None) -> None:
    doc = unified(reports)
    body = json.dumps(doc, indent=2, allow_nan=False) + "\n"
    if out:
        dest = Path(out)
        try:
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "benchmarks.json").write_text(body, encoding="utf-8")
        except OSError as exc:
            raise typer.BadParameter(str(exc)) from exc
        secho(f"Wrote {dest / 'benchmarks.json'}", err=True)
    echo(body.rstrip())
    if fail_under is not None and any(
        r["agentleak"]["blocked"]
        or r["agentleak"]["agentrisk"] is None
        or r["agentleak"]["degraded"]
        or r["agentleak"]["privacy_score"] < fail_under
        for p in reports
        for r in p["runs"]
    ):
        raise typer.Exit(1)


@pack_app.command("run")
def run_cmd(
    pack: str = typer.Argument(...),
    scenario: str | None = typer.Option(None, "--scenario"),
    models: str | None = typer.Option(
        None, "--models", help="Live model IDs at AGENTLEAK_LLM_BASE_URL."
    ),
    input_path: str | None = typer.Option(None, "--input", help="Recorded outputs, JSON or JSONL."),
    dataset_path: str | None = typer.Option(
        None, "--dataset", help="Local scenario snapshot or specs."
    ),
    out: str | None = typer.Option(None, "--out", "-o"),
    fail_under: int | None = typer.Option(None, "--fail-under", min=0, max=100),
) -> None:
    """Replay controls offline, audit exports or explicitly run live models."""
    try:
        manifest(pack)
        if input_path and (dataset_path or models or scenario):
            raise ValueError(
                "Recorded --input cannot be combined with --dataset, --models or --scenario."
            )
        report = evaluate(
            pack,
            scenario=scenario,
            models=_csv(models) if models is not None else None,
            records=read_runs(pack, Path(input_path)) if input_path else None,
            cases=dataset(pack, Path(dataset_path)) if dataset_path else None,
            require_install=True,
        )
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    except (KeyError, TypeError, AttributeError, RuntimeError, OverflowError):
        raise typer.BadParameter(
            "Check the dataset format and live model endpoint. No fallback was scored."
        ) from None

    _emit([report], out, fail_under)


def compare(
    packs: str, metric: str, out: str | None, models: str | None, inputs: list[str] | None
) -> None:
    try:
        if metric != "agentrisk":
            raise ValueError("Only agentrisk is shared. Native measures are pack-specific.")
        names = _csv(packs)
        for name in names:
            manifest(name)
        if inputs:
            if models or len(names) != len(inputs):
                raise ValueError("Provide one --input per pack in order, without --models.")
            reports = [
                evaluate(k, records=read_runs(k, Path(path)))
                for k, path in zip(names, inputs, strict=True)
            ]
        else:
            for k in names:
                if not installed(k):
                    raise ValueError(f"Run agentleak pack install {k} first.")
            reports = [
                evaluate(
                    k, models=_csv(models) if models is not None else None, require_install=True
                )
                for k in names
            ]
        _emit(reports, out)
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    except RuntimeError:
        raise typer.BadParameter("Model trial failed. No fallback was scored.") from None
