// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { describe, expect, it } from "vitest"
import { orderFrameworks } from "@/lib/onboarding"

const t = (id: string) => ({ id, label: id })

describe("orderFrameworks", () => {
  it("puts the common frameworks first, in a fixed order", () => {
    const out = orderFrameworks([t("smolagents"), t("mcp"), t("langchain"), t("generic")]).map((f) => f.id)
    expect(out).toEqual(["generic", "langchain", "mcp", "smolagents"])
  })

  it("keeps a framework it does not know, in the server's order", () => {
    const out = orderFrameworks([t("zeta"), t("alpha"), t("crewai")]).map((f) => f.id)
    expect(out).toEqual(["crewai", "zeta", "alpha"])
  })

  it("does not change the list it is given", () => {
    const input = [t("otel"), t("generic")]
    orderFrameworks(input)
    expect(input.map((f) => f.id)).toEqual(["otel", "generic"])
  })
})
