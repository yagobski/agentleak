// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { describe, expect, it } from "vitest"
import { Folder } from "lucide-react"
import { latestInWords } from "@/features/ProjectOverview"
import { groupOf, groups, isCurrent, menuGroups, search, utilities, type Destination } from "@/layout/navigation"
import { appPathOf } from "@/pages/ExtensionPage"
import { projectTabs, resolveTab } from "@/lib/projectTabs"

const pages = groups.flatMap((g) => g.items)

describe("main menu", () => {
  it("opens on the overview and gives every entry a distinct route and a hint", () => {
    expect(pages[0].to).toBe("/")
    expect(new Set(pages.map((p) => p.to)).size).toBe(pages.length)
    for (const p of pages) expect(p.hint.length).toBeGreaterThan(10)
  })

  it("marks one entry current, the overview only on its own path", () => {
    expect(isCurrent("/", "/")).toBe(true)
    expect(isCurrent("/projects/p1", "/")).toBe(false)
    expect(isCurrent("/projects/p1", "/projects")).toBe(true)
    expect(isCurrent("/compare", "/runs")).toBe(true)
    expect(pages.filter((p) => isCurrent("/runs/r1", p.to)).map((p) => p.to)).toEqual(["/runs"])
  })

  it("names the group of a page for the breadcrumb, none for the overview", () => {
    expect(groupOf("/analyze")?.label).toBe("Testing")
    expect(groupOf("/projects")?.label).toBe("Workspace")
    expect(groupOf("/")).toBeUndefined()
    expect(groupOf("/settings")).toBeUndefined()
  })

  it("shows administration to admins only and the docs beside a hosted app", () => {
    const labels = (d: Destination[]) => d.map((x) => x.label)
    expect(labels(utilities(false, [], false))).toEqual(["Settings", "Documentation"])
    expect(labels(utilities(true, [{ label: "Organization", href: "/cloud-console" }], true))).toEqual([
      "Organization", "Administration", "Settings", "Documentation",
    ])
    expect(utilities(false, [], true).slice(-1)[0].to).toBe("/docs")
    expect(utilities(false, [], false).slice(-1)[0].to).toMatch(/^https:\/\/www\.agentleak\.org\//)
  })

  it("places an extension page in the group it names, or in the lower menu", () => {
    const pages = [
      { label: "Certificates", path: "/certificates", module: "/x.js", section: "Testing" },
      { label: "Team", path: "/team", module: "/x.js" },
    ]
    const menu = menuGroups(pages)
    expect(menu.find((g) => g.label === "Testing")?.items.slice(-1)[0].to).toBe("/certificates")
    expect(groupOf("/certificates", menu)?.label).toBe("Testing")
    expect(groups.flatMap((g) => g.items).some((i) => i.to === "/certificates")).toBe(false)
    expect(utilities(false, [], false, pages).map((d) => d.label)).toEqual(["Team", "Settings", "Documentation"])
  })

  it("turns a plain link into the app into a route, and leaves the others alone", () => {
    const link = (href: string, extra = {}) => {
      const url = new URL(href, "https://x.test")
      return Object.assign({ origin: url.origin, pathname: url.pathname, search: url.search, hash: url.hash, target: "", hasAttribute: () => false }, extra) as unknown as HTMLAnchorElement
    }
    const to = (a: HTMLAnchorElement) => appPathOf(a, "https://x.test")
    expect(to(link("/app/projects/p1?tab=runs#x"))).toBe("/projects/p1?tab=runs#x")
    expect(to(link("/app"))).toBe("/")
    expect(to(link("/apple"))).toBeNull()
    expect(to(link("/docs"))).toBeNull()
    expect(to(link("https://other.test/app/runs"))).toBeNull()
    expect(to(link("/app/runs", { target: "_blank" }))).toBeNull()
    expect(to(link("/app/runs", { hasAttribute: () => true }))).toBeNull()
  })

  it("searches pages by name or purpose and projects by name", () => {
    const projects: Destination[] = [{ to: "/projects/p1", label: "Support bot", icon: Folder, hint: "attacks" }]
    expect(search("", pages, projects)).toHaveLength(pages.length + 1)
    expect(search("  ATTACK ", pages, projects).map((d) => d.to)).toEqual(["/playground"])
    expect(search("support", pages, projects).map((d) => d.to)).toEqual(["/projects/p1"])
    expect(search("zzz", pages, projects)).toEqual([])
  })
})

describe("project tabs", () => {
  it("starts on the overview and hides what a reader may not do", () => {
    expect(projectTabs("owner").map((t) => t.id)).toEqual(["overview", "audit", "redteam", "runs", "agents", "connect", "settings"])
    expect(projectTabs("read").map((t) => t.id)).toEqual(["overview", "runs", "agents", "connect"])
  })

  it("keeps old links working and falls back to the overview", () => {
    const owner = projectTabs("owner")
    expect(resolveTab(null, owner)).toBe("overview")
    expect(resolveTab("runs", owner)).toBe("runs")
    expect(resolveTab("card", owner)).toBe("connect")
    expect(resolveTab("model", owner)).toBe("agents")
    expect(resolveTab("settings", projectTabs("read"))).toBe("overview")
    expect(resolveTab("nope", owner)).toBe("overview")
  })

  it("says the latest result in plain words", () => {
    expect(latestInWords({ leaked_secrets: 0, blocked: false })).toMatch(/leaked nothing/)
    expect(latestInWords({ leaked_secrets: 1, blocked: true })).toMatch(/1 sensitive value\. The release gate would stop it/)
    expect(latestInWords({ leaked_secrets: 4, blocked: false })).toMatch(/4 sensitive values\. .*lets it through/)
  })
})
