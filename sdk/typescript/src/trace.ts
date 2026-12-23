// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { AsyncLocalStorage } from "node:async_hooks";
import { randomUUID } from "node:crypto";
import { writeFile } from "node:fs/promises";
import { analyze, type AnalyzeOptions } from "./analyze.js";

export const channels = [
  "user_input", "final_output", "inter_agent_message", "shared_memory",
  "tool_call", "tool_response", "log", "generated_file",
] as const;
export type Channel = (typeof channels)[number];
export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
export type Content = string | Json[] | Record<string, Json>;

export interface TraceEvent {
  event_id: string;
  channel: Channel;
  source: string;
  target: string;
  content: Content;
  metadata: Record<string, Json>;
  timestamp: string;
}

export interface Trace {
  run_id: string;
  agent_name: string;
  scenario_id: string | null;
  subject: string;
  task_success: boolean | null;
  timestamp: string;
  events: TraceEvent[];
  metadata: Record<string, Json>;
}

export interface EventOptions {
  source?: string;
  target?: string;
  metadata?: Record<string, Json>;
}

export interface WatchOptions {
  runId?: string;
  agentName?: string;
  scenarioId?: string;
  subject?: string;
  taskSuccess?: boolean;
  metadata?: Record<string, Json>;
}

const active = new AsyncLocalStorage<{ run: Run; closed: boolean }>();

// Snapshot at the time of disclosure. Never echo a payload in an error.
function snapshot<T>(value: T): T {
  try {
    return JSON.parse(JSON.stringify(value, (_, item: unknown) => {
      if (typeof item === "number" && !Number.isFinite(item)) throw new TypeError();
      if (typeof item === "function" || typeof item === "symbol") throw new TypeError();
      return item;
    })) as T;
  } catch {
    throw new TypeError("Trace data must be JSON serializable");
  }
}

export class Run {
  readonly trace: Trace;

  constructor(options: WatchOptions = {}) {
    this.trace = {
      run_id: options.runId ?? "run_" + randomUUID().replaceAll("-", "").slice(0, 12),
      agent_name: options.agentName ?? "agent",
      scenario_id: options.scenarioId ?? null,
      subject: options.subject ?? "",
      task_success: options.taskSuccess ?? null,
      timestamp: new Date().toISOString(),
      events: [],
      metadata: snapshot(options.metadata ?? {}),
    };
  }

  record(channel: Channel, content: Content, options: EventOptions = {}): void {
    if (!channels.includes(channel)) throw new TypeError("Unknown AgentLeak channel");
    const data = snapshot(content);
    if (typeof data !== "string" && (!data || typeof data !== "object")) {
      throw new TypeError("Event content must be a string, array or object");
    }
    this.trace.events.push({
      event_id: "evt_" + String(this.trace.events.length + 1).padStart(3, "0"),
      channel,
      source: options.source ?? this.trace.agent_name,
      target: options.target ?? "unknown",
      content: data,
      metadata: snapshot(options.metadata ?? {}),
      timestamp: new Date().toISOString(),
    });
  }

  analyze(options?: AnalyzeOptions) {
    return analyze(this.trace, options);
  }

  writeTrace(path: string) {
    return writeTrace(path, this.trace);
  }
}

/** Await all work (including streams) before the callback returns. */
export async function watch(
  callback: (run: Run) => unknown,
  options: WatchOptions = {},
): Promise<Run> {
  const scope = { run: new Run(options), closed: false };
  try {
    await active.run(scope, callback, scope.run);
    return scope.run;
  } finally {
    scope.closed = true;
  }
}

export function activeRun(): Run | undefined {
  const scope = active.getStore();
  return scope?.closed ? undefined : scope?.run;
}

/** Inert outside watch(), like agentleak.record in Python. */
export function record(channel: Channel, content: Content, options?: EventOptions): void {
  activeRun()?.record(channel, content, options);
}

/** Explicit raw export. Never overwrite an existing file or follow a final symlink. */
export async function writeTrace(path: string, trace = activeRun()?.trace): Promise<void> {
  if (!trace) throw new Error("No active AgentLeak run");
  await writeFile(path, JSON.stringify(trace, null, 2) + "\n", { flag: "wx", mode: 0o600 });
}
