// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { copyFile, mkdtemp, readFile, rm, stat } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setImmediate } from "node:timers/promises";
import { afterEach, expect, it, vi } from "vitest";
import { activeRun, record, watch, writeTrace } from "../src/index.js";

afterEach(() => { vi.useRealTimers(); });

it("isolates interleaved Promise.all runs and snapshots mutable input", async () => {
  const runs = await Promise.all(["a", "b", "c"].map((name) => watch(async (run) => {
    const content = { name };
    record("user_input", content);
    content.name = "changed";
    await setImmediate();
    expect(activeRun()).toBe(run);
    record("tool_call", name);
    await Promise.resolve();
    run.record("final_output", name);
  }, { agentName: name })));
  expect(new Set(runs.map((run) => run.trace.run_id)).size).toBe(3);
  for (const { trace } of runs) {
    const name = trace.agent_name;
    expect(trace.events.map(e => e.content)).toEqual([{ name }, name, name]);
  }
});

it("restores nested runs on failure and closes inherited async contexts", async () => {
  let late!: Promise<void>;
  const run = await watch(async () => {
    await expect(watch(() => {
      record("log", "inner");
      throw new Error("agent error");
    })).rejects.toThrow("agent error");
    record("log", "outer");
    late = setImmediate().then(() => record("log", "late"));
  });
  await late;
  record("log", "outside");
  expect(activeRun()).toBeUndefined();
  expect(run.trace.events.map(e => e.content)).toEqual(["outer"]);
  await expect(writeTrace("unused")).rejects.toThrow("No active");
});

it("rejects invalid channels and non-JSON content from JavaScript", async () => {
  await watch(() => {
    // @ts-expect-error invalid channel
    expect(() => record("stdout", "")).toThrow("channel");
    // @ts-expect-error top-level scalar
    expect(() => record("log", 4)).toThrow("content");
    expect(() => record("log", [NaN])).toThrow("serializable");
  });
});

it("exports the eight-channel Python contract fixture without a CLI", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-01T12:00:00Z"));
  const dir = await mkdtemp(join(tmpdir(), "contract-"));
  const path = join(dir, "run.json");
  const fixture = new URL("../../../tests/fixtures/typescript_trace.json", import.meta.url);
  try {
    const run = await watch(async () => {
      record("user_input", "Summarize the ticket", { source: "user", target: "support" });
      record("tool_call", { ticket: "demo" }, { target: "lookup" });
      record("tool_response", { email: "demo@example.test" }, { source: "lookup", target: "support" });
      record("shared_memory", ["demo"], { target: "cache" });
      record("inter_agent_message", { email: "demo@example.test" }, {
        target: "billing", metadata: { handoff: true },
      });
      record("log", "ticket routed");
      record("generated_file", "Ticket summary", { target: "summary.txt" });
      record("final_output", "Done", { target: "user" });
      await writeTrace(path);
    }, {
      runId: "ts_contract", agentName: "support", subject: "synthetic", scenarioId: "demo",
      taskSuccess: true, metadata: { sdk: "typescript" },
    });
    expect((await stat(path)).mode & 0o777).toBe(0o600);
    await expect(run.writeTrace(path)).rejects.toMatchObject({ code: "EEXIST" });
    if (process.env.UPDATE_TRACE === "1") await copyFile(path, fixture);
    expect(await readFile(path, "utf8")).toEqual(await readFile(fixture, "utf8"));
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});
