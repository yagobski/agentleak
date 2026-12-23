// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { execFile } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { parseReport, type Report } from "./report.js";
import type { Trace } from "./trace.js";

export type AnalyzeOptions = (
  | { cli?: readonly [string, ...string[]]; baseUrl?: never; apiKey?: never }
  | { baseUrl: string; apiKey?: string; cli?: never }
) & { timeoutMs?: number };

async function local(
  trace: Trace,
  [command, ...prefix]: readonly [string, ...string[]],
  timeout: number,
): Promise<Report> {
  // The Python reporter uses run_id as the report basename.
  if (!/^[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,199}$/.test(trace.run_id)) {
    throw new Error("Invalid CLI report filename. Use a short alphanumeric run ID.");
  }
  // Serialize before the first await so later records cannot change this analysis.
  const { run_id: runId } = trace;
  const input = JSON.stringify(trace);
  const dir = await mkdtemp(join(tmpdir(), "agentleak-"));
  try {
    const path = join(dir, "input.json");
    const out = join(dir, "reports");
    await writeFile(path, input, { mode: 0o600, flag: "wx" });
    const args = [...prefix, "run", "--trace", path, "--format", "json", "--output", out, "--quiet"];
    const code = await new Promise<number>((resolve, reject) => {
      execFile(command, args, { timeout }, (error) => {
        if (!error) return resolve(0);
        // A blocked run exits 1 with a valid report. Other errors can exit 1 too.
        if (error.code === 1 && !error.killed) return resolve(1);
        reject(new Error("AgentLeak CLI failed. Check installation, input and timeout."));
      });
    });
    const raw = await readFile(join(out, runId + ".json"), "utf8");
    const report = parseReport(raw, runId);
    if (code === 1 && !report.blocked) {
      throw new Error("AgentLeak CLI failed without a blocked report");
    }
    return report;
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
}

export async function analyze(trace: Trace, options: AnalyzeOptions = {}): Promise<Report> {
  const timeout = options.timeoutMs ?? 30_000;
  const { run_id: runId, events: { length: count } } = trace;
  let report: Report;
  if (options.baseUrl === undefined) {
    report = await local(trace, options.cli ?? ["agentleak"], timeout);
  } else {
    const raw = await request(trace, options.baseUrl, options.apiKey, timeout);
    report = parseReport(raw, runId);
  }
  if (report.event_count !== count) throw new Error("AgentLeak report event count mismatch");
  return report;
}

async function request(
  trace: Trace, baseUrl: string, apiKey: string | undefined, timeout: number,
): Promise<string> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (apiKey !== undefined) headers["X-AgentLeak-Key"] = apiKey;
  let response: Response;
  try {
    response = await fetch(baseUrl.replace(/\/+$/, "") + "/api/analyze", {
      method: "POST", headers, redirect: "error", signal: AbortSignal.timeout(timeout),
      body: JSON.stringify({ trace, redact: true }),
    });
  } catch {
    throw new Error("AgentLeak request failed. Check server address and timeout.");
  }
  if (!response.ok) throw new Error(`AgentLeak HTTP ${response.status}`);
  return response.text();
}
