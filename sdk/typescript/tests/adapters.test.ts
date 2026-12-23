// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { expect, it, vi } from "vitest";
import { mastraStep, recordLangGraph, recordOpenAIAgents, watch, wrapVercelAI } from "../src/index.js";

const tool = { toolCallId: "a", toolName: "lookup" };
const input = { id: "demo" };
const output = { email: "demo@example.test" };
const step = { toolCalls: [{ ...tool, input }], toolResults: [{ ...tool, output }] };
type Options = { onStepEnd?: (event: typeof step) => Promise<void> | void };

it("wraps generateText, preserves the user hook and records every step", async () => {
  const hook = vi.fn(async () => {});
  const generateText = wrapVercelAI(async (opts: Options) => {
    await opts.onStepEnd?.(step);
    await opts.onStepEnd?.({ toolCalls: [{ ...tool, input }], toolResults: [] });
    return { text: "Done" };
  });
  const run = await watch(async () => {
    expect(await generateText({ onStepEnd: hook })).toEqual({ text: "Done" });
  });
  expect(hook).toHaveBeenCalledTimes(2);
  expect(run.trace.events.map(e => e.channel)).toEqual(["tool_call", "tool_response", "tool_call"]);
  expect(run.trace.events[0]).toMatchObject({ target: "lookup", content: input });
  expect(run.trace.events[1]).toMatchObject({ source: "lookup", content: output });
});

it("passes through streamText synchronously and records on consumption", async () => {
  const streamText = wrapVercelAI((opts: Options) => ({
    async *textStream() {
      await opts.onStepEnd?.(step);
      yield "Done";
    },
  }));
  const run = await watch(async () => {
    const { textStream } = streamText({});
    for await (const chunk of textStream()) expect(chunk).toBe("Done");
  });
  expect(run.trace.events.map(e => e.content)).toEqual([input, output]);
  const passThrough = wrapVercelAI((opts: Options) => opts);
  const opts = {};
  expect(passThrough(opts)).toBe(opts);
});

it("extracts Mastra payloads without copying provider metadata", async () => {
  const call = { ...tool, args: input, providerMetadata: { ignored: true } };
  const run = await watch(() => mastraStep({
    toolCalls: [{ payload: call }],
    toolResults: [{ payload: { ...tool, result: 42 } }],
  }));
  expect(run.trace.events.map(e => e.content)).toEqual([input, "42"]);
  expect(run.trace.events.map(e => e.metadata.tool_call_id)).toEqual(["a", "a"]);
});

it("resolves LangGraph tool names by id for out-of-order responses", async () => {
  const run = await watch(() => recordLangGraph({ messages: [
    { type: "human", content: "question" },
    { type: "ai", content: "routing", tool_calls: [
      { id: "a", name: "lookup", args: input }, { id: "b", name: "search", args: {} },
    ] },
    { type: "tool", tool_call_id: "b", content: "other" },
    { type: "tool", tool_call_id: "a", content: output },
    { type: "ai", name: "helper", content: "Done" },
  ] }));
  const events = run.trace.events;
  expect(events.map(e => e.channel)).toEqual([
    "user_input", "inter_agent_message", "tool_call", "tool_call",
    "tool_response", "tool_response", "final_output",
  ]);
  expect(events.slice(4).map(e => e.source)).toEqual(["search", "lookup", "helper"]);
});

it("captures OpenAI function calls, results, handoffs and one final answer", async () => {
  const agent = { name: "triage" };
  const targetAgent = { name: "support" };
  const rawItem = { callId: "t", name: "lookup", arguments: JSON.stringify(input) };
  const run = await watch(() => recordOpenAIAgents({
    input: "question", finalOutput: "Done", newItems: [
      { type: "tool_call_item", agent, rawItem },
      { type: "tool_call_output_item", agent, rawItem: { ...rawItem, output } },
      { type: "handoff_call_item", agent, rawItem: { name: "transfer", arguments: "route" } },
      { type: "handoff_output_item", sourceAgent: agent, targetAgent, rawItem: { output: "ok" } },
      { type: "message_output_item", agent: targetAgent, rawItem: { content: [{ text: "Done" }] } },
    ],
  }));
  expect(run.trace.events.map(e => e.channel)).toEqual([
    "user_input", "tool_call", "tool_response", "inter_agent_message", "inter_agent_message", "final_output",
  ]);
  expect(run.trace.events.map(e => e.content)).toEqual(["question", input, output, "route", "ok", "Done"]);
  expect(run.trace.events[4]).toMatchObject({ source: "triage", target: "support" });
  expect(run.trace.events[5]?.source).toBe("support");
});
