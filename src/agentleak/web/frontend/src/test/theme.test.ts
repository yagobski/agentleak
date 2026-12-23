// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { describe, expect, it } from "vitest"
import { isLight } from "@/lib/theme"

describe("theme", () => {
  it("is dark unless the reader, or the device they defer to, says light", () => {
    expect(isLight(null, true)).toBe(false)
    expect(isLight("dark", true)).toBe(false)
    expect(isLight("light", false)).toBe(true)
    expect(isLight("system", true)).toBe(true)
    expect(isLight("system", false)).toBe(false)
  })
})
