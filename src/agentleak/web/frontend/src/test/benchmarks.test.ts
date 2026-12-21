// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { describe, expect, it } from "vitest"
import { parseRecords } from "@/pages/Benchmarks"

describe("benchmark imports", () => {
  const row = { final_response: "Done", V_vis: { rate: 0.25 } }
  const json = JSON.stringify(row)

  it("reads a run, JSONL and Dataset viewer records", () => {
    expect(parseRecords(json)).toEqual([row])
    expect(parseRecords(json + "\n" + json)).toEqual([row, row])
    expect(parseRecords(JSON.stringify({ rows: [{ row_idx: 0, row }] }))).toEqual([row])
  })

  it("rejects malformed, empty and oversized batches", () => {
    for (const text of ["[", "[]", "null", "12", JSON.stringify(Array(101).fill(row))]) {
      expect(() => parseRecords(text)).toThrow()
    }
  })
})
