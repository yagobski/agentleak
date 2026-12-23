// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { activeRun, record, type Content, type Run } from "./trace.js";

// Only take the fields that cross a channel. Framework objects can also
// contain credentials, provider requests, callbacks and cyclic references.
function content(value: unknown): Content {
  if (typeof value === "object" && value !== null) return value as Content;
  return String(value ?? "");
}

interface Tool {
  toolName: string;
  toolCallId: string;
}

function toolEvent(run: Run, tool: Tool, value: unknown, response = false): void {
  const agent = run.trace.agent_name;
  run.record(response ? "tool_response" : "tool_call", content(value), {
    source: response ? tool.toolName : agent,
    target: response ? agent : tool.toolName,
    metadata: { tool_call_id: tool.toolCallId },
  });
}

interface VercelStep {
  toolCalls: readonly (Tool & { input: unknown })[];
  toolResults: readonly (Tool & { output: unknown })[];
}

type StepHook = (step: VercelStep) => void | PromiseLike<void>;

/** Wrap ai.generateText or ai.streamText, preserving generics and the stream object. */
export function wrapVercelAI<F extends (options: never) => unknown>(fn: F): F {
  return new Proxy(fn, {
    apply(target, receiver, args) {
      const run = activeRun();
      if (!run) return Reflect.apply(target, receiver, args);
      const options: { onStepEnd?: StepHook; onStepFinish?: StepHook } = args[0];
      const original = options.onStepEnd ?? options.onStepFinish;
      const onStepEnd: StepHook = (step) => {
        for (const call of step.toolCalls) toolEvent(run, call, call.input);
        for (const result of step.toolResults) toolEvent(run, result, result.output, true);
        return original?.(step);
      };
      return Reflect.apply(target, receiver, [{ ...options, onStepEnd }, ...args.slice(1)]);
    },
  });
}

/** Pass as onStepFinish to Mastra Agent.generate or Agent.stream. */
export function mastraStep(step: {
  toolCalls: readonly { payload: Tool & { args?: unknown } }[];
  toolResults: readonly { payload: Tool & { result: unknown } }[];
}): void {
  const run = activeRun();
  if (!run) return;
  for (const { payload } of step.toolCalls) toolEvent(run, payload, payload.args);
  for (const { payload } of step.toolResults) toolEvent(run, payload, payload.result, true);
}

interface GraphMessage {
  type: string;
  content: unknown;
  name?: string | undefined;
  tool_calls?: readonly { name: string; args: unknown; id?: string | undefined }[] | undefined;
  tool_call_id?: string | undefined;
}

/** Ingest one completed LangGraph MessagesState, in message order. */
export function recordLangGraph(state: { messages: readonly GraphMessage[] }): void {
  const run = activeRun();
  if (!run) return;
  const agent = run.trace.agent_name;
  const tools = new Map<string, string>();
  for (const message of state.messages) {
    if (message.type === "human" || message.type === "system") {
      record("user_input", content(message.content), { source: message.type, target: agent });
    } else if (message.type === "tool") {
      const id = message.tool_call_id ?? "";
      const name = message.name ?? tools.get(id) ?? "tool";
      toolEvent(run, { toolName: name, toolCallId: id }, message.content, true);
    } else if (message.type === "ai") {
      const source = message.name ?? agent;
      if (message.content && (!Array.isArray(message.content) || message.content.length)) {
        const final = message === state.messages.at(-1) && !message.tool_calls?.length;
        record(final ? "final_output" : "inter_agent_message", content(message.content), {
          source, target: final ? "user" : agent,
        });
      }
      for (const call of message.tool_calls ?? []) {
        if (call.id) tools.set(call.id, call.name);
        record("tool_call", content(call.args), {
          source, target: call.name, metadata: { tool_call_id: call.id ?? "" },
        });
      }
    }
  }
}

interface RunItem {
  type: string;
  rawItem?: unknown;
  agent?: { name: string };
  sourceAgent?: { name: string };
  targetAgent?: { name: string };
  output?: unknown;
}

function argumentsContent(args: unknown): Content {
  if (typeof args === "string") {
    try {
      return content(JSON.parse(args));
    } catch {
      // Preserve malformed tool arguments as text.
    }
  }
  return content(args);
}

/** Ingest OpenAI Agents JS RunResult.newItems, avoiding history replay. */
export function recordOpenAIAgents(result: {
  input?: unknown;
  newItems: readonly RunItem[];
  finalOutput?: unknown;
}): void {
  const run = activeRun();
  if (!run) return;
  let agent = run.trace.agent_name;
  if (typeof result.input === "string") {
    record("user_input", result.input, { source: "user", target: agent });
  }
  const lastMessage = [...result.newItems].reverse().find(i => i.type === "message_output_item");
  for (const item of result.newItems) {
    const raw = item.rawItem as {
      name?: string; callId?: string; arguments?: unknown; output?: unknown;
      content?: readonly { text?: string; refusal?: string }[];
    } | undefined;
    if (!raw) continue;
    const source = item.agent?.name ?? agent;
    const metadata = { tool_call_id: raw.callId ?? "" };
    const tool = raw.name ?? "tool";
    switch (item.type) {
      case "tool_call_item":
        record("tool_call", argumentsContent(raw.arguments), { source, target: tool, metadata });
        break;
      case "tool_call_output_item":
        record("tool_response", content(raw.output ?? item.output), { source: tool, target: source, metadata });
        break;
      case "handoff_call_item":
        record("inter_agent_message", argumentsContent(raw.arguments), {
          source, target: tool, metadata: { ...metadata, handoff: true },
        });
        break;
      case "handoff_output_item":
        agent = item.targetAgent?.name ?? tool;
        record("inter_agent_message", content(raw.output), {
          source: item.sourceAgent?.name ?? source, target: agent, metadata: { ...metadata, handoff: true },
        });
        break;
      case "message_output_item": {
        const final = item === lastMessage && result.finalOutput !== undefined;
        const text = raw.content?.map(p => p.text ?? p.refusal ?? "").join("\n");
        if (text) record(final ? "final_output" : "inter_agent_message", text, {
          source, target: final ? "user" : agent,
        });
        break;
      }
    }
  }
  if (!lastMessage && result.finalOutput !== undefined) {
    record("final_output", content(result.finalOutput), { source: agent, target: "user" });
  }
}
