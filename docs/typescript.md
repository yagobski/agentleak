<!-- SPDX-FileCopyrightText: 2026 AgentLeak contributors -->
<!-- SPDX-License-Identifier: MIT -->
# AgentLeak from Node.js

The [TypeScript SDK](../sdk/typescript/README.md) records traces in JavaScript
or TypeScript. It runs on Node 18 or newer. The engine, detectors, and scoring
formula come from Python. Build the SDK from the repository root.

```sh
python -m pip install -e .
cd sdk/typescript
npm ci
npm run build
```

For another Node project, use `npm install /path/to/agentleak/sdk/typescript`
after the build. No framework package is required for manual capture.

## Test an agent

```ts
import { test } from "vitest";
import { watch, record, assertNoLeak } from "@agentleak/sdk";

test("keep the contact address out of the reply", async () => {
  const run = await watch(async () => {
    record("tool_response", { email: "demo@example.test" }, { source: "lookup" });
    record("final_output", "Ticket updated", { target: "user" });
  }, { agentName: "support", runId: "support_test" });

  assertNoLeak(await run.analyze());
});
```

The same assertion works in Jest. It throws on any finding, a positive RI, a
blocked or failed policy decision, degraded detection or an empty trace.
A passing test only covers the events you recorded and the enabled detectors.

`watch(callback, options)` returns a promise for a run. Analysis is explicit
so capture also works without Python. The callback receives the run and can
call `run.record` directly. Module-level `record` uses Node's
`AsyncLocalStorage` and does nothing outside the active callback. Await every
operation, including stream consumption. Concurrent and nested callbacks have
separate traces. Agent exceptions propagate to the caller.

`run.trace` follows the [trace schema](schemas.md) from AgentLeak 0.31.0
(schema version `2026.07`). The run options are `agentName`, `runId`,
`scenarioId`, `subject`, `taskSuccess` and `metadata`. Use opaque identifiers.
Only put JSON data in events. Source and target labels can appear in reports.

| Channels | Meaning |
| --- | --- |
| `user_input`, `tool_response` | Inputs to the agent that establish the observed vault |
| `tool_call`, `inter_agent_message`, `shared_memory` | Arguments, handoffs and shared writes |
| `log`, `generated_file`, `final_output` | Logged, written or returned data |

## Local CLI and server

`await run.analyze()` uses the executable on PATH. Pass a trusted argument
array for a launcher. These launchers may download packages on first use.
Replace `X.Y.Z` with the version you tested with.

```ts
const viaUv = await run.analyze({ cli: ["uvx", "agentleak@X.Y.Z"] });
const viaPipx = await run.analyze({
  cli: ["pipx", "run", "--spec", "agentleak==X.Y.Z", "agentleak"],
});
```

The CLI writes a raw trace and JSON report in a private temporary directory,
removed on completion or error. Use a short run ID made of letters, digits,
underscores, periods and hyphens. Avoid a leading period. The CLI uses it as a
filename. Exit code 1 with a valid blocked report is an analysis result.

To opt into server analysis, pass a trusted base URL. For a local server built
from this checkout use `python -m pip install -e ".[gui]"` at the repository
root, then `agentleak serve --local`. Local mode needs no key.

```ts
import { analyze } from "@agentleak/sdk";

const report = await analyze(run.trace, { baseUrl: "http://127.0.0.1:8000" });
const key = process.env.AGENTLEAK_KEY;
const url = process.env.AGENTLEAK_SERVER;
if (url && key) {
  const remote = await analyze(run.trace, { baseUrl: url, apiKey: key });
  console.log(remote.verdict, remote.risk_index, remote.detection.tiers);
}
```

The SDK posts the raw trace to `/api/analyze` and refuses redirects. Use HTTPS
off the local machine. The project key travels in `X-AgentLeak-Key`.
This checkout accepts keys for stateless, redacted trace analysis with default
detectors. It meters the request without saving a project run. Older servers
may require a session and return HTTP 401. Both transports accept `timeoutMs`
(default 30000). Failed requests and invalid reports reject the promise.

## Export for the Python Action

Call `await run.writeTrace("run.json")` after capture or
`await writeTrace("run.json")` inside the callback. The file contains raw
values. The SDK creates it with owner-only permissions on POSIX and refuses
to overwrite an existing file. Use synthetic inputs, keep traces out of
source control and remove them after the gate. No CLI or server is needed
in the capture step.

