# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Snapshot of the surfaces docs/stability.md promises to keep.

Two files under ``tests/fixtures/stability/``:

* ``public_api.json``: the names in ``agentleak.__all__``, the parameters of
  each public callable, every CLI command with its flags, and the exit codes.
* ``golden_reports.json``: the stable fields of the report for three bundled
  scenarios.

``tests/test_stability_contract.py`` compares the current code with them.

    python scripts/stability_snapshot.py            # print the differences
    python scripts/stability_snapshot.py --update   # rewrite both files

Update only on purpose, and say why in the changelog: a removed name, a removed
flag or a moved score is a breaking change under docs/stability.md.
"""

from __future__ import annotations

import argparse
import enum
import inspect
import json
import sys
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "stability"
PUBLIC_API = FIXTURES / "public_api.json"
GOLDEN_REPORTS = FIXTURES / "golden_reports.json"

#: One leaking scenario from two domains and one clean control.
GOLDEN_SCENARIOS = ("healthcare_patient_summary", "finance_loan_review", "hr_clean_case")

#: Report keys compared as they are.
STABLE_TOP_LEVEL = (
    "report", "version", "scoring", "score_version", "scenario_id", "event_count",
    "privacy_score", "verdict", "risk_index", "wsl", "rho_s", "blocked", "degraded",
)
STABLE_SUMMARY = (
    "total_findings", "leaked_secrets", "vault_secrets", "level_profile",
    "vault_level_profile", "has_critical",
)
STABLE_CHANNEL_RISK = ("channel", "level", "level_label", "ri", "finding_count")
STABLE_FINDING = ("channel", "data_type", "severity", "level", "level_label", "detector")


def _params(obj: Any) -> list[dict[str, Any]] | None:
    target = obj.__init__ if inspect.isclass(obj) else obj
    try:
        signature = inspect.signature(target)
    except (TypeError, ValueError):
        return None
    out = []
    for name, param in signature.parameters.items():
        if name == "self":
            continue
        out.append({
            "name": name,
            "kind": param.kind.name,
            "required": param.default is inspect.Parameter.empty
            and param.kind not in (param.VAR_POSITIONAL, param.VAR_KEYWORD),
        })
    return out


def python_api() -> dict[str, Any]:
    import agentleak

    names: dict[str, Any] = {}
    for name in sorted(agentleak.__all__):
        obj = getattr(agentleak, name)
        if inspect.isclass(obj):
            kind = "class"
        elif callable(obj):
            kind = "function"
        else:
            kind = "value"
        entry: dict[str, Any] = {"kind": kind}
        # An Enum's constructor signature belongs to the interpreter and differs
        # between Python versions; its members are the contract, not its call.
        is_enum = inspect.isclass(obj) and issubclass(obj, enum.Enum)
        if kind in ("class", "function") and not is_enum:
            params = _params(obj)
            if params is not None:
                entry["params"] = params
        fields = getattr(obj, "model_fields", None)
        if kind == "class" and isinstance(fields, dict):
            entry["fields"] = sorted(fields)
        if kind == "class":
            entry["methods"] = {
                method: _params(member)
                for method, member in sorted(vars(obj).items())
                if not method.startswith("_") and inspect.isfunction(member)
            }
        names[name] = entry
    return names


def _click_command(command: Any) -> dict[str, Any]:
    # Duck-typed: Typer has used click's classes and, later, its own copy.
    entry: dict[str, Any] = {"options": [], "arguments": []}
    for param in command.params:
        kind = getattr(param, "param_type_name", "")
        if kind == "option":
            entry["options"].extend([*param.opts, *param.secondary_opts])
        elif kind == "argument":
            entry["arguments"].append(param.name)
    entry["options"] = sorted(set(entry["options"]))
    subcommands = getattr(command, "commands", None)
    if isinstance(subcommands, dict):
        entry["commands"] = {
            name: _click_command(sub) for name, sub in sorted(subcommands.items())
        }
    return entry


def cli_surface() -> dict[str, Any]:
    import typer

    from agentleak.cli import app

    root = typer.main.get_command(app)
    return _click_command(root)


def exit_codes() -> dict[str, Any]:
    from agentleak.selftest.document import EXIT_CODES

    return {
        # `agentleak run`, `scan`, `validate`, `report`: see docs/stability.md.
        "gate": {"pass": 0, "blocked": 1, "usage": 2},
        "selftest": dict(sorted(EXIT_CODES.items(), key=lambda kv: kv[1])),
    }


def public_api() -> dict[str, Any]:
    from agentleak.core.versions import REPORT_SCHEMA_VERSION, SCORE_VERSION

    return {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "score_version": SCORE_VERSION,
        "python": python_api(),
        "cli": cli_surface(),
        "exit_codes": exit_codes(),
    }


def stable_view(report: dict[str, Any]) -> dict[str, Any]:
    """The fields of a report that docs/stability.md freezes, and nothing else."""
    view: dict[str, Any] = {key: report.get(key) for key in STABLE_TOP_LEVEL}
    view["summary"] = {key: report["summary"].get(key) for key in STABLE_SUMMARY}
    view["channel_risks"] = sorted(
        ({key: risk.get(key) for key in STABLE_CHANNEL_RISK} for risk in report["channel_risks"]),
        key=lambda risk: risk["channel"],
    )
    view["findings"] = sorted(
        ({key: finding.get(key) for key in STABLE_FINDING} for finding in report["findings"]),
        key=lambda f: json.dumps(f, sort_keys=True),
    )
    view["privacy_policy_passed"] = report["privacy_policy"]["passed"]
    return view


def golden_reports() -> dict[str, Any]:
    from agentleak import AgentLeakRunner
    from agentleak.scenarios import load_example_trace

    out: dict[str, Any] = {}
    for scenario in GOLDEN_SCENARIOS:
        result = AgentLeakRunner().analyze(load_example_trace(scenario))
        out[scenario] = stable_view(result.to_dict())
    return out


def _dump(data: Any) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="rewrite the snapshot files")
    args = parser.parse_args(argv)

    current = {PUBLIC_API: public_api(), GOLDEN_REPORTS: golden_reports()}
    changed = False
    for path, data in current.items():
        text = _dump(data)
        if args.update:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            print(f"wrote {path}")
            continue
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            changed = True
            print(f"differs: {path}")
    if changed:
        print("Run with --update only if the change is intended (docs/stability.md).")
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
