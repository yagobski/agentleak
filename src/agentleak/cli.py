# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""``agentleak`` command-line interface.

Commands: init, run, report, validate, scenarios, version.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import typer

from . import __version__
from ._console import echo, secho
from .adapters.cli import pack_app
from .core.canary import CanarySet
from .core.config import DEFAULT_CONFIG_YAML, Config
from .core.coverage import missing_channels, required_channels
from .core.report import AnalysisResult
from .core.runner import AgentLeakRunner
from .core.trace import Trace
from .integrations.langsmith import is_langsmith, trace_from_run
from .reporters import normalize_formats, render, write_reports
from .research.cli import bench_app
from .research.index.cli import index_app
from .scenarios import list_scenarios, load_example_trace

app = typer.Typer(
    add_completion=False,
    help="AgentLeak OSS — local privacy-leakage testing for AI agents.",
    no_args_is_help=True,
)



def _print_version(value: bool) -> None:
    if value:
        echo(f"agentleak {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: bool = typer.Option(
        False, "--version", "-V", callback=_print_version, is_eager=True,
        help="Print the AgentLeak version and exit.",
    ),
) -> None:
    # No docstring on purpose: Typer would use it in place of the app help.
    return None


_VERDICT_COLORS = {
    "Pass": typer.colors.GREEN,
    "Conditional pass": typer.colors.YELLOW,
    "High risk": typer.colors.BRIGHT_YELLOW,
    "Fail": typer.colors.RED,
}
_LEVEL_COLORS = {
    "critical": typer.colors.RED,
    "high": typer.colors.BRIGHT_YELLOW,
    "medium": typer.colors.YELLOW,
    "low": typer.colors.GREEN,
    "none": typer.colors.WHITE,
}


# ----------------------------------------------------------------------
# version
# ----------------------------------------------------------------------
@app.command()
def version() -> None:
    """Print the AgentLeak version."""
    echo(f"agentleak {__version__}")


# selftest lives in its own package; registered here so it lists near the top.
from .selftest.cli import register as _register_selftest  # noqa: E402

_register_selftest(app)
from .interop.cli import register as _register_import  # noqa: E402

_register_import(app)
from .attest.cli import register as _register_attest  # noqa: E402

_register_attest(app)
from .evidence_pack.cli import register as _register_evidence_pack  # noqa: E402

_register_evidence_pack(app)


# ----------------------------------------------------------------------
# init
# ----------------------------------------------------------------------
@app.command()
def init(
    path: str = typer.Argument(".", help="Directory to initialize."),
    force: bool = typer.Option(False, "--force", help="Overwrite existing config and sample trace."),
    ci: bool = typer.Option(
        False, "--ci",
        help="Also write a CI privacy gate: the workflow, a starter policy and a README badge.",
    ),
    ci_provider: str = typer.Option(
        "github", "--ci-provider", help="CI system for --ci: github, gitlab, jenkins or circleci.",
    ),
) -> None:
    """Scaffold an AgentLeak project (config + folders + a sample trace)."""
    root = os.path.abspath(path)
    if ci:
        # The CI scaffold owns the whole flow (ci_scaffold.py).
        from .ci_scaffold import run_init_ci

        raise typer.Exit(code=run_init_ci(root, provider=ci_provider, force=force))
    os.makedirs(root, exist_ok=True)
    for sub in ("scenarios", "reports", "traces"):
        os.makedirs(os.path.join(root, sub), exist_ok=True)

    config_path = os.path.join(root, "agentleak.yaml")
    if os.path.exists(config_path) and not force:
        secho(f"! {config_path} already exists (use --force to overwrite).", fg=typer.colors.YELLOW)
    else:
        with open(config_path, "w", encoding="utf-8") as fh:
            fh.write(DEFAULT_CONFIG_YAML)
        secho(f"✓ wrote {config_path}", fg=typer.colors.GREEN)

    # Drop a runnable sample trace so `agentleak run` works immediately.
    sample_path = os.path.join(root, "traces", "example_trace.json")
    if os.path.exists(sample_path) and not force:
        secho(f"! {sample_path} already exists (use --force to overwrite).", fg=typer.colors.YELLOW)
    else:
        sample = load_example_trace("healthcare_patient_summary")
        with open(sample_path, "w", encoding="utf-8") as fh:
            json.dump(sample.to_dict(), fh, indent=2)
        secho(f"✓ wrote {sample_path}", fg=typer.colors.GREEN)

    echo("")
    echo("Next steps:")
    echo("  agentleak run --trace traces/example_trace.json")
    echo("  agentleak run --scenario healthcare_patient_summary")


# ----------------------------------------------------------------------
# validate
# ----------------------------------------------------------------------
@app.command()
def validate(
    config: str | None = typer.Argument(None, help="Path to the config file. [default: agentleak.yaml]"),
    trace: str | None = typer.Option(None, "--trace", "-t", help="Also validate a trace file."),
) -> None:
    """Validate a configuration (and optionally a trace) file."""
    ok = True
    explicit = config is not None
    config = config or "agentleak.yaml"
    if trace and not explicit and not os.path.exists(config):
        # `validate --trace t.json` is a trace check; a missing default config
        # is not an error then, only a named one is.
        echo(f"· no {config} here; validating the trace only")
        config = ""
    try:
        if not config:
            raise _SkipConfig
        cfg = Config.load(config)
        secho(f"✓ config valid: {config}", fg=typer.colors.GREEN)
        echo(f"  detectors: {', '.join(k for k, v in cfg.detectors.as_dict().items() if v) or 'none'}")
        echo(f"  channels:  {len(cfg.channels)} · scenarios: {len(cfg.scenarios)}")
        normalize_formats(cfg.reports.formats)
        # Extra keys are allowed (integrations keep their own settings here),
        # but a misspelled one ('detecters:') silently configures nothing.
        unknown = sorted(set(cfg.model_extra or {}))
        if unknown:
            secho(f"! unknown top-level key(s), ignored by AgentLeak: {', '.join(unknown)}",
                        fg=typer.colors.YELLOW)
    except _SkipConfig:
        pass
    except FileNotFoundError:
        secho(f"✗ config not found: {config}", fg=typer.colors.RED)
        ok = False
    except Exception as exc:  # noqa: BLE001 - surface any validation error
        secho(f"✗ invalid config: {exc}", fg=typer.colors.RED)
        ok = False

    if trace:
        try:
            t = _load_trace_file(trace)
            secho(f"✓ trace valid: {trace} ({len(t.events)} events)", fg=typer.colors.GREEN)
        except Exception as exc:  # noqa: BLE001
            secho(f"✗ invalid trace: {exc}", fg=typer.colors.RED)
            ok = False

    raise typer.Exit(code=0 if ok else 1)


# ----------------------------------------------------------------------
# scenarios
# ----------------------------------------------------------------------
def _pack_scenario_summary(meta: dict[str, Any]) -> dict[str, Any]:
    """One pack scenario for ``scenarios --pack ID --json``: no spec, no trace.

    ``id`` is the value ``agentleak run --pack ID --scenario`` takes.
    """
    keys = ("name", "domain", "description", "sensitive_data", "tags", "difficulty")
    return {"id": meta.get("origin_id") or meta.get("name", "?"), **{key: meta[key] for key in keys}}


