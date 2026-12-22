// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import type { ProjectAccess } from "@/lib/api"

export type ProjectTabId = "overview" | "audit" | "redteam" | "runs" | "agents" | "connect" | "settings"

export interface ProjectTab {
  id: ProjectTabId
  label: string
  /** One sentence on what the tab is for, shown on the project overview. */
  about: string
}

/**
 * The tabs of a project, in the order a reader meets them: where it stands,
 * the two ways to test, the results, then the setup.
 */
const ALL: (ProjectTab & { needs: "read" | "write" })[] = [
  { id: "overview", label: "Overview", about: "The latest result and what to do next.", needs: "read" },
  { id: "audit", label: "Test", about: "Run a ready-made scenario, or score a trace you recorded.", needs: "write" },
  { id: "redteam", label: "Simulate attacks", about: "Send known attacks at the agent and see which ones make it leak.", needs: "write" },
  { id: "runs", label: "Runs", about: "Every stored result of this project, and its trend over time.", needs: "read" },
  { id: "agents", label: "Agents", about: "The agents of this system, their tools, and the map of how data moves between them.", needs: "read" },
  { id: "connect", label: "Connect", about: "Send runs from your own code, and describe the agent's identity.", needs: "read" },
  { id: "settings", label: "Settings", about: "Detection, the laws that apply, the release gate and the model.", needs: "write" },
]

/** Tabs kept in older links: their content now lives in another tab. */
const MOVED: Record<string, ProjectTabId> = { card: "connect", model: "agents" }

export function projectTabs(access: ProjectAccess): ProjectTab[] {
  return ALL.filter((t) => t.needs === "read" || access !== "read").map(({ id, label, about }) => ({ id, label, about }))
}

/** The tab to show for a `?tab=` value: the first one when it is absent or not allowed. */
export function resolveTab(requested: string | null, tabs: ProjectTab[]): ProjectTabId {
  const wanted = requested ? (MOVED[requested] ?? requested) : ""
  return tabs.find((t) => t.id === wanted)?.id ?? tabs[0].id
}
