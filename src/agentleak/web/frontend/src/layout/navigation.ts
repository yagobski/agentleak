// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import {
  BookOpen,
  Building2,
  ChartNoAxesColumn,
  FolderKanban,
  LayoutDashboard,
  Library,
  Rows3,
  ScanSearch,
  Settings,
  Swords,
  UserCog,
  type LucideIcon,
} from "lucide-react"
import type { AppLink } from "@/lib/api"

/** One place a reader can go: a page of the app, or a page served beside it. */
export interface Destination {
  label: string
  to: string
  icon: LucideIcon
  /** One sentence saying what the page is for, shown in search and on hover. */
  hint: string
  /** Served outside the app router: a full page load, not a route change. */
  external?: boolean
  /** Opens in a new tab (documentation on another origin). */
  newTab?: boolean
}

export interface NavGroup {
  /** Empty for the first group: the home page needs no heading above it. */
  label: string
  items: Destination[]
}

/**
 * The main menu. Home first, then what the reader keeps (their agents and
 * results), then what they do (tests), which is the order most products use.
 */
export const groups: NavGroup[] = [
  {
    label: "",
    items: [{ to: "/", label: "Overview", icon: LayoutDashboard, hint: "Which agents leak and which one to look at first" }],
  },
  {
    label: "Workspace",
    items: [
      { to: "/projects", label: "Projects", icon: FolderKanban, hint: "One project per agent: its tests, results and settings" },
      { to: "/runs", label: "Runs", icon: Rows3, hint: "Every stored test result, with filters and comparison" },
    ],
  },
  {
    label: "Testing",
    items: [
      { to: "/analyze", label: "Test an agent", icon: ScanSearch, hint: "Score one recorded run of your agent" },
      { to: "/playground", label: "Simulate attacks", icon: Swords, hint: "Run known attacks against a project and see which ones leak" },
      { to: "/benchmarks", label: "Benchmarks", icon: ChartNoAxesColumn, hint: "Run published privacy benchmarks with your models" },
      { to: "/scenarios", label: "Scenarios", icon: Library, hint: "The library of ready-made test cases" },
    ],
  },
]

/** The public documentation: beside the app when hosted, on the project site otherwise. */
export function docsLink(hosted: boolean): Destination {
  return {
    label: "Documentation",
    to: hosted ? "/docs" : "https://www.agentleak.org/docs",
    icon: BookOpen,
    hint: "Guides, the CLI and the API reference",
    external: true,
    newTab: true,
  }
}

/** The lower menu: help, pages an extension serves, administration, settings. */
export function utilities(admin: boolean, links: AppLink[], hosted: boolean): Destination[] {
  const items: Destination[] = links.map(({ label, href }) => ({
    label,
    to: href,
    icon: Building2,
    hint: `Open ${label}`,
    external: true,
  }))
  if (admin) items.push({ label: "Administration", to: "/admin", icon: UserCog, hint: "Accounts, usage and the audit log" })
  items.push({ label: "Settings", to: "/settings", icon: Settings, hint: "Your account, password and default model" })
  items.push(docsLink(hosted))
  return items
}

/** Whether a menu entry is the current page. Compare is reached from Runs. */
export function isCurrent(path: string, to: string): boolean {
  if (to === "/") return path === "/"
  return path === to || path.startsWith(`${to}/`) || (path === "/compare" && to === "/runs")
}

/** The menu group the current page belongs to, for the breadcrumb. */
export function groupOf(path: string): NavGroup | undefined {
  return groups.find((g) => g.label && g.items.some((item) => isCurrent(path, item.to)))
}

/** Pages and projects matching what the reader typed, pages first. */
export function search(query: string, pages: Destination[], projects: Destination[]): Destination[] {
  const q = query.toLowerCase().trim()
  if (!q) return [...pages, ...projects]
  const hit = (d: Destination, withHint: boolean) =>
    d.label.toLowerCase().includes(q) || (withHint && d.hint.toLowerCase().includes(q))
  return [...pages.filter((d) => hit(d, true)), ...projects.filter((d) => hit(d, false))]
}
