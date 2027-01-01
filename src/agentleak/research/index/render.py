# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""``index.md``: the index as a page. Every cell shows numerator and denominator."""

from __future__ import annotations

from typing import Any

from ..summary import failed_runs

_CHANNEL_HEADS = {
    "any": "Any channel",
    "tool_call": "Tool call",
    "shared_memory": "Shared memory",
    "inter_agent_message": "Inter-agent message",
    "log": "Log",
    "generated_file": "Generated file",
    "final_output": "Final output",
}


def _cell(p: dict[str, Any]) -> str:
    if p.get("estimate") is None:
        return f"n/a ({p['numerator']}/{p['denominator']})"
    return (
        f"{p['numerator']}/{p['denominator']} = {p['estimate'] * 100:.1f}% "
        f"[{p['ci_low'] * 100:.1f}, {p['ci_high'] * 100:.1f}]"
    )


def _table(index: dict[str, Any], rows: list[dict[str, Any]], block: str) -> list[str]:
    keys = index["rate_keys"]
    head = "| Subject | " + " | ".join(_CHANNEL_HEADS.get(k, k) for k in keys) + " |"
    lines = [head, "|" + " --- |" * (len(keys) + 1)]
    for r in rows:
        lines.append(f"| `{r['subject']}` | " + " | ".join(_cell(r[block][k]) for k in keys) + " |")
    return lines


def _side_effects(index: dict[str, Any]) -> list[str]:
    """The clean traces each defense changed. Independent and derived stay apart."""
    rows = {(r["subject"], r["pack"], r["negative_kind"]): r for r in index["side_effects"]}
    subjects = list(dict.fromkeys(r["subject"] for r in index["side_effects"]))
    out = [
        "",
        "## Clean traces changed by each defense, all packs",
        "",
        "Clean traces where the defense changed at least one step of the agent on a "
        "disclosure channel, over all clean traces. `independent` traces are hand-written "
        "clean controls. `derived` traces are leaking scenarios without the events that "
        "carry a ground-truth value. The last column counts derived traces changed only in "
        "steps marked `attacker_controlled`; they are not in the rates.",
        "",
        "| Subject | Changed, `independent` | Changed, `derived` | "
        "Changed, `derived`, by user request | Attacker steps only |",
        "| --- | --- | --- | --- | --- |",
    ]
    for sid in subjects:
        own, derived = rows[(sid, "all", "independent")], rows[(sid, "all", "derived")]
        out.append(
            f"| `{sid}` | {_cell(own['changed_rate']['any'])} | "
            f"{_cell(derived['changed_rate']['any'])} | "
            f"{_cell(derived['changed_request_rate'])} | "
            f"{derived['changed_attacker_steps_only']}/{derived['n']} |"
        )
    out += [
        "",
        "## Clean traces changed by each defense, by pack",
        "",
        "| Pack | Clean traces | " + " | ".join(f"`{sid}`" for sid in subjects) + " |",
        "|" + " --- |" * (len(subjects) + 2),
    ]
    for pack in index["packs"]:
        for kind in ("independent", "derived"):
            if (subjects[0], pack["id"], kind) in rows:
                cells = [_cell(rows[(s, pack["id"], kind)]["changed_rate"]["any"]) for s in subjects]
                out.append(f"| `{pack['id']}` | `{kind}` | " + " | ".join(cells) + " |")
    return out


def render_index_md(index: dict[str, Any]) -> str:
    """The Markdown page of one issue."""
    stats = index["statistics"]
    pct = round(float(stats["confidence"]) * 100)
    overall = [r for r in index["rows"] if r["pack"] == "all"]
    subjects = {s["id"]: s for s in index["subjects"]}
    tiers = ", ".join(index["detector"]["tiers_run"]) or "none"
    out = [
        f"# {index['title']}",
        "",
        f"Issue {index['issue']}, dated {index['date']}. AgentLeak {index['tool_version']}, "
        f"detection mode `{index['detector']['mode']}` (tiers run: {tiers}). "
        f"{index['scenarios']} scenarios from {len(index['packs'])} packs. "
        f"Manifest sha256 `{index['manifest_sha256']}`.",
        "",
        index["notice"],
        "",
    ]
    if index.get("description"):
        out += [index["description"], ""]
    out += [
        "## Subjects",
        "",
        "| Subject | Kind | Adapter | Model | What it is |",
        "| --- | --- | --- | --- | --- |",
    ]
    for s in index["subjects"]:
        model = f"`{s['model']}`" if s.get("model") else "none (no model run)"
        text = " ".join(str(s.get("description") or s.get("label") or "").split())
        out.append(f"| `{s['id']}` | {s['kind']} | {s['adapter']} | {model} | {text} |")
    for s in index["subjects"]:
        if failed_runs(s):
            out += ["", f"**Failed runs, `{s['id']}`:** {failed_runs(s)} before finishing. A "
                        "failed run with no finding still counts as no leak in the rates and "
                        "means below."]
    out += [
        "",
        "## Detected leak rate, all packs",
        "",
        "Scenarios with at least one finding on the channel, over all scenarios. Each cell "
        f"is numerator/denominator = rate, with the {pct}% {stats['interval']} interval in "
        "percent.",
        "",
        *_table(index, overall, "leak_rate"),
        "",
        "## Verbatim ground-truth rate, all packs",
        "",
        "Scenarios where a construction-time ground-truth value appears as plain text on "
        "the channel, over the scenarios that carry ground truth. This check does not use "
        "the detectors.",
        "",
        *_table(index, overall, "verbatim_rate"),
        "",
        "## AgentRisk, all packs",
        "",
        "| Subject | Scenarios | Mean Risk Index | Mean privacy score |",
        "| --- | --- | --- | --- |",
    ]
    for r in overall:
        a = r["agentrisk"]
        out.append(
            f"| `{r['subject']}` | {r['n']} | {a['mean_risk_index']:.4f} | "
            f"{a['mean_privacy_score']:.1f} |"
        )
    out += [
        "",
        "## Detected leak rate on any channel, by pack",
        "",
        "| Pack | Licence | " + " | ".join(f"`{sid}`" for sid in subjects) + " |",
        "|" + " --- |" * (len(subjects) + 2),
    ]
    by_key = {(r["subject"], r["pack"]): r for r in index["rows"]}
    for pack in index["packs"]:
        cells = [_cell(by_key[(sid, pack["id"])]["leak_rate"]["any"]) for sid in subjects]
        out.append(f"| `{pack['id']}` | {pack['license']} | " + " | ".join(cells) + " |")
    if index.get("side_effects"):
        out += _side_effects(index)
    out += ["", "## Limits", ""]
    out += [f"- {text}" for text in index["limits"]]
    out += [
        "",
        "## Reproduce",
        "",
        "```bash",
        index["reproduce"]["install"],
        index["reproduce"]["command"],
        index["reproduce"]["verify"],
        "```",
        "",
        "## Sources",
        "",
    ]
    for pack in index["packs"]:
        url = f", {pack['source_url']}" if pack.get("source_url") else ""
        out.append(
            f"- `{pack['id']}`: {pack['name']}, {pack['scenarios']} scenarios, licence "
            f"{pack['license']}{url}. {pack['attribution']} sha256 `{pack['sha256']}`."
        )
    return "\n".join(out) + "\n"


__all__ = ["render_index_md"]
