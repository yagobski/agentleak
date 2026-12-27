// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { describe, expect, it } from "vitest"
import { CAPTURE_WAYS, FORMATS, SAMPLE_TRACE, coverage, formatLabel } from "@/lib/traceInput"

const emissions = ["final_output", "inter_agent_message", "shared_memory", "tool_call", "log", "generated_file"]

describe("recording coverage", () => {
  it("separates the channels a recording has from those it cannot show", () => {
    const c = coverage({ user_input: 2, tool_call: 5, final_output: 1 }, emissions)
    expect(c.seen.map((s) => s.channel)).toEqual(["tool_call", "final_output"])
    expect(c.unseen).toEqual(["inter_agent_message", "shared_memory", "log", "generated_file"])
    expect(c.outputOnly).toBe(false)
  })

  it("flags a recording that only has the final answer", () => {
    expect(coverage({ user_input: 1, final_output: 1 }, emissions).outputOnly).toBe(true)
    expect(coverage({ user_input: 1 }, emissions).outputOnly).toBe(false)
    expect(coverage({ user_input: 1 }, emissions).seen).toEqual([])
  })
})

describe("recording formats and help", () => {
  it("names every format and falls back to readable words", () => {
    expect(new Set(FORMATS.map((f) => f.id)).size).toBe(FORMATS.length)
    expect(formatLabel("langsmith")).toBe("LangSmith runs")
    expect(formatLabel("claude_code")).toBe("Claude Code transcript")
    expect(formatLabel("some_new_format")).toBe("some new format")
  })

  it("ships a sample that is a valid trace with a leak outside the final answer", () => {
    const sample = JSON.parse(SAMPLE_TRACE)
    const channels = sample.events.map((e: { channel: string }) => e.channel)
    expect(channels).toContain("tool_call")
    expect(channels[channels.length - 1]).toBe("final_output")
    expect(JSON.stringify(sample.events[sample.events.length - 1])).not.toContain("example.com")
  })

  it("offers three ways to get a recording, each with code", () => {
    expect(CAPTURE_WAYS.map((w) => w.id)).toEqual(["sdk", "existing", "cli"])
    for (const w of CAPTURE_WAYS) expect(w.code.length).toBeGreaterThan(20)
  })
})
