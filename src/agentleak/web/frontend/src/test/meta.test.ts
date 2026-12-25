// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { describe, expect, it } from "vitest"
import { adminPages, extensionLinks, extensionPages, menuPages } from "@/lib/meta"
import type { Meta } from "@/lib/api"

describe("extensionLinks", () => {
  it("keeps same-origin paths with a label, from every extension", () => {
    const meta = {
      extensions: [
        { name: "a", app_links: [{ label: "Organization", href: "/cloud-console" }] },
        {
          name: "b",
          app_links: [
            { label: "Elsewhere", href: "https://example.com/" },
            { label: "Protocol-relative", href: "//example.com/x" },
            { label: "Backslash", href: "/\\example.com" },
            { label: "", href: "/blank" },
            { label: "Script", href: "javascript:alert(1)" },
          ],
          sign_in: [{ label: "GitHub", href: "/api/cloud/auth/github/start" }],
        },
        { name: "c" },
      ],
    } as unknown as Meta
    expect(extensionLinks(meta, "app_links")).toEqual([{ label: "Organization", href: "/cloud-console" }])
    expect(extensionLinks(meta, "sign_in")).toEqual([{ label: "GitHub", href: "/api/cloud/auth/github/start" }])
    expect(extensionLinks(null, "app_links")).toEqual([])
  })
})

describe("extensionPages", () => {
  const page = { label: "Reports", path: "/reports", module: "/files/page.js" }
  const read = (...app_pages: unknown[]) => extensionPages({ extensions: [{ name: "a", app_pages }] } as unknown as Meta)

  it("keeps a page whose files this server serves", () => {
    expect(read(page, { ...page, style: "/files/page.css" })).toHaveLength(2)
    expect(extensionPages(null)).toEqual([])
  })

  it("never loads a module or a stylesheet from elsewhere", () => {
    for (const bad of ["https://example.com/x.js", "//example.com/x.js", "/\\example.com", "", undefined, "data:text/javascript,1"]) {
      expect(read({ ...page, module: bad })).toEqual([])
      if (bad) expect(read({ ...page, style: bad })).toEqual([])
    }
    expect(read({ ...page, path: "/a/b" }, { ...page, path: "reports" }, { ...page, label: " " }, null)).toEqual([])
  })

  it("keeps administration pages out of the menu everyone sees", () => {
    const meta = { extensions: [{ name: "a", app_pages: [page, { ...page, path: "/plans", section: "Administration" }] }] } as unknown as Meta
    expect(menuPages(meta).map((p) => p.path)).toEqual(["/reports"])
    expect(adminPages(meta).map((p) => p.path)).toEqual(["/plans"])
  })
})
