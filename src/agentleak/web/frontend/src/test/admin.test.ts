// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { describe, expect, it } from "vitest"
import type { AdminUser } from "@/lib/api"
import { inGroup } from "@/pages/admin/Accounts"
import { axisTop } from "@/pages/admin/DayChart"
import { ago, bytes, describeAction } from "@/pages/admin/shared"

describe("admin console", () => {
  it("gives the chart an even top at or above the largest day", () => {
    expect([0, 1, 2, 3, 7, 10, 11, 25, 61, 99, 850].map(axisTop)).toEqual([2, 2, 2, 4, 8, 10, 20, 40, 80, 100, 1000])
  })

  it("says what an audit entry did, and never hides one it does not know", () => {
    expect(describeAction({ action: "user.update", detail: "is_admin=True, disabled=False" }).title).toBe("Made admin, Account enabled")
    expect(describeAction({ action: "user.update", detail: "is_admin=True, new=1" })).toEqual({ title: "Account changed", detail: "is_admin=True, new=1" })
    expect(describeAction({ action: "user.sign_out", detail: "sessions=1" }).detail).toBe("1 session ended")
    expect(describeAction({ action: "x.y", detail: "z" })).toEqual({ title: "x.y", detail: "z" })
  })

  it("groups accounts", () => {
    const u = { is_admin: false, disabled: true, run_count: 0 } as AdminUser
    expect((["all", "admins", "disabled", "idle"] as const).map((g) => inGroup(u, g))).toEqual([true, false, true, true])
  })

  it("writes times and sizes for reading", () => {
    expect([10, 120, 7200, 90000, 5 * 86400].map((s) => ago(1e9 - s, 1e9))).toEqual(["just now", "2 min ago", "2 h ago", "yesterday", "5 days ago"])
    expect([500, 1536, 50 * 1024 ** 2, null].map(bytes)).toEqual(["500 B", "1.5 KB", "50 MB", "unknown"])
  })
})
