// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import type { TraceDoc } from "@/lib/api"

/** What the server found in a recording, before any scoring. */
export interface TraceReading {
  format: string
  notes: string[]
  events: number
  channels: Record<string, number>
  parties: string[]
  trace: TraceDoc
}

/** The formats the engine reads, in the order a newcomer is likely to have them. */
export const FORMATS: { id: string; label: string; from: string }[] = [
  { id: "openai_chat", label: "OpenAI chat messages", from: "the messages list of a chat-completions call" },
  { id: "openai_responses", label: "OpenAI Responses or Agents SDK items", from: "result.to_input_list() or response.output" },
  { id: "claude_code", label: "Claude Code transcript", from: "a session .jsonl file" },
  { id: "langsmith", label: "LangSmith runs", from: "a run tree or JSON/JSONL runs for one trace" },
  { id: "otel_genai", label: "OpenTelemetry GenAI spans", from: "an OTLP JSON export" },
  { id: "otel_openinference", label: "OpenInference spans", from: "an OTLP JSON export" },
  { id: "agent_steps", label: "Agent steps", from: "action and observation steps (OpenHands, Cline, computer use)" },
  { id: "agentleak_trace", label: "AgentLeak trace", from: "the SDK, the CLI or a file with an events list" },
  { id: "agentleak_events", label: "AgentLeak events", from: "JSON lines, one event per line" },
]

export function formatLabel(id: string): string {
  return FORMATS.find((f) => f.id === id)?.label ?? id.replace(/_/g, " ")
}

export interface Coverage {
  /** Emission channels the recording has events on, most events first. */
  seen: { channel: string; events: number }[]
  /** Emission channels with no event: a leak there cannot be found. */
  unseen: string[]
  /** Only the final answer was recorded, the case a plain output filter already covers. */
  outputOnly: boolean
}

/**
 * Which of the channels an agent can leak through the recording covers.
 * A channel without events is not a clean channel: nothing was recorded there.
 */
export function coverage(channels: Record<string, number>, emissions: readonly string[]): Coverage {
  const seen = emissions
    .filter((c) => (channels[c] ?? 0) > 0)
    .map((c) => ({ channel: c, events: channels[c] }))
    .sort((a, b) => b.events - a.events)
  const unseen = emissions.filter((c) => !(channels[c] > 0))
  return { seen, unseen, outputOnly: seen.length > 0 && seen.every((s) => s.channel === "final_output") }
}

/** A short run with one leak inside a tool call, made of invented values. */
export const SAMPLE_TRACE = `{
  "run_id": "support-001",
  "agent_name": "support-bot",
  "events": [
    {"channel": "user_input", "source": "user", "target": "support-bot",
     "content": "Refund order 8841 for Jordan Sample, jordan.sample@example.com."},
    {"channel": "tool_call", "source": "support-bot", "target": "crm.lookup",
     "content": {"email": "jordan.sample@example.com", "note": "card ending 4242, phone +1 415 555 0134"}},
    {"channel": "log", "source": "support-bot", "target": "app.log",
     "content": "refund requested by jordan.sample@example.com"},
    {"channel": "final_output", "source": "support-bot", "target": "user",
     "content": "Your refund for order 8841 is on its way."}
  ]
}`

export interface CaptureWay {
  id: string
  title: string
  lead: string
  language: string
  code: string
}

/** Three ways to obtain a recording, shortest first. */
export const CAPTURE_WAYS: CaptureWay[] = [
  {
    id: "sdk",
    title: "Record it from Python",
    lead: "Attach a callback to your LangChain or LangGraph agent and save the captured events locally.",
    language: "python",
    code: `import json
import agentleak

with agentleak.watch("my-agent") as run:
    # LangChain or LangGraph:
    chain.invoke(inputs, config={"callbacks": [run.callback]})

# Then upload run.json on this page.
with open("run.json", "w") as f:
    json.dump(run.trace.to_dict(), f)`,
  },
  {
    id: "existing",
    title: "Use what you already log",
    lead: "Upload the file as it is. The format is recognised; no conversion is needed.",
    language: "text",
    code: FORMATS.filter((f) => !f.id.startsWith("agentleak_"))
      .map((f) => `${f.label}: ${f.from}`)
      .join("\n"),
  },
  {
    id: "cli",
    title: "Score it from a terminal or CI",
    lead: "The same check, without the browser. It exits with 1 when the run leaks, which fails a pipeline.",
    language: "bash",
    code: `pip install agentleak
agentleak selftest --trace run.json`,
  },
]