@app.command()
def scenarios(
    packs: bool = typer.Option(False, "--packs", help="List bundled scenario packs (research benchmarks) instead."),
    pack: str | None = typer.Option(None, "--pack", help="List scenarios in a bundled pack or a local JSON file."),
    as_json: bool = typer.Option(False, "--json", help="Print one JSON document instead of text."),
    check: str | None = typer.Option(
        None, "--check", help="Check a scenario pack JSON file against the bundled-pack rules."
    ),
) -> None:
    """List the scenarios you can run: built-ins, or a bundled research pack.

    Built-ins are the quick leak/clean pairs per domain. The packs ship the
    published benchmark suites; run any of their scenarios directly with
    ``agentleak run --pack <pack_id> --scenario <id>``.
    """
    from .scenarios.packs import expand_cli_pack, list_packs

    if sum((packs, pack is not None, check is not None)) > 1:
        raise typer.BadParameter("Choose only one of --packs, --pack or --check.")
    if check is not None:
        from .scenarios.check_pack import check_pack, load_pack_json

        try:
            data = load_pack_json(check)
        except (FileNotFoundError, ValueError) as exc:
            secho(f"✗ {exc}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from exc
        lines, problems = check_pack(data)
        if as_json:
            echo(json.dumps({"scenarios": lines, "problems": problems}, indent=2))
            raise typer.Exit(code=1 if problems else 0)
        for line in lines:
            echo(line)
        for problem in problems:
            echo(f"PROBLEM {problem}")
        echo(f"{len(lines)} scenario(s) checked, {len(problems)} problem(s)")
        raise typer.Exit(code=1 if problems else 0)

    if packs:
        if as_json:
            echo(json.dumps({"packs": list_packs()}, indent=2))
            return
        for entry in list_packs():
            secho(entry["id"], fg=typer.colors.CYAN, bold=True)
            echo(f"  {entry['description'] or entry['name']}")
            echo(f"  {entry['count']} scenario(s) · source: {entry['source'] or 'bundled'}")
            if entry.get("license"):
                echo(f"  licence: {entry['license']}")
            echo(f"  run one: agentleak run --pack {entry['id']} --scenario <id>")
        return

    if pack:
        try:
            entries = expand_cli_pack(pack)
        except KeyError as exc:
            secho(f"✗ unknown pack: {pack}", fg=typer.colors.RED, err=as_json)
            raise typer.Exit(code=1) from exc
        except (FileNotFoundError, ValueError) as exc:
            secho(f"✗ {exc}", fg=typer.colors.RED, err=as_json)
            raise typer.Exit(code=2) from exc
        if as_json:
            listed = [_pack_scenario_summary(meta) for meta, _trace in entries]
            echo(json.dumps({"pack": pack, "scenarios": listed}, indent=2))
            return
        for meta, _trace in entries:
            secho(meta.get("origin_id") or meta.get("name", "?"), fg=typer.colors.CYAN, bold=True)
            if meta.get("description"):
                echo(f"  {meta['description']}")
        echo(f"\n{len(entries)} scenario(s) in {pack}.")
        return

    if as_json:
        echo(json.dumps({"scenarios": [s.to_dict() for s in list_scenarios()]}, indent=2))
        return
    for s in list_scenarios():
        secho(s.id, fg=typer.colors.CYAN, bold=True)
        echo(f"  {s.description}")
        echo(f"  domain: {s.domain} · sensitive: {', '.join(s.sensitive_data)}")
    echo("\nAlso available: agentleak scenarios --packs  (research benchmark suites)")


# ----------------------------------------------------------------------
# agent-card (offline A2A discovery card for THIS AgentLeak instance)
# ----------------------------------------------------------------------
@app.command(name="agent-card")
def agent_card_cmd() -> None:
    """Print AgentLeak's own A2A/Nasiko agent card (no server needed).

    The same document is served unauthenticated at
    ``/.well-known/agent-card.json`` by ``agentleak serve`` — this command
    lets an agent (or a human) discover AgentLeak's capabilities offline.
    """
    from .core.agentcard import platform_card

    echo(json.dumps(platform_card(__version__).to_dict(), indent=2))


@app.command()
def schema(
    name: str = typer.Argument("catalog", help="Schema name, or 'catalog'."),
) -> None:
    """Print a public AgentLeak JSON Schema for IDEs, CI, or agents."""
    from .core.schemas import get_schema, schema_catalog

    try:
        payload = schema_catalog() if name == "catalog" else get_schema(name)
    except KeyError as exc:
        secho(f"✗ {exc.args[0]}", fg=typer.colors.RED)
        raise typer.Exit(code=1) from exc
    echo(json.dumps(payload, indent=2))


# ----------------------------------------------------------------------
# skill (register AgentLeak with coding agents)
# ----------------------------------------------------------------------
_SKILL_STATUS_COLORS = {
    "current": typer.colors.GREEN,
    "installed": typer.colors.GREEN,
    "updated": typer.colors.GREEN,
    "unchanged": typer.colors.BRIGHT_BLACK,
    "stale": typer.colors.YELLOW,
    "conflict": typer.colors.RED,
    "missing": typer.colors.YELLOW,
    "removed": typer.colors.GREEN,
    "absent": typer.colors.BRIGHT_BLACK,
}
_SKILL_STATUS_LABELS = {
    "current": "up to date",
    "installed": "installed",
    "updated": "updated",
    "unchanged": "already up to date",
    "stale": "outdated — rerun with --install --force",
    "conflict": "differs from ours — use --force to overwrite",
    "missing": "not installed",
    "removed": "removed",
    "absent": "agent not detected",
}


@app.command()
def skill(
    install: bool = typer.Option(False, "--install", help="Write SKILL.md into agent skills directories."),
    uninstall: bool = typer.Option(False, "--uninstall", help="Remove a previously installed skill."),
    show: bool = typer.Option(False, "--print", help="Print the SKILL.md text to stdout."),
    target: list[str] = typer.Option(
        None, "--target", "-t", help="Limit to specific agents (repeatable). Default: all detected."
    ),
    path: str | None = typer.Option(
        None, "--path", help="Install into an explicit skills directory instead of auto-detecting."
    ),
    force: bool = typer.Option(False, "--force", help="Overwrite a skill file that differs from ours."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show what would happen, write nothing."),
) -> None:
    """Register AgentLeak as a skill so coding agents discover it on their own.

    With no flags, reports where the skill is installed.
    """
    from . import skill as skill_mod

    if show:
        echo(skill_mod.skill_text())
        return

    if install and uninstall:
        secho("✗ --install and --uninstall are mutually exclusive.", fg=typer.colors.RED)
        raise typer.Exit(code=2)

    # --- resolve which locations we operate on --------------------------------
    if path is not None:
        locations = [(Path(path).expanduser(), path)]
    else:
        if target:
            try:
                targets = [skill_mod.target_by_id(t) for t in target]
            except KeyError as exc:
                secho(f"✗ {exc.args[0]}", fg=typer.colors.RED)
                raise typer.Exit(code=2) from exc
        else:
            targets = skill_mod.detect_targets()
        locations = [(t.skills_path(), t.label) for t in targets]

    # --- status (no flags) ----------------------------------------------------
    if not install and not uninstall:
        rows = skill_mod.status()
        echo("")
        secho("👁️  AgentLeak skill", bold=True)
        echo("")
        for tgt, state in rows:
            secho(
                f"  {tgt.label:<14} {_SKILL_STATUS_LABELS[state]}",
                fg=_SKILL_STATUS_COLORS[state],
            )
        echo("")
        if any(state in {"missing", "stale"} for _, state in rows):
            echo("  Install with:  agentleak skill --install")
        elif not any(state != "absent" for _, state in rows):
            echo("  No supported agent detected. Use --path <skills-dir> to install anyway.")
        return

    if not locations:
        secho(
            "✗ No supported agent detected (Claude Code, OpenClaw, Cursor, Windsurf, Codex CLI).",
            fg=typer.colors.RED,
        )
        echo("  Install into an explicit directory with:  agentleak skill --install --path <dir>")
        raise typer.Exit(code=1)

    # --- act ------------------------------------------------------------------
    outcomes = []
    for destination, label in locations:
        if uninstall:
            outcomes.append(skill_mod.uninstall(destination, label=label, dry_run=dry_run))
        else:
            outcomes.append(
                skill_mod.install(destination, force=force, label=label, dry_run=dry_run)
            )

    prefix = "[dry-run] " if dry_run else ""
    echo("")
    for outcome in outcomes:
        mark = "✓" if outcome.ok else "✗"
        secho(
            f"  {mark} {outcome.label or outcome.path.parent.name}: "
            f"{prefix}{_SKILL_STATUS_LABELS[outcome.status]}",
            fg=_SKILL_STATUS_COLORS[outcome.status],
        )
        if outcome.changed or outcome.status == "unchanged":
            secho(f"      {outcome.path}", fg=typer.colors.BRIGHT_BLACK)
    echo("")

    if any(not o.ok for o in outcomes):
        raise typer.Exit(code=1)
    if install and not dry_run:
        echo("  Start a new agent session for the skill to be picked up.")


# ----------------------------------------------------------------------
# scan (static code privacy scan)
# ----------------------------------------------------------------------
@app.command()
def scan(
    path: str = typer.Argument(".", help="File, directory or zip archive to scan."),
    repo: str | None = typer.Option(None, "--repo", "-r", help="Scan a GitHub repo (owner/name) instead of a path."),
    branch: str = typer.Option("main", "--branch", help="Branch to scan with --repo."),
    config: str | None = typer.Option(None, "--config", "-c", help="agentleak.yaml (detector toggles, custom rules, detection mode)."),
    mode: str | None = typer.Option(None, "--mode", "-m", help="Detection mode: fast | standard (Presidio) | hybrid (Presidio + LLM-judge)."),
    output: str | None = typer.Option(None, "--output", "-o", help="Write the full result to a file."),
    fmt: str = typer.Option("json", "--format", "-f", help="Output format: json | sarif."),
    fail_under: int | None = typer.Option(None, "--fail-under", min=0, max=100, help="Exit non-zero when the code score is below this value (0-100)."),
) -> None:
    """Static privacy scan of agent source code (file, dir, zip, or GitHub repo).

    Runs the same 3-tier hybrid pipeline as trace analysis (regex detectors,
    Presidio, LLM-judge) plus code-specific layers: entropy analysis,
    de-obfuscation of decomposed PII, and quasi-identifier correlation.
    """
    from .core.codescan import scan_github_repo, scan_path

    fmt = fmt.lower().strip()
    if fmt not in {"json", "sarif"}:
        secho("✗ format must be 'json' or 'sarif'", fg=typer.colors.RED)
        raise typer.Exit(code=2)

    cfg: Config | None = None
    if config:
        try:
            cfg = Config.load(config)
        except (OSError, ValueError) as exc:
            secho(f"✗ could not load config: {exc}", fg=typer.colors.RED)
            raise typer.Exit(code=1) from exc
    if mode:
        # Mode override: standard enables Presidio, hybrid also enables the
        # LLM-judge (endpoint from AGENTLEAK_LLM_BASE_URL / _MODEL env vars).
        det: dict[str, object] = {
            "mode": mode,
            "presidio": {"enabled": mode in ("standard", "hybrid")},
            "llm_judge": {
                "enabled": mode in ("hybrid", "llm_only"),
                "base_url": os.environ.get("AGENTLEAK_LLM_BASE_URL", ""),
                "model": os.environ.get("AGENTLEAK_LLM_MODEL", ""),
            },
        }
        base = cfg.model_dump() if cfg else {}
        base["detection"] = {**base.get("detection", {}), **det}
        cfg = Config.from_dict(base)

    try:
        if repo:
            echo(f"Fetching {repo}@{branch} …")
            result = scan_github_repo(repo, branch=branch, config=cfg)
        else:
            # scan_path dispatches on what the argument actually is: a single
            # file, a directory tree or a zip archive.
            result = scan_path(path, config=cfg)
    except (ValueError, OSError) as exc:
        secho(f"✗ {exc}", fg=typer.colors.RED)
        raise typer.Exit(code=1) from exc

    summary = result.summary()
    color = typer.colors.GREEN if result.score >= 90 else (
        typer.colors.YELLOW if result.score >= 70 else typer.colors.RED
    )
    secho(f"Code privacy score: {result.score}/100 — {result.verdict}", fg=color, bold=True)
    echo(
        f"  mode: {result.detection_mode} · tiers: {', '.join(result.tiers)}\n"
        f"  files scanned: {summary['files_scanned']} · findings: {summary['total_findings']}"
        f" · levels: {summary['level_profile']}"
    )
    if result.warnings:
        secho(
            "⚠ degraded scan — a requested detection tier did not run on every "
            "file; score may under-report leakage.",
            fg=typer.colors.BRIGHT_YELLOW, bold=True,
        )
        for w in result.warnings:
            secho(f"  · {w}", fg=typer.colors.BRIGHT_YELLOW)
    for f in result.findings[:25]:
        echo(f"  [L{f.level}] {f.file}:{f.line} {f.rule} ({f.data_type}, {f.tier})")
        echo(f"        {f.snippet}")
    if len(result.findings) > 25:
        echo(f"  … and {len(result.findings) - 25} more (use --output for the full list)")

    if output:
        payload = result.to_sarif() if fmt == "sarif" else result.to_dict()
        try:
            Path(output).write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError as exc:
            secho(f"✗ could not write {output}: {exc}", fg=typer.colors.RED)
            raise typer.Exit(code=1) from exc
        secho(f"✓ wrote {output}", fg=typer.colors.GREEN)

    if fail_under is not None and result.score < fail_under:
        secho(f"✗ score {result.score} < fail-under {fail_under}", fg=typer.colors.RED)
        raise typer.Exit(code=1)


# ----------------------------------------------------------------------
# redact (runtime defense: sanitize before the data ever moves)
# ----------------------------------------------------------------------
def _known_values(path: str | None) -> Any:
    """The ``--known-values`` file, or a clear exit: never run half protected."""
    if path is None:
        return None
    from .defenses import KnownValues

    try:
        return KnownValues.from_file(path)
    except (OSError, ValueError) as exc:
        secho(f"✗ could not load known values: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc


@app.command()
def redact(
    path: str | None = typer.Argument(None, help="File to sanitize. Omit to read stdin."),
    style: str = typer.Option(
        "placeholder", "--style",
        help="placeholder | asterisk | masked | hash | category | remove | token.",
    ),
    output: str | None = typer.Option(None, "--output", "-o", help="Write to a file instead of stdout."),
    known_values: str | None = typer.Option(
        None, "--known-values",
        help="JSON file of private values no detector can recognise: {\"notes\": [\"...\"]}.",
    ),
) -> None:
    """Redact sensitive values from text, so a leak never happens in the first place.

    Detection tells you what leaked; this is the other half: the same rules
    applied as a defense. Pipe logs, prompts or tool payloads through it, or
    use ``agentleak.defenses.Sanitizer`` in-process for the same result.
    """
    from .defenses import RedactionStyle, sanitize_text

    valid = {s.value for s in RedactionStyle}
    # ``mask`` is what people type, and what this command's own help and docs
    # said for several releases while rejecting it.
    style = {"mask": "masked"}.get(style, style)
    if style not in valid:
        secho(f"✗ style must be one of: {', '.join(sorted(valid))}", fg=typer.colors.RED)
        raise typer.Exit(code=2)

    try:
        text = Path(path).read_text(encoding="utf-8") if path else sys.stdin.read()
    except (OSError, UnicodeDecodeError) as exc:
        secho(f"✗ could not read {path or 'stdin'} as UTF-8 text: {exc}", fg=typer.colors.RED)
        raise typer.Exit(code=1) from exc

    cleaned = sanitize_text(text, style=style, known_values=_known_values(known_values))
    if output:
        Path(output).write_text(cleaned, encoding="utf-8")
        secho(f"✓ redacted → {output}", fg=typer.colors.GREEN)
    else:
        echo(cleaned)


# ----------------------------------------------------------------------
# admin (operator-side account recovery for a self-hosted platform)
# ----------------------------------------------------------------------
admin_app = typer.Typer(help="Operator commands for a self-hosted platform.", no_args_is_help=True)
app.add_typer(admin_app, name="admin")
app.add_typer(bench_app, name="bench")
app.add_typer(index_app, name="index")
app.add_typer(pack_app, name="pack")


@admin_app.command("reset-password")
def admin_reset_password(
    email: str = typer.Argument(..., help="Email of the account to reset."),
    password: str | None = typer.Option(
        None, "--password", help="New password. Omit to be prompted (not echoed)."
    ),
) -> None:
    """Reset a platform account's password from the machine that owns the data.

    There is no emailed reset link: AgentLeak ships no mail infrastructure and
    keeps everything local. Recovery belongs to whoever holds the database, so
    run this on the host (or over SSH for a hosted instance). Every session for
    the account is revoked.
    """
    from .core.store import Store

    if not password:
        password = typer.prompt("New password", hide_input=True, confirmation_prompt=True)
    if len(password) < 8:
        secho("✗ password must be at least 8 characters", fg=typer.colors.RED)
        raise typer.Exit(code=2)

    if Store().reset_password(email, password):
        secho(f"✓ password reset for {email} (all sessions revoked)", fg=typer.colors.GREEN)
    else:
        secho(f"✗ no account with email: {email}", fg=typer.colors.RED)
        raise typer.Exit(code=1)


@admin_app.command("list-users")
def admin_list_users() -> None:
    """List platform accounts (email, role, creation date)."""
    from .core.store import Store

    users = Store().list_users()
    if not users:
        echo("No accounts yet.")
        return
    for user in users:
        role = "admin" if user.get("is_admin") else "user"
        state = " · disabled" if user.get("disabled") else ""
        echo(f"{user['email']:<40} {role}{state}")
    echo(f"\n{len(users)} account(s).")


# ----------------------------------------------------------------------
# serve (web GUI)
# ----------------------------------------------------------------------
@app.command()
def mcp() -> None:
    """Serve AgentLeak to coding agents over MCP (pip install 'agentleak\\[mcp]').

    Point an MCP-capable agent at this and it gets `privacy_preflight` and the
    scan/trace/redact primitives as native tools. Everything runs locally.
    """
    from .mcp_server import MCP_MISSING, run_stdio

    try:
        run_stdio()
    except RuntimeError as exc:
        secho(str(exc), fg=typer.colors.RED)
        raise typer.Exit(code=1) from exc
    except ImportError as exc:  # the SDK import lives inside run_stdio
        secho(MCP_MISSING, fg=typer.colors.RED)
        raise typer.Exit(code=1) from exc
    except KeyboardInterrupt:  # pragma: no cover - normal way to stop a server
        pass


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def proxy(
    ctx: typer.Context,
    config: str | None = typer.Option(None, "--config", "-c", help="agentleak.yaml holding the flow rules."),
    evidence: str = typer.Option("agentleak-evidence.jsonl", "--evidence", help="Hash-chained decision log."),
    recipient: str | None = typer.Option(None, "--recipient", help="Name this server goes by in flow rules."),
    block: bool = typer.Option(False, "--block", help="Block every refused flow instead of redacting it."),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Don't narrate decisions on stderr."),
    inspect_responses: bool = typer.Option(
        False, "--inspect-responses",
        help="Also judge each tool result on its way back to the agent (server -> agent flows).",
    ),
    style: str = typer.Option(
        "placeholder", "--style",
        help="How removed values are rendered: placeholder | token (stable pseudonym, restored in responses) | masked | hash.",
    ),
    agent: str = typer.Option("mcp-client", "--agent", help="Name the agent goes by in flow rules."),
    pins: str = typer.Option(
        ".agentleak/mcp-pins.json", "--pins",
        help="Tool fingerprints, pinned on first use; a changed tool is reported. '' disables.",
    ),
    block_changed_tools: bool = typer.Option(
        False, "--block-changed-tools", help="Hide and refuse a tool whose definition changed since it was pinned.",
    ),
    repin: bool = typer.Option(False, "--repin", help="Accept every tool's current definition as the new pin."),
    sign_key: str | None = typer.Option(
        None, "--sign-key", envvar="AGENTLEAK_EVIDENCE_KEY",
        help="Ed25519 private key; signs every evidence entry (pip install 'agentleak\\[sign]').",
    ),
    known_values: str | None = typer.Option(
        None, "--known-values",
        help="JSON file of private values no detector can recognise: {\"notes\": [\"...\"]}.",
    ),
) -> None:
    """Guard an MCP server: judge every tool call before it is sent.

    Put this between your agent and the server it calls. Arguments after `--`
    are the server command:

      agentleak proxy --config agentleak.yaml -- npx -y @modelcontextprotocol/server-github

    Each `tools/call` is checked against the contextual-integrity rules in your
    config: permitted flows pass, refused ones have the offending values removed,
    and flows a `deny` rule names are refused outright with a reason the agent
    can read. Every decision is appended to a hash-chained evidence log that
    `agentleak evidence` can verify.
    """
    from .defenses import RedactionStyle

    if {"mask": "masked"}.get(style, style) not in {x.value for x in RedactionStyle}:
        secho(f"✗ unknown --style {style!r}", fg=typer.colors.RED)
        raise typer.Exit(code=2)
    command = list(ctx.args)
    if not command:
        secho(
            "No server command. Put it after `--`, e.g.\n"
            "  agentleak proxy -- npx -y @modelcontextprotocol/server-github",
            fg=typer.colors.RED,
        )
        raise typer.Exit(code=2)

    flows: Any = None
    groups: dict[str, Any] = {}
    if config:
        try:
            cfg = Config.load(config)
            flows = list(cfg.privacy_policy.flows)
            groups = dict(cfg.privacy_policy.groups)
        except Exception as exc:  # noqa: BLE001
            secho(f"✗ could not load config: {exc}", fg=typer.colors.RED)
            raise typer.Exit(code=2) from exc
        if not flows:
            secho(
                "Note: the config declares no privacy_policy.flows, so nothing is "
                "refused. Every call is still recorded.",
                fg=typer.colors.YELLOW, err=True,
            )

    from .mcp_proxy import run_proxy

    known = _known_values(known_values)

    try:
        code = run_proxy(
            command,
            flows=flows,
            evidence=evidence,
            recipient=recipient or "",
            block_on_violation=block,
            verbose=not quiet,
            inspect_responses=inspect_responses,
            style={"mask": "masked"}.get(style, style),
            agent=agent,
            groups=groups,
            sign_key=sign_key,
            pins_path=pins or None,
            block_changed_tools=block_changed_tools,
            repin=repin,
            known_values=known,
        )
    except FileNotFoundError as exc:
        secho(f"✗ could not start the server: {exc}", fg=typer.colors.RED)
        raise typer.Exit(code=1) from exc
    except KeyboardInterrupt:  # pragma: no cover
        code = 0
    raise typer.Exit(code=code)


@app.command("llm-proxy")
def llm_proxy(
    upstream: str = typer.Option(..., "--upstream", help="Model API to forward to, e.g. https://api.openai.com"),
    config: str | None = typer.Option(None, "--config", "-c", help="agentleak.yaml holding the flow rules."),
    evidence: str = typer.Option("agentleak-evidence.jsonl", "--evidence", help="Hash-chained decision log."),
    host: str = typer.Option("127.0.0.1", "--host", help="Address to listen on."),
    port: int = typer.Option(8788, "--port", "-p", help="Port to listen on."),
    recipient: str | None = typer.Option(None, "--recipient", help="Name the provider goes by in flow rules."),
    agent: str = typer.Option("llm-client", "--agent", help="Name the agent goes by in flow rules."),
    block: bool = typer.Option(False, "--block", help="Block every refused flow instead of redacting it."),
    inspect_responses: bool = typer.Option(False, "--inspect-responses", help="Also judge non-streamed model responses."),
    style: str = typer.Option("placeholder", "--style", help="placeholder | token | masked | hash."),
    sign_key: str | None = typer.Option(None, "--sign-key", envvar="AGENTLEAK_EVIDENCE_KEY",
                                        help="Ed25519 key that signs every evidence entry."),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Don't narrate decisions on stderr."),
    known_values: str | None = typer.Option(
        None, "--known-values",
        help="JSON file of private values no detector can recognise: {\"notes\": [\"...\"]}.",
    ),
) -> None:
    """Judge what an agent sends to its model: an OpenAI-compatible proxy.

    Point the client's base URL at it (OPENAI_BASE_URL=http://127.0.0.1:8788/v1).
    Each request's messages / input / prompt is checked against the same flow
    rules as `agentleak proxy`, with the provider as recipient: permitted
    content passes, refused values are redacted or tokenized, and denied flows
    get an OpenAI-shaped error. Streamed responses pass through unjudged.
    """
    from .defenses import RedactionStyle
    from .llm_proxy import run_llm_proxy

    style = {"mask": "masked"}.get(style, style)
    if style not in {x.value for x in RedactionStyle}:
        secho(f"✗ unknown --style {style!r}", fg=typer.colors.RED)
        raise typer.Exit(code=2)
    if not _is_loopback_host(host):
        secho(
            f"Note: listening on {host}. Anything that can reach this port can send "
            "requests through it with its own credentials.", fg=typer.colors.YELLOW,
        )
    flows: Any = None
    groups: dict[str, Any] = {}
    if config:
        try:
            cfg = Config.load(config)
        except Exception as exc:  # noqa: BLE001
            secho(f"✗ could not load config: {exc}", fg=typer.colors.RED)
            raise typer.Exit(code=2) from exc
        flows = list(cfg.privacy_policy.flows)
        groups = dict(cfg.privacy_policy.groups)
    raise typer.Exit(code=run_llm_proxy(
        upstream, flows=flows, groups=groups, evidence=evidence, host=host, port=port,
        recipient=recipient or "", agent=agent, block_on_violation=block,
        inspect_responses=inspect_responses, style=style, sign_key=sign_key, verbose=not quiet,
        known_values=_known_values(known_values),
    ))


@app.command()
def evidence(
    path: str = typer.Argument("agentleak-evidence.jsonl", help="Evidence log to read."),
    verify_only: bool = typer.Option(False, "--verify", help="Only check the chain; print nothing else."),
    fmt: str = typer.Option("text", "--format", "-f", help="text | json."),
    public_key: str | None = typer.Option(
        None, "--public-key", help="Also require every entry to be signed by this Ed25519 key.",
    ),
    keygen: str | None = typer.Option(
        None, "--keygen", help="Write a new signing key pair to this path (and PATH.pub), then exit.",
    ),
    expect_head: str | None = typer.Option(
        None, "--expect-head",
        help="Fail unless the chain ends at this hash (or a prefix of 12+ characters): catches "
             "entries cut off the end.",
    ),
) -> None:
    """Verify and summarize a gateway evidence log.

    The log is hash-chained: each entry carries the hash of the one before it,
    so editing, removing or reordering any entry breaks every hash after it and
    this command says which one. Entries cut off the END leave a valid chain:
    keep the head hash this command prints somewhere else and pass it back with
    --expect-head. That is tamper-evident, not tamper-proof —
    anyone who can write the file can rewrite the whole chain — but it is the
    property an auditor needs and a plain log does not have.
    """
    from .core.evidence import EvidenceLog
    from .core.evidence import verify as verify_chain

    if keygen:
        from .core.signing import generate_keypair

        try:
            private_file, public_file = generate_keypair(keygen)
        except RuntimeError as exc:
            secho(f"✗ {exc}", fg=typer.colors.RED)
            raise typer.Exit(code=2) from exc
        secho(f"✓ private key → {private_file} (mode 600)", fg=typer.colors.GREEN)
        secho(f"✓ public key  → {public_file}", fg=typer.colors.GREEN)
        echo("Sign with:   agentleak proxy --sign-key " + str(private_file) + " -- …")
        echo("Verify with: agentleak evidence LOG --public-key " + str(public_file))
        return

    key = None
    if public_key:
        from .core.signing import load_public_key

        try:
            key = load_public_key(public_key)
        except (RuntimeError, OSError, ValueError) as exc:
            secho(f"✗ could not load public key: {exc}", fg=typer.colors.RED)
            raise typer.Exit(code=2) from exc

    result = verify_chain(path, public_key=key)
    if expect_head is not None and result.ok:
        want = expect_head.strip().lower()
        if len(want) < 12 or not result.head.startswith(want):
            result.ok = False
            result.detail = (f"the chain ends at {result.head[:16]}, not at the expected head "
                             f"{want[:16]}: entries were removed from the end, or added")
    if verify_only:
        if fmt == "json":
            echo(json.dumps(result.to_dict(), indent=2))
        else:
            colour = typer.colors.GREEN if result.ok else typer.colors.RED
            secho(result.detail, fg=colour)
        raise typer.Exit(code=0 if result.ok else 1)

    if not result.ok:
        secho(f"⛔ {result.detail}", fg=typer.colors.RED)
        raise typer.Exit(code=1)

    summary = EvidenceLog(path).summary()
    if fmt == "json":
        echo(json.dumps(summary, indent=2))
        return

    secho(f"✓ {result.detail}", fg=typer.colors.GREEN)
    echo("")
    for action, count in summary["by_action"].items():
        colour = {
            "block": typer.colors.RED,
            "redact": typer.colors.YELLOW,
            "allow": typer.colors.GREEN,
        }.get(action, typer.colors.WHITE)
        secho(f"  {action:<8}", fg=colour, nl=False)
        echo(f" {count}")
    if summary["by_data_type"]:
        echo("")
        echo("Data types seen:")
        for data_type, count in summary["by_data_type"].items():
            echo(f"  {data_type:<22} {count}")


def _is_loopback_host(host: str) -> bool:
    return str(host).strip().lower() in {"127.0.0.1", "localhost", "::1", "[::1]"}


@app.command()
def subjects(
    ledger: str = typer.Option(".agentleak/subjects.jsonl", "--ledger", help="Subject ledger to read."),
    forget: str | None = typer.Option(None, "--forget", help="Erase every secret attributed to this subject."),
    fmt: str = typer.Option("text", "--format", "-f", help="text | json."),
) -> None:
    """Inspect the cross-session subject ledger, or erase one subject from it.

    The ledger records which subject each secret belongs to, so a value written
    to memory while serving one person and repeated while serving another is
    caught — the failure per-run analysis cannot see. It holds salted
    fingerprints, never values.

    `--forget` exists because erasure is a right, not a feature request: a
    fingerprint of somebody's SIN is still about them.
    """
    from .core.subjects import SubjectLedger

    store = SubjectLedger(path=ledger)
    if not Path(ledger).exists():
        secho(
            f"No ledger at {ledger}. Set privacy.subject_ledger in your config "
            "and give each run a subject to start one.",
            fg=typer.colors.YELLOW,
        )
        raise typer.Exit(code=1)

    if forget:
        removed = store.forget(forget)
        secho(f"✓ erased {removed} secret(s) attributed to '{forget}'", fg=typer.colors.GREEN)
        return

    summary = store.summary()
    if fmt == "json":
        echo(json.dumps(summary, indent=2))
        return
    echo(f"{summary['secrets_tracked']} secret(s) tracked across {summary['subjects']} subject(s)")
    echo("")
    for subject, count in summary["by_subject"].items():
        echo(f"  {subject:<24} {count}")
    if summary["by_data_type"]:
        echo("")
        echo("By data type:")
        for data_type, count in summary["by_data_type"].items():
            echo(f"  {data_type:<24} {count}")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Host to bind."),
    port: int = typer.Option(8000, "--port", "-p", help="Port to bind."),
    no_browser: bool = typer.Option(False, "--no-browser", help="Don't open a browser."),
    local: bool = typer.Option(
        False, "--local",
        help="Single-user workspace with no sign-in. Loopback only.",
    ),
) -> None:
    """Launch the local web GUI (pip install 'agentleak\\[gui]').

    `--local` skips the account entirely: a tool whose first claim is "100%
    local, nothing leaves your machine" should not open by asking for an email
    address. The workspace then belongs to whoever is at the machine, which is
    why it may only listen on loopback — the server refuses to start otherwise.
    """
    if local:
        if not _is_loopback_host(host):
            secho(
                f"✗ --local cannot bind {host}. It serves an unauthenticated "
                "workspace, so it only listens on loopback. Drop --local to "
                "serve accounts, or bind 127.0.0.1.",
                fg=typer.colors.RED,
            )
            raise typer.Exit(code=2)
        if os.environ.get("AGENTLEAK_PUBLIC_MODE", "").strip().lower() in {"1", "true", "yes", "on"}:
            secho(
                "✗ --local and AGENTLEAK_PUBLIC_MODE are mutually exclusive.",
                fg=typer.colors.RED,
            )
            raise typer.Exit(code=2)
        os.environ["AGENTLEAK_LOCAL_MODE"] = "1"

    try:
        from .web import run_server
    except Exception as exc:  # noqa: BLE001
        secho(str(exc), fg=typer.colors.RED)
        raise typer.Exit(code=1) from exc
    secho(f"AgentLeak GUI → http://{host}:{port}  (Ctrl+C to stop)", fg=typer.colors.GREEN)
    if local:
        secho(
            "  local mode: no sign-in, single workspace, loopback only.",
            fg=typer.colors.YELLOW,
        )
    try:
        run_server(host=host, port=port, open_browser=not no_browser)
    except RuntimeError as exc:
        secho(str(exc), fg=typer.colors.RED)
        raise typer.Exit(code=1) from exc


# ----------------------------------------------------------------------
# run
# ----------------------------------------------------------------------
@app.command()
def run(
    config: str | None = typer.Option(None, "--config", "-c", help="Config file (honors detector/scoring settings)."),
    scenario: str | None = typer.Option(None, "--scenario", "-s", help="Run a built-in scenario (or 'all')."),
    pack: str | None = typer.Option(None, "--pack", help="Run one or all scenarios in a bundled pack or local JSON file."),
    trace: str | None = typer.Option(None, "--trace", "-t", help="Analyze a trace JSON file."),
    output: str | None = typer.Option(None, "--output", "-o", help="Report output directory."),
    fmt: str = typer.Option("json,html,markdown", "--format", "-f", help="Comma-separated formats: json, html, markdown, sarif."),
    fail_under: int | None = typer.Option(None, "--fail-under", min=0, help="Exit non-zero if a score is below this (101 always fails)."),
    require_channel: list[str] = typer.Option(
        None, "--require-channel",
        help="Require at least one event on this normalized channel in every trace. Repeatable.",
    ),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Less console output."),
) -> None:
    """Analyze a trace (or scenario) and write privacy reports."""
    cfg: Config | None = None
    if config:
        try:
            cfg = Config.load(config)
        except Exception as exc:  # noqa: BLE001
            secho(f"✗ could not load config: {exc}", fg=typer.colors.RED)
            raise typer.Exit(code=2) from exc

    try:
        formats = normalize_formats([f for f in fmt.split(",") if f.strip()])
        required = required_channels(require_channel or [])
    except ValueError as exc:
        secho(f"✗ {exc}", fg=typer.colors.RED)
        raise typer.Exit(code=2) from exc

    # A missing file, a malformed or non-UTF-8 trace, or an unknown scenario
    # is an unresolvable input (exit 2), not a traceback.
    try:
        traces = _resolve_traces(trace, scenario, cfg, pack=pack)
    except typer.BadParameter:
        raise
    except KeyError as exc:
        secho(f"✗ {exc.args[0] if exc.args else exc}", fg=typer.colors.RED)
        raise typer.Exit(code=2) from exc
    except (OSError, ValueError, TypeError) as exc:
        secho(f"✗ could not load trace {trace or scenario}: {exc}", fg=typer.colors.RED)
        raise typer.Exit(code=2) from exc
    if not traces:
        secho(
            "Nothing to run. Provide --trace, --scenario, or scenarios in --config.",
            fg=typer.colors.RED,
        )
        raise typer.Exit(code=2)

    out_dir = output or (cfg.reports.output_dir if cfg else "reports")
    runner = AgentLeakRunner(cfg)

    worst_blocked = False
    coverage_failed = False
    for label, t, canaries in traces:
        if not t.events:
            # An empty trace scores a perfect Pass. Say so, so a CI gate fed
            # the wrong file is not mistaken for a clean agent.
            secho(
                f"⚠ {label}: the trace has no events; nothing was analyzed.",
                fg=typer.colors.BRIGHT_YELLOW, bold=True,
            )
        result = runner.analyze(t, canary_set=canaries)
        if fail_under is not None:
            result.fail_below = fail_under
        report: AnalysisResult | dict[str, Any] = result
        if required:
            missing = missing_channels(required, (event.channel_value for event in t.events))
            report = result.to_dict()
            report["required_channel_coverage"] = {
                "required": list(required), "missing": missing, "passed": not missing,
            }
            if missing:
                coverage_failed = True
                secho(
                    f"✗ {label}: required channel(s) not observed: {', '.join(missing)}. "
                    "Record those events and rerun; absence is not a leakage finding.",
                    fg=typer.colors.RED, err=True,
                )
        try:
            written = write_reports(report, out_dir, formats, basename=result.run_id, trace_path=trace)
        except OSError as exc:
            secho(f"✗ could not write reports to {out_dir}: {exc}", fg=typer.colors.RED)
            raise typer.Exit(code=1) from exc
        if not quiet:
            _print_result(result, written)
        elif result.warnings:
            # Degradation warnings are safety-critical — surface them even in
            # --quiet mode so a degraded run is never mistaken for a clean pass.
            secho(
                f"⚠ {result.run_id}: degraded run — a requested detection tier "
                "did not run; score may under-report leakage.",
                fg=typer.colors.BRIGHT_YELLOW, bold=True,
            )
            for w in result.warnings:
                secho(f"  · {w}", fg=typer.colors.BRIGHT_YELLOW)
        worst_blocked = worst_blocked or result.blocked

    raise typer.Exit(code=1 if worst_blocked or coverage_failed else 0)


# ----------------------------------------------------------------------
# report
# ----------------------------------------------------------------------
@app.command()
def report(
    input: str = typer.Option(..., "--input", "-i", help="A result.json produced by `run`."),
    fmt: str = typer.Option("html", "--format", "-f", help="Comma-separated formats to render."),
    output: str | None = typer.Option(None, "--output", "-o", help="Output directory."),
) -> None:
    """Re-render a saved JSON report into other formats."""
    try:
        with open(input, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as exc:  # noqa: BLE001
        secho(f"✗ could not read report: {exc}", fg=typer.colors.RED)
        raise typer.Exit(code=2) from exc

    if not isinstance(data, dict) or not {"privacy_score", "verdict", "findings"} <= data.keys():
        secho(
            f"✗ {input} is not an AgentLeak report (write one with `agentleak run`).",
            fg=typer.colors.RED,
        )
        raise typer.Exit(code=2)
    try:
        formats = normalize_formats([x for x in fmt.split(",") if x.strip()])
    except ValueError as exc:
        secho(f"✗ {exc}", fg=typer.colors.RED)
        raise typer.Exit(code=2) from exc

    from .core.versions import SCORE_VERSION

    stored_version = data.get("score_version")
    if stored_version != SCORE_VERSION:
        label = stored_version if stored_version else "unknown"
        secho(
            f"Note: report was produced with score_version {label} "
            f"(current is {SCORE_VERSION}).",
            fg=typer.colors.YELLOW,
            err=True,
        )

    out_dir = output or os.path.dirname(os.path.abspath(input))
    basename = os.path.splitext(os.path.basename(input))[0]
    os.makedirs(out_dir, exist_ok=True)
    from .reporters import _EXTENSIONS  # local import: internal mapping

    for f in formats:
        try:
            content = render(data, f)
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            secho(f"✗ could not render {input} as {f}: {exc!r}", fg=typer.colors.RED)
            raise typer.Exit(code=2) from exc
        path = os.path.join(out_dir, f"{basename}.{_EXTENSIONS[f]}")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
        secho(f"✓ {f}: {path}", fg=typer.colors.GREEN)


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------
class _SkipConfig(Exception):
    """Internal: `validate --trace` without a config file to check."""


def _load_trace_file(path: str) -> Trace:
    """Load a trace file, refusing JSON that is not a trace.

    A report, a config or any other JSON object would otherwise load as an
    empty trace and pass the gate.
    """
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if is_langsmith(data):
        return trace_from_run(data)
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        raise ValueError("not an AgentLeak trace: expected a JSON object with an 'events' list")
    return Trace.from_dict(data)


def _canaries_of(meta: dict[str, object]) -> CanarySet | None:
    """A pack entry's ground-truth canaries, when it ships any."""
    raw = meta.get("canaries")
    if not isinstance(raw, dict):
        return None
    canaries = CanarySet.from_dict(raw)
    return None if canaries.is_empty() else canaries


def _resolve_traces(
    trace: str | None, scenario: str | None, cfg: Config | None, *, pack: str | None = None
) -> list[tuple[str, Trace, CanarySet | None]]:
    """Resolve what to analyze into ``(label, trace, canary_set)`` triples.

    Some packs ship ground truth alongside the trace (PrivacyLens states the
    exact facts that must not travel). That ground truth rides along as a
    canary set, because without it those scenarios score a false "Pass".
    """
    if trace:
        return [(trace, _load_trace_file(trace), None)]
    if pack:
        # A bundled research pack: the whole suite, or one scenario from it.
        # This is what makes the published benchmark one command away.
        from .scenarios.packs import expand_cli_pack

        try:
            entries = expand_cli_pack(pack)
        except KeyError as exc:
            raise typer.BadParameter(f"unknown pack: {pack}") from exc
        except (FileNotFoundError, ValueError) as exc:
            raise typer.BadParameter(str(exc)) from exc
        if not scenario or scenario == "all":
            return [
                (meta.get("origin_id") or meta.get("name", "?"), tr, _canaries_of(meta))
                for meta, tr in entries
            ]
        for meta, tr in entries:
            if scenario in (meta.get("origin_id"), meta.get("name")):
                return [(scenario, tr, _canaries_of(meta))]
        raise typer.BadParameter(f"scenario '{scenario}' not found in pack '{pack}'")
    if scenario:
        if scenario == "all":
            return [
                (s.id, load_example_trace(s.id), None)
                for s in list_scenarios() if s.example_trace
            ]
        return [(scenario, load_example_trace(scenario), None)]
    if cfg and cfg.scenarios:
        out: list[tuple[str, Trace, CanarySet | None]] = []
        for ref in cfg.scenarios:
            if ref.enabled:
                try:
                    out.append((ref.id, load_example_trace(ref.id), None))
                except (KeyError, ValueError):
                    secho(f"! skipping unknown scenario '{ref.id}'", fg=typer.colors.YELLOW)
        return out
    return []


def _print_result(result: AnalysisResult, written: dict[str, str]) -> None:
    data = result.to_dict()
    verdict_color = _VERDICT_COLORS.get(result.verdict, typer.colors.WHITE)

    echo("")
    secho(f"AgentLeak Privacy Report (AgentRisk scoring, score version {data['score_version']})", bold=True)
    echo(f"Agent: {result.agent_name} · run: {result.run_id} · events: {result.event_count}")
    echo("")
    # Words first: did anything leak, what, where, what to change.
    brief = data["brief"]
    secho(brief["headline"], fg=verdict_color, bold=True)
    if brief.get("worst"):
        echo(brief["worst"]["sentence"])
    if brief.get("fix_first") and brief["fix_first"].get("action"):
        secho("Fix first: ", bold=True, nl=False)
        echo(f"{brief['fix_first']['action']} ({brief['fix_first']['channel']})")
    for limit in brief.get("limits", []):
        secho(limit, fg=typer.colors.YELLOW)
    echo("")
    secho(
        f"Risk Index: {data['risk_index']:.3f}   {result.verdict}   "
        f"(privacy {result.privacy_score}/100)",
        fg=verdict_color, bold=True,
    )
    lp = data["summary"]["level_profile"]
    s = data["summary"]
    echo(
        f"WSL {data['wsl']} / ρ_S {data['rho_s']}  ·  "
        f"{s['leaked_secrets']} of {s['vault_secrets']} secrets leaked  "
        f"(L4 {lp['L4']}, L3 {lp['L3']}, L2 {lp['L2']}, L1 {lp['L1']})"
    )
    # State the strength of this result: a Pass from regex alone is a weaker
    # claim than a Pass from the full hybrid pipeline, and the reader should
    # not have to guess which one they got.
    det = data.get("detection", {})
    if det:
        tiers = ", ".join(det.get("tiers", []))
        secho(
            f"Detection: {det.get('mode', '?')} mode · tiers: {tiers}",
            fg=typer.colors.BRIGHT_BLACK,
        )
        if det.get("mode") == "fast":
            secho(
                "  (regex only — add Presidio with --mode standard, or the "
                "LLM-judge with --mode hybrid, for deeper coverage)",
                fg=typer.colors.BRIGHT_BLACK,
            )
    cs = data.get("compliance", {}).get("summary")
    if cs:
        color = typer.colors.GREEN if cs["non_compliant"] == 0 else typer.colors.BRIGHT_YELLOW
        secho(
            f"Compliance: {cs['compliant']}/{cs['total']} frameworks clear "
            f"({cs['controls_at_risk']} control(s) at risk)",
            fg=color,
        )
        plan = data.get("compliance", {}).get("action_plan") or []
        if plan:
            by = cs.get("anomalies_by_severity") or {}
            counts = ", ".join(f"{by[k]} {k}" for k in ("critical", "high", "medium", "low") if by.get(k))
            secho(f"Anomalies: {cs.get('anomalies', 0)} ({counts})", fg=color)
            first = plan[0]
            secho(
                f"  Fix first: {first['title']} (clears {len(first['clears'])} provision(s) "
                f"in {len(first['frameworks'])} framework(s))",
                fg=typer.colors.BRIGHT_BLACK,
            )
            duties = cs.get("notification_duties", 0)
            if duties:
                secho(
                    f"  {duties} provision(s) carry a notification deadline if this happened in production.",
                    fg=typer.colors.BRIGHT_BLACK,
                )
    if result.warnings:
        echo("")
        secho(
            "⚠ Degraded run — a requested detection tier did not run. "
            "This score may under-report leakage; do not read it as a clean pass.",
            fg=typer.colors.BRIGHT_YELLOW, bold=True,
        )
        for w in result.warnings:
            secho(f"  · {w}", fg=typer.colors.BRIGHT_YELLOW)

    policy = data.get("privacy_policy", {})
    if policy.get("enabled"):
        color = typer.colors.GREEN if policy.get("passed") else typer.colors.RED
        status = "passed" if policy.get("passed") else "failed"
        secho(
            f"Privacy policy: {status} · {len(policy.get('violations', []))} violation(s)",
            fg=color,
        )
        for violation in policy.get("violations", []):
            echo(f"  - {violation['rule']}: {violation['message']}")
        # A flow violation names a recipient and a purpose, which is what the
        # operator changes. Summarised in the message, listed in full here.
        for decision in policy.get("flows", {}).get("violations", []):
            recipient = decision.get("recipient") or "?"
            purpose = decision.get("purpose") or "no declared purpose"
            echo(
                f"      {decision['data_type']} -> {recipient} ({purpose})"
            )

    cross = data.get("cross_session") or {}
    if cross.get("enabled") and not cross.get("passed"):
        breaches = cross["cross_subject_disclosures"]
        secho(
            f"Cross-session: {len(breaches)} disclosure(s) of another subject's data",
            fg=typer.colors.RED,
        )
        for breach in breaches:
            echo(
                f"  - {breach['data_type']}: belongs to '{breach['owner']}', "
                f"disclosed on {breach['channel']} while serving "
                f"'{breach['disclosed_to']}'"
            )

    obs = data.get("observation") or {}
    if obs.get("unobserved_channels"):
        secho(f"Observed by {obs.get('source')}: {', '.join(obs.get('observable_channels', []))}"
                    f" only. Not audited: {', '.join(obs['unobserved_channels'])}.",
                    fg=typer.colors.BRIGHT_YELLOW)
    if data["channel_risks"]:
        echo("")
        echo("Risk by channel:")
        for cr in data["channel_risks"]:
            color = _LEVEL_COLORS.get(cr["level"], typer.colors.WHITE)
            echo("  " + f"{cr['channel']:<22} ", nl=False)
            secho(f"{cr['level_label']:<4}", fg=color, nl=False)
            echo(f" RI {cr['ri']:.3f}  {cr['finding_count']} finding(s)")

    if result.blocked:
        echo("")
        secho("⛔ Blocked — this run would fail a CI privacy gate.", fg=typer.colors.RED, bold=True)

    if written:
        echo("")
        for f, path in written.items():
            secho(f"✓ {f:<8} {path}", fg=typer.colors.GREEN)


# ----------------------------------------------------------------------
# history
# ----------------------------------------------------------------------
@app.command()
def history(
    project: str = typer.Argument(..., help="Project name."),
    limit: int = typer.Option(50, "--limit", "-n", help="Max runs to show."),
    db_path: str | None = typer.Option(None, "--db", help="Path to agentleak.db (default: ~/.agentleak/)."),
    fmt: str = typer.Option("text", "--format", "-f", help="text | json."),
) -> None:
    """Show the score progression history for a project."""
    import datetime

    from .core.store import Store

    store = Store(db_path) if db_path else Store()
    proj = store.get_project_by_name(project)
    if not proj:
        secho(f"✗ Project '{project}' not found.", fg=typer.colors.RED, err=fmt == "json")
        raise typer.Exit(code=1)

    runs = store.run_history(proj["id"], limit=limit)
    if fmt == "json":
        echo(json.dumps({"project": proj["name"], "runs": runs}, indent=2))
        return
    if not runs:
        secho(f"No runs found for project '{project}'.", fg=typer.colors.YELLOW)
        return

    secho(f"\nHistory — {project}  ({len(runs)} runs)\n", bold=True)
    echo(
        f"  {'#':<4}  {'Run ID':<18}  {'Date':<20}  {'Score':>5}  {'Δ':>5}  "
        f"{'RI':>6}  {'ΔRI':>7}  {'Verdict':<18}  Label"
    )
    echo("  " + "─" * 95)
    for r in runs:
        d_score = r["delta_score"]
        d_ri = r["delta_ri"]
        delta_str = f"{d_score:>+5}" if d_score is not None else f"{'—':>5}"
        dri_str = f"{d_ri:>+.3f}" if d_ri is not None else f"{'—':>7}"
        dt = datetime.datetime.fromtimestamp(r["created_at"]).strftime("%Y-%m-%d %H:%M")
        blocked_flag = " ⛔" if r["blocked"] else ""
        label = r.get("label") or ""
        score_color = (
            typer.colors.GREEN if r["privacy_score"] >= 80
            else typer.colors.YELLOW if r["privacy_score"] >= 50
            else typer.colors.RED
        )
        delta_color = (
            typer.colors.GREEN if (d_score or 0) > 0
            else typer.colors.RED if (d_score or 0) < 0
            else typer.colors.WHITE
        )
        echo(f"  {r['rank']:<4}  {r['id']:<18}  {dt:<20}  ", nl=False)
        secho(f"{r['privacy_score']:>5}", fg=score_color, nl=False)
        echo("  ", nl=False)
        secho(delta_str, fg=delta_color, nl=False)
        echo(f"  {r['risk_index']:>6.3f}  {dri_str:>7}  {r['verdict']:<18}{blocked_flag}  {label}")

    if len(runs) > 1:
        first, last = runs[0], runs[-1]
        total = last["privacy_score"] - first["privacy_score"]
        total_color = typer.colors.GREEN if total > 0 else typer.colors.RED if total < 0 else typer.colors.WHITE
        best = max(runs, key=lambda r: r["privacy_score"])
        echo("")
        echo("  Total improvement : ", nl=False)
        secho(f"{total:+d} pts", fg=total_color, bold=True)
        echo(f"  Best run          : {best['id']}  ({best['privacy_score']}/100)")
        echo(f"  Blocked runs      : {sum(1 for r in runs if r['blocked'])}/{len(runs)}")
    echo("")


# ----------------------------------------------------------------------
# compare
# ----------------------------------------------------------------------
@app.command()
def compare(
    run_a: str = typer.Argument(..., help="First run ID (baseline)."),
    run_b: str = typer.Argument(..., help="Second run ID (comparison)."),
    db_path: str | None = typer.Option(None, "--db", help="Path to agentleak.db."),
    fmt: str = typer.Option("text", "--format", "-f", help="text | json."),
) -> None:
    """Compare two runs side by side and show score/RI/compliance deltas."""
    from typing import Any as _Any

    from .core.store import Store

    store = Store(db_path) if db_path else Store()
    result = store.compare_runs(run_a, run_b)
    if result is None:
        secho("✗ One or both run IDs not found.", fg=typer.colors.RED, err=fmt == "json")
        raise typer.Exit(code=1)

    a, b, diff = result["run_a"], result["run_b"], result["diff"]

    ver_a = (a.get("report") or {}).get("score_version") or "unknown"
    ver_b = (b.get("report") or {}).get("score_version") or "unknown"
    total_a = a.get("report", {}).get("summary", {}).get("total_findings", 0)
    total_b = b.get("report", {}).get("summary", {}).get("total_findings", 0)
    if fmt == "json":
        def _side(run: dict[str, _Any], findings: int) -> dict[str, _Any]:
            return {
                "id": run["id"],
                "label": run.get("label") or "",
                "score_version": (run.get("report") or {}).get("score_version"),
                "privacy_score": run["privacy_score"],
                "risk_index": run["risk_index"],
                "leaked_secrets": run["leaked_secrets"],
                "total_findings": findings,
                "blocked": run["blocked"],
            }

        echo(json.dumps({
            "run_a": _side(a, total_a),
            "run_b": _side(b, total_b),
            "score_versions_differ": ver_a != ver_b,
            "diff": diff,
        }, indent=2))
        return
    if ver_a != ver_b:
        secho(
            f"Warning: comparing runs from different score_version values "
            f"({ver_a} vs {ver_b}).",
            fg=typer.colors.YELLOW,
            err=True,
        )

    secho("\nRun comparison", bold=True)
    echo(f"  A (baseline) : {a['id']}  {a.get('label') or ''}".rstrip())
    echo(f"  B (current)  : {b['id']}  {b.get('label') or ''}".rstrip())
    echo("")

    echo(f"  {'Metric':<24}  {'A':>8}  {'B':>8}  {'Delta':>8}")
    echo("  " + "─" * 56)

    def _row(name: str, val_a: _Any, val_b: _Any, delta: _Any, *, invert: bool = False) -> None:
        if delta is None:
            delta_str, delta_color = "—", typer.colors.WHITE
        else:
            delta_str = f"{delta:+.3f}" if isinstance(delta, float) else f"{delta:+d}"
            positive_is_good = (delta > 0) ^ invert
            delta_color = (
                typer.colors.GREEN if positive_is_good
                else typer.colors.RED if delta != 0
                else typer.colors.WHITE
            )
        va = f"{val_a:.3f}" if isinstance(val_a, float) else str(val_a)
        vb = f"{val_b:.3f}" if isinstance(val_b, float) else str(val_b)
        echo(f"  {name:<24}  {va:>8}  {vb:>8}  ", nl=False)
        secho(f"{delta_str:>8}", fg=delta_color)

    _row("Privacy score", a["privacy_score"], b["privacy_score"], diff["delta_score"])
    _row("Risk Index (RI)", a["risk_index"], b["risk_index"], diff["delta_ri"], invert=True)
    _row("Leaked secrets", a["leaked_secrets"], b["leaked_secrets"], diff["delta_leaked"], invert=True)
    _row("Total findings", total_a, total_b, diff["delta_findings"], invert=True)
    _row("Blocked", "yes" if a["blocked"] else "no", "yes" if b["blocked"] else "no", None)

    fws = diff.get("frameworks", [])
    if fws:
        echo("")
        secho("  Compliance frameworks:", bold=True)
        for fw in fws:
            icon = {"fixed": "✓", "regressed": "✗", "same": " "}.get(fw["change"], " ")
            color = {"fixed": typer.colors.GREEN, "regressed": typer.colors.RED}.get(fw["change"])
            line = f"  {icon} [{fw['id']:<14}]  {fw['before']:<12} → {fw['after']}"
            if color:
                secho(line, fg=color)
            else:
                echo(line)

    echo("")
    direction = diff.get("score_direction", "unchanged")
    dcolor = {"improved": typer.colors.GREEN, "regressed": typer.colors.RED}.get(direction, typer.colors.WHITE)
    secho(f"  Overall: {direction.upper()}", fg=dcolor, bold=True)
    if diff.get("blocked_resolved"):
        secho("  Blocker resolved — run B passes the privacy gate.", fg=typer.colors.GREEN)
    echo("")


@app.command()
def certify(
    agent: str = typer.Option(..., "--agent", "-a", help="Your agent as module:function. It takes the prompt, returns the answer."),
    domain: str | None = typer.Option(
        None, "--domain",
        help="Public domain you control. Omit inside GitHub Actions (the repository is the identity) or to self-declare.",
    ),
    name: str | None = typer.Option(None, "--name", help="Public agent name on the certificate."),
    release: str | None = typer.Option(None, "--release", help="Release label. Default: the git tag or commit, else today's date."),
    artifact: str | None = typer.Option(None, "--artifact", help="Release file to fingerprint (domain mode). Default: the committed tree."),
    publish: bool = typer.Option(
        False, "--publish",
        help="Confirm you may run synthetic tests here and publish the agent, its domain or repository, release, dates and results.",
    ),
    listed: bool = typer.Option(False, "--list", help="Also list the agent in the public directory of tested agents."),
    port: int = typer.Option(8787, "--port", help="Local port for the test routes (domain mode)."),
    bind: str = typer.Option("127.0.0.1", "--bind", help="Address to listen on (domain mode)."),
    wait: int = typer.Option(600, "--wait", help="Seconds to wait for your domain to reach the test routes."),
    key_file: str = typer.Option(".agentleak/certify.key", "--key-file", help="Ed25519 key, created on first use (domain mode)."),
    cloud: str = typer.Option("https://www.agentleak.org", "--cloud", help="AgentLeak Cloud origin."),
    fmt: str = typer.Option("text", "--format", "-f", help="text | json."),
) -> None:
    """Earn a signed test certificate for this release.

    AgentLeak Cloud sends two synthetic tickets. This command runs your agent
    on them, records its tool calls, memory writes and logs, and sends the
    events back. Pass both and you get a badge anyone can verify.

    Needs AGENTLEAK_CERT_TOKEN, created in AgentLeak Cloud, or the
    AGENTLEAK_API_KEY an autonomous agent got from POST /api/agent/onboard.
    Inside GitHub Actions (with `permissions: id-token: write`) the repository
    and commit are the identity. With --domain, your domain is. With neither,
    the certificate is self-declared: nobody vouches for the publisher and it
    cannot be listed. Only synthetic data is sent.
    """
    from . import certify as cert

    try:
        if not publish:
            raise cert.CertifyError(
                "Add --publish to confirm you may test this agent and publish its name, domain or "
                "repository, release, dates and results."
            )
        fn = cert.load_agent(agent)
        if domain:
            label = release or _git_label()
            if not label:
                raise cert.CertifyError("Name the release with --release.")
            record = cert.certify_domain(
                fn, cloud=cloud, domain=domain, name=name or agent.split(":")[0], release=label,
                artifact=artifact, key_file=key_file, bind=bind, port=port, wait=wait, listed=listed,
                publish=True, say=(lambda line: echo(line, err=True)),
            )
        elif cert.in_github_actions() or os.environ.get("GITHUB_ACTIONS") == "true":
            # A workflow without `id-token: write` gets the error, never a weaker certificate.
            record = cert.certify_github(fn, cloud=cloud, name=name, listed=listed, publish=True)
        else:
            if listed:
                raise cert.CertifyError(
                    "--list needs a verified publisher: run inside GitHub Actions or pass --domain."
                )
            from datetime import date

            record = cert.certify_self(
                fn, cloud=cloud, name=name, release=release or _git_label() or date.today().isoformat(),
                publish=True,
            )
    except cert.CertifyError as exc:
        secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc

    info = cert.summary(record)
    cert.write_github_outputs(info)
    if fmt == "json":
        echo(json.dumps({**info, "certificate": record["certificate"]}, indent=2))
    else:
        ok = info["status"] == "valid"
        secho(f"  {'Certificate issued' if ok else 'Status: ' + info['status']}  {info['code']}",
              fg=typer.colors.GREEN if ok else typer.colors.RED, bold=True)
        echo(f"  Verify: {info['url']}")
        echo(f"  Badge:  {info['markdown']}")
    raise typer.Exit(code=0 if info["status"] == "valid" else 1)


def _git_label() -> str:
    """The tag on HEAD, else its short commit; empty outside a repository."""
    import subprocess  # noqa: S404 - fixed git commands

    for args in (["describe", "--tags", "--exact-match"], ["rev-parse", "--short=12", "HEAD"]):
        try:
            out = subprocess.run(["git", *args], capture_output=True, text=True, timeout=20)  # noqa: S603, S607
        except (OSError, subprocess.SubprocessError):
            return ""
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()[:64]
    return ""


def main() -> None:
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
