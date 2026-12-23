<!-- SPDX-FileCopyrightText: 2026 AgentLeak contributors -->
<!-- SPDX-License-Identifier: MIT -->
# @agentleak/sdk

Capture a Node.js agent run, check it with AgentLeak, or export a trace for CI.
The SDK requires Node 18 or newer, supports ESM and CommonJS, and has no
runtime dependencies. Detection and scoring run in the Python engine.

## Run from a checkout

From the AgentLeak repository root, install the engine in your Python
environment and build the local SDK.

```sh
python -m pip install -e .
cd sdk/typescript
npm ci
npm run build
```

Save this example as `demo.mjs` in `sdk/typescript` and run `node demo.mjs`.
In another project, install the built package with
`npm install /path/to/agentleak/sdk/typescript`.

```js
import { watch, record, assertNoLeak } from "@agentleak/sdk";

const run = await watch(async () => {
  record("user_input", "Summarize my ticket", { source: "user" });
  record("tool_call", { ticket: "demo" }, { target: "lookup" });
  record("tool_response", { email: "demo@example.test" }, { source: "lookup" });
  record("final_output", "Your ticket is open.", { target: "user" });
}, { agentName: "support" });

const report = await run.analyze();
console.log(report.verdict, report.risk_index, report.detection.tiers);
assertNoLeak(report);
```

For CommonJS, use `const { watch, record } = require("@agentleak/sdk")`
inside your program. Await asynchronous work inside the callback. Separate
callbacks keep separate traces, even when run with `Promise.all`.

## Choose how to analyze

- `await run.analyze()` runs the installed `agentleak` executable. It writes a
  raw trace and a redacted report in a private temporary directory and removes
  the directory when finished.
- `await run.analyze({ cli: ["uvx", "agentleak"] })` or
  `await run.analyze({ cli: ["pipx", "run", "agentleak"] })` uses a launcher
  that may download the Python package. Supply trusted commands only.
- `await run.analyze({ baseUrl, apiKey })` sends the raw trace to
  `POST /api/analyze` on the server you choose. Use HTTPS for remote servers.
  The optional project key goes in the `X-AgentLeak-Key` header.
- `await run.writeTrace("run.json")` creates a new file with the raw trace,
  without invoking Python. Keep it private and delete it after analysis.

The module also exports `analyze(run.trace, options)`. A blocked run returns
a report. Transport and parsing errors reject the promise. In Vitest or Jest,
call `assertNoLeak(report)` inside a test to fail on any finding, positive RI,
policy failure, blocked run, degraded detection or empty trace.

## Frameworks

Use `wrapVercelAI(generateText)` or `wrapVercelAI(streamText)` for Vercel AI SDK
tool calls and results. Use `mastraStep` as Mastra's `onStepFinish` hook,
`recordLangGraph(state)` for a completed LangGraph.js message history and
`recordOpenAIAgents(result)` for an OpenAI Agents JS run. See the
[TypeScript guide](../../docs/typescript.md)
for coverage and version pins.

MIT license. Use synthetic data in examples and tests.
