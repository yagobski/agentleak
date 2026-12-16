// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import type { AgentType } from "./api"

// Shown first when the server lists them; anything else follows in the
// server's order, so a framework added to the registry still appears.
export const POPULAR_FRAMEWORKS = ["generic", "langchain", "langgraph", "openai_swarm", "crewai", "mcp", "pydantic_ai", "llamaindex"]

/** The guided setup's framework picker order: the common ones first, the rest as the server lists them. */
export function orderFrameworks(types: readonly AgentType[]): AgentType[] {
  const rank = (id: string) => {
    const i = POPULAR_FRAMEWORKS.indexOf(id)
    return i < 0 ? POPULAR_FRAMEWORKS.length : i
  }
  // Array.prototype.sort is stable, so equal ranks keep the server's order.
  return [...types].sort((a, b) => rank(a.id) - rank(b.id))
}
