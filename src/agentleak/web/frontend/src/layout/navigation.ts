// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import {
  BadgeCheck,
  BookOpen,
  Building2,
  ChartNoAxesColumn,
  FolderKanban,
  LayoutDashboard,
  Library,
  Puzzle,
  Rows3,
  ScanSearch,
  Settings,
  Swords,
  UserCog,
  type LucideIcon,
} from "lucide-react"
import type { AppLink, AppPage } from "@/lib/api"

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

/** Icons an extension page may name; any other name gets the neutral one. */
const PAGE_ICONS: Record<string, LucideIcon> = {
  "badge-check": BadgeCheck,
  building: Building2,
  chart: ChartNoAxesColumn,
  library: Library,
}

const pageEntry = (page: AppPage): Destination => ({
  label: page.label,
  to: page.path,
  icon: PAGE_ICONS[page.icon ?? ""] ?? Puzzle,
  hint: page.description || `Open ${page.label}`,
})

const inGroup = (page: AppPage) => groups.some((g) => g.label !== "" && g.label === page.section)

/** The main menu with the extension pages that name one of its groups. */
export function menuGroups(pages: AppPage[]): NavGroup[] {
  return groups.map((g) => {
    const own = g.label ? pages.filter((p) => p.section === g.label) : []
    return own.length ? { ...g, items: [...g.items, ...own.map(pageEntry)] } : g
  })
}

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
export function utilities(admin: boolean, links: AppLink[], hosted: boolean, pages: AppPage[] = []): Destination[] {
  const items: Destination[] = pages.filter((p) => !inGroup(p)).map(pageEntry)
  items.push(...links.map(({ label, href }) => ({
    label,
    to: href,
    icon: Building2,
    hint: `Open ${label}`,
    external: true,
  })))
  if (admin) items.push({ label: "Administration", to: "/admin", icon: UserCog, hint: "Accounts, projects, runs, the audit log and the server" })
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
export function groupOf(path: string, menu: NavGroup[] = groups): NavGroup | undefined {
  return menu.find((g) => g.label && g.items.some((item) => isCurrent(path, item.to)))
}

/** Pages and projects matching what the reader typed, pages first. */
export function search(query: string, pages: Destination[], projects: Destination[]): Destination[] {
  const q = query.toLowerCase().trim()
  if (!q) return [...pages, ...projects]
  const hit = (d: Destination, withHint: boolean) =>
    d.label.toLowerCase().includes(q) || (withHint && d.hint.toLowerCase().includes(q))
  return [...pages.filter((d) => hit(d, true)), ...projects.filter((d) => hit(d, false))]
}
