// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { existsSync } from "node:fs";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, expect, it, vi } from "vitest";
import { analyze, assertNoLeak, Run } from "../src/index.js";

const run = new Run({ runId: "example" });
run.record("final_output", "Done");
const clean = {
  report: "agentleak", version: 2, run_id: "example", event_count: 1, verdict: "Pass",
  privacy_score: 100, risk_index: 0, blocked: false, degraded: false,
  summary: { total_findings: 0 }, channel_risks: [], findings: [],
  detection: { tiers: ["regex"] }, privacy_policy: { passed: true },
};

afterEach(() => { vi.unstubAllGlobals(); });

it("sends only a trace and redaction flag to the explicit server with a key header", async () => {
  const request = vi.fn().mockResolvedValue(Response.json(clean));
  vi.stubGlobal("fetch", request);
  const apiKey = ["ak", "synthetic"].join("_");
  const report = await run.analyze({ baseUrl: "https://example.test/", apiKey });
  expect(request).toHaveBeenCalledWith("https://example.test/api/analyze", expect.objectContaining({
    method: "POST", redirect: "error",
    headers: { "Content-Type": "application/json", "X-AgentLeak-Key": apiKey },
    body: JSON.stringify({ trace: run.trace, redact: true }),
  }));
  assertNoLeak(report);
  expect(() => assertNoLeak({ ...report, event_count: 0 })).toThrow("no events");
  expect(() => assertNoLeak({ ...report, degraded: true })).toThrow("degraded");
  expect(() => assertNoLeak({ ...report, blocked: true })).toThrow("blocked=true");
  expect(() => assertNoLeak({ ...report, risk_index: 0.001 })).toThrow("RI");
  expect(() => assertNoLeak({ ...report, findings: [{ redacted_value: "sensitive" } as never] }))
    .toThrow(/^AgentLeak: 1 finding\(s\), RI 0, blocked=false$/);
});

it("rejects malformed responses and HTTP errors without echoing server data", async () => {
  const request = vi.fn()
    .mockResolvedValueOnce(new Response("private", { status: 401 }))
    .mockResolvedValueOnce(new Response("private"))
    .mockResolvedValueOnce(Response.json({ ...clean, run_id: "wrong" }))
    .mockResolvedValueOnce(Response.json({ ...clean, risk_index: -1 }))
    .mockRejectedValueOnce(new Error("private"));
  vi.stubGlobal("fetch", request);
  for (const message of ["HTTP 401", "Invalid", "Invalid", "Invalid", "request failed"]) {
    await expect(analyze(run.trace, { baseUrl: "http://localhost" })).rejects.toThrow(message);
  }
  expect(request).toHaveBeenCalledTimes(5);
});

it("rejects partial or unredacted reports", async () => {
  const request = vi.fn()
    .mockResolvedValueOnce(Response.json({ ...clean, event_count: 0 }))
    .mockResolvedValueOnce(Response.json({
      ...clean, summary: { total_findings: 1 }, findings: [{ matched_value: "private" }],
    }));
  vi.stubGlobal("fetch", request);
  const options = { baseUrl: "http://localhost" };
  await expect(run.analyze(options)).rejects.toThrow("count mismatch");
  await expect(run.analyze(options)).rejects.toThrow("Invalid");
});

it.each([0, 1, 2])("handles CLI exit %i and removes private temporary data", async code => {
  const dir = await mkdtemp(join(tmpdir(), "fake-"));
  const marker = join(dir, "location");
  const data = { ...clean, blocked: code === 1 };
  const script = `
    const fs = require("node:fs"), path = require("node:path");
    const args = process.argv.slice(1);
    if (args[0] !== "run" || args[4] !== "json") process.exit(3);
    const src = args[args.indexOf("--trace") + 1];
    fs.writeFileSync(${JSON.stringify(marker)}, path.dirname(src));
    const out = args[args.indexOf("--output") + 1];
    const trace = JSON.parse(fs.readFileSync(src, "utf8"));
    fs.mkdirSync(out);
    fs.writeFileSync(path.join(out, trace.run_id + ".json"), JSON.stringify(${JSON.stringify(data)}));
    process.exit(${code});
  `;
  try {
    const report = run.analyze({ cli: [process.execPath, "-e", script] });
    if (code === 2) await expect(report).rejects.toThrow("CLI failed");
    else expect((await report).blocked).toBe(code === 1);
    expect(existsSync(await readFile(marker, "utf8"))).toBe(false);
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

it("prevents the CLI from using a run id as a path", async () => {
  await expect(new Run({ runId: "../x" }).analyze()).rejects.toThrow("filename");
});
