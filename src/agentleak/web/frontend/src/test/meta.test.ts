// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { describe, expect, it } from "vitest"
import { extensionLinks } from "@/lib/meta"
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