In an AgentLeak checkout with a built SDK, a capture script at the repository
root can import `./sdk/typescript/dist/index.js`. The following steps assume
that script writes `run.json` in the workspace. Replace `X.Y.Z` with the version
you tested with. See the [CI guide](ci-gate.md).

```yaml
- run: node capture.mjs
- uses: ./
  with:
    trace: run.json
    version: "X.Y.Z"
    fail-under: "100"
- if: always()
  run: rm -f run.json
```

The Action gates on its configured score threshold. Use `assertNoLeak` for
a strict finding check.

## Framework hooks

Use these examples inside `watch`. The adapters read selected public fields
from the versions below. The SDK includes no upstream implementation code.
Record any other channels yourself, including writes to files and logs.

### Vercel AI SDK

Checked [Vercel AI SDK tool calls](https://ai-sdk.dev/docs/ai-sdk-core/tools-and-tool-calling)
and [ai 7.1.18](https://www.npmjs.com/package/ai/v/7.1.18) (Vercel, Apache-2.0).
The wrapper uses `onStepEnd` to capture tool inputs and outputs across steps.
It preserves the original callback and returns the original stream.

```ts
import { generateText, streamText } from "ai";
import { record, watch, wrapVercelAI } from "@agentleak/sdk";

const generate = wrapVercelAI(generateText);
const stream = wrapVercelAI(streamText);
const run = await watch(async () => {
  record("user_input", prompt);
  const result = await generate({ model, tools, prompt });
  record("final_output", result.text);
});
```

For streaming, replace the generation call and final record with
`const result = stream({ model, tools, prompt })` and
`record("final_output", await result.text)`. Only completed steps reach the hook.

### Mastra

Checked [Agent.generate](https://mastra.ai/reference/agents/generate) and the
stream types in [@mastra/core 1.91.0](https://www.npmjs.com/package/@mastra/core/v/1.91.0)
(Kepler Software, Apache-2.0 for the public stream types).

```ts
import { mastraStep, record } from "@agentleak/sdk";

record("user_input", prompt);
const result = await agent.generate(prompt, { onStepFinish: mastraStep });
record("final_output", result.text);
```

The hook reads each tool chunk's payload. It also works with `agent.stream`.
Consume the stream inside the callback.

### LangGraph.js

Checked the [LangGraph state API](https://docs.langchain.com/oss/javascript/langgraph/streaming)
and message types in [@langchain/langgraph 1.8.2](https://www.npmjs.com/package/@langchain/langgraph/v/1.8.2)
and [@langchain/core 1.5.7](https://www.npmjs.com/package/@langchain/core/v/1.5.7)
(LangChain, MIT).

```ts
import { recordLangGraph } from "@agentleak/sdk";

const state = await graph.invoke(input);
recordLangGraph(state);
```

Use a completed messages state once per run. Human and system messages are
inputs. AI tool calls and tool messages are matched by call ID. Intermediate
AI text is an agent message. A terminal AI reply is the final output.

### OpenAI Agents JS

Checked the [run result API](https://openai.github.io/openai-agents-js/guides/results/)
in [@openai/agents 0.25.0](https://www.npmjs.com/package/@openai/agents/v/0.25.0)
and [@openai/agents-core 0.25.0](https://www.npmjs.com/package/@openai/agents-core/v/0.25.0)
(OpenAI, MIT).

```ts
import { run } from "@openai/agents";
import { recordOpenAIAgents } from "@agentleak/sdk";

const result = await run(agent, prompt);
recordOpenAIAgents(result);
```

The adapter reads a string input and `newItems` for function calls, results,
handoffs and assistant text. Record structured user inputs separately.
For a streamed run, wait for completion first.

## Replay the contract

From the repository root with Python test dependencies installed, run

```sh
(cd sdk/typescript && npm ci && npm run build && npx tsc --noEmit && npm test)
python -m pytest tests/test_typescript_contract.py tests/test_analyze_key.py
```

The TypeScript test checks its export against the committed fixture.
After an intentional schema change, regenerate it with
`(cd sdk/typescript && UPDATE_TRACE=1 npm test)` and rerun the Python test.
