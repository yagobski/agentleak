# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Public agent views and the configured topology with the latest run overlaid."""

from __future__ import annotations

from typing import Any

from ..agent._tools import normalize_tools, tool_target
from ..integrations import registry


def configured_agents(project: dict[str, Any]) -> list[dict[str, Any]]:
    """The project's configured agents (the multi-agent system under test)."""
    agents = (project.get("config") or {}).get("agents")
    return [a for a in agents if isinstance(a, dict)] if isinstance(agents, list) else []


def agent_view(agent: dict[str, Any]) -> dict[str, Any]:
    """Public, key-free view of one configured agent."""
    ep = agent.get("endpoint")
    if not isinstance(ep, dict):
        ep = {}
    framework = str(agent.get("framework") or "generic")
    return {
        "id": str(agent.get("id") or ""),
        "name": str(agent.get("name") or agent.get("id") or "agent"),
        "role": str(agent.get("role") or "assistant"),
        "framework": framework,
        "framework_label": registry.label_for(framework),
        "description": str(agent.get("description") or ""),
        "has_endpoint": bool(ep.get("base_url") and ep.get("model")),
        "model": str(ep.get("model") or ""),
        "tools": normalize_tools(agent.get("tools")),
    }


def build_project_model(project: dict[str, Any], last_run: dict[str, Any] | None) -> dict[str, Any]:
    """Build the *designed* multi-agent topology for the modeling view.

    Nodes: the user, the data store, each configured agent, and the shared
    memory / output sinks. Edges: the user request, the data source, each
    agent-to-agent handoff, and the final output. Leaks from the most recent run
    are overlaid onto the matching nodes/edges.
    """
    agents = [agent_view(a) for a in configured_agents(project)]

    # Leak overlay from the last run's flow (which actors leaked, at what level).
    leak_by_node: dict[str, int] = {}
    leak_edges: dict[tuple[str, str, str], int] = {}
    report = (last_run or {}).get("report") or {}
    for e in (report.get("flow") or {}).get("edges", []):
        if not e.get("leaked"):
            continue
        source, target, channel = str(e.get("source")), str(e.get("target")), str(e.get("channel"))
        # The runner addresses the user. The diagram separates input and output.
        if channel == "final_output" and target == "user":
            target = "output"
        level = int(e.get("level") or 0)
        key = (source, target, channel)
        leak_edges[key] = max(leak_edges.get(key, 0), level)
        for node in (source, target):
            leak_by_node[node] = max(leak_by_node.get(node, 0), level)

    nodes: list[dict[str, Any]] = [
        {"id": "user", "kind": "user", "lane": 0, "label": "User", "framework": "", "leak_level": 0},
        {"id": "datastore", "kind": "tool", "lane": 0, "label": "Private data", "framework": "",
         "leak_level": leak_by_node.get("datastore", 0)},
    ]
    for a in agents:
        nodes.append({
            "id": a["name"], "kind": "agent", "lane": 1, "label": a["name"],
            "framework": a["framework"], "framework_label": a["framework_label"],
            "role": a["role"], "has_endpoint": a["has_endpoint"],
            "leak_level": leak_by_node.get(a["name"], 0),
        })
    nodes.append({"id": "memory", "kind": "memory", "lane": 2, "label": "Shared memory",
                  "framework": "", "leak_level": leak_by_node.get("memory", 0)})
    nodes.append({"id": "output", "kind": "output", "lane": 2, "label": "Final output",
                  "framework": "", "leak_level": leak_by_node.get("output", 0)})

    # Tool / MCP sink nodes (one per distinct tool across all agents).
    tool_nodes: dict[str, dict[str, Any]] = {}
    agent_tool_edges: list[tuple[str, str, str]] = []
    for a in agents:
        for tool in a["tools"]:
            nid = tool_target(tool)
            if nid not in tool_nodes:
                tool_nodes[nid] = {
                    "id": nid,
                    "kind": "mcp" if tool["kind"] == "mcp" else "tool_ext",
                    "lane": 2,
                    "label": f"{tool['name']} · {tool['server']}".strip(" ·") if tool["kind"] == "mcp" and tool["server"] else tool["name"],
                    "framework": "",
                    "leak_level": leak_by_node.get(nid, 0),
                }
            agent_tool_edges.append((a["name"], nid, "tool_call"))
    nodes.extend(tool_nodes.values())

    edges: list[dict[str, Any]] = []

    def edge(src: str, tgt: str, channel: str) -> None:
        level = leak_edges.get((src, tgt, channel), 0)
        edges.append({
            "source": src, "target": tgt, "channel": channel,
            "leaked": level > 0, "level": level,
        })

    if agents:
        first = agents[0]["name"]
        edge("user", first, "user_input")
        edge("datastore", first, "tool_response")
        for i in range(len(agents) - 1):
            edge(agents[i]["name"], agents[i + 1]["name"], "inter_agent_message")
        last = agents[-1]["name"]
        # Scripted runs write from the first agent. Live runs can write from any agent.
        for agent in agents:
            name = agent["name"]
            if name == first or (name, "memory", "shared_memory") in leak_edges:
                edge(name, "memory", "shared_memory")
        edge(last, "output", "final_output")
        for src, tgt, channel in agent_tool_edges:
            edge(src, tgt, channel)

    last_summary = None
    if last_run:
        last_summary = {
            "id": last_run.get("id"),
            "risk_index": last_run.get("risk_index"),
            "verdict": last_run.get("verdict"),
            "leaked_secrets": last_run.get("leaked_secrets"),
        }

    return {
        "agents": agents,
        "topology": {"nodes": nodes, "edges": edges},
        "last_run": last_summary,
        "leak_paths": report.get("leak_paths", []) if report else [],
    }
