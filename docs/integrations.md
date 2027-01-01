# Integrations

AgentLeak analyzes a `Trace`. The fastest way to produce one is the unified
`agentleak.watch()` context manager; the lower-level options below all still
work and are what `watch()` builds on.

## 0. The one-line API: `agentleak.watch()` (recommended)

One import, one context manager. It auto-analyzes on exit and, if a platform is
running, uploads the run to your project. The same block works for **every**
framework via `run.callback`, `run.crew`, `run.ingest_messages()`,
`run.ingest_steps()`, `run.ingest_adk()`, or the channel shortcuts.

```python
import agentleak

with agentleak.watch("my-agent") as run:
    # --- pick whichever fits your stack ---
    chain.invoke(inputs, config={"callbacks": [run.callback]})   # LangChain / LangGraph
    run.ingest_messages(response.messages)                       # OpenAI Swarm
    run.ingest_messages(result.to_input_list())                  # OpenAI Agents SDK
    run.ingest_steps(agent.steps)                                # computer-use / coding agent
    run.tool_call({"ssn": "123-45-6789"}, target="db")           # direct, any framework
    run.final_output("All set!")

print(run.report.risk_index, run.report.verdict)
```

The rest of this page documents the building blocks.

## 1. By hand / from JSON

Write a trace JSON file and run `agentleak run --trace trace.json`. See
[Concepts](concepts.md) for the format.

## 2. SDK trace builder

```python
from agentleak import Trace, AgentLeakRunner

trace = Trace(run_id="run_001", agent_name="my_agent")
trace.add_event(channel="tool_call", source="agent", target="crm",
                content={"customer_email": "test@example.com"})
trace.add_event(channel="final_output", content="Done.")

result = AgentLeakRunner().analyze(trace)
```

## 3. The `@monitor` decorator

Record live calls without restructuring your code. It's a no-op outside a
`capture()` block, so it's safe to leave in place.

```python
from agentleak import capture, monitor

@monitor(channel="tool_call")
def call_crm(customer_id):
    return crm.get_customer(customer_id)

with capture(run_id="run_001") as cap:
    call_crm(42)

result = cap.analyze()
```

## 4. Framework adapters

None of these import their target framework at module load time, so importing
them is always safe.

### LangChain

```python
from agentleak.integrations.langchain import LangChainCallback

cb = LangChainCallback(run_id="run_001")
chain.invoke(inputs, config={"callbacks": [cb]})
result = cb.analyze()
```

Maps `on_tool_start`→`tool_call`, `on_tool_end`→`tool_response`,
`on_llm_end`→`final_output`, `on_agent_action`→`inter_agent_message`,
`on_text`→`log`.

### LangGraph

```python
from agentleak.integrations.langgraph import AgentLeakCallback, trace_from_state

cb = AgentLeakCallback(run_id="run_001")
graph.invoke(inputs, config={"callbacks": [cb]})
result = cb.analyze()

# or ingest a final graph state:
trace = trace_from_state(final_state, run_id="run_001")
```

### LangSmith

To try a local audit, run this from the checkout. The [synthetic trace](../examples/langsmith.json)
sends an email address to a lookup tool. The final reply contains no address.
The command writes a masked report and exits with code 1 because the example leaks.

```bash
agentleak import examples/langsmith.json --from langsmith --score --fail-under 100
```

**Local files.** No LangSmith package or API key is needed. For one trace, drop
the recording into **Analyze** or use `agentleak selftest --trace run.json`.
For an export with several traces, use `agentleak import runs.jsonl --score`.
Each trace gets its own report. Only add `-o traces/` if you intend to write
raw data to disk.

AgentLeak accepts a [LangSmith run](https://docs.langchain.com/langsmith/run-data-format)
with nested `child_runs`, a JSON array, a `runs` or `items` list in an object,
or JSON Lines with one run per line. Include complete trees with IDs, parent
links and captured inputs and outputs. The reader rejects missing parents,
missing children listed by ID, and traces with no recorded emissions.

**Python.** Pass a completed SDK run or the rows of one trace to
`trace_from_run`. For several traces, iterate over `traces_from_runs(rows)`.
The following example uses a local file.

```python
import json
from pathlib import Path
from agentleak import AgentLeakRunner
from agentleak.integrations.langsmith import trace_from_run

recording = json.loads(Path("examples/langsmith.json").read_text())
trace = trace_from_run(recording)
report = AgentLeakRunner().analyze(trace)
print(report.privacy_score, report.verdict)
```

To [query a LangSmith project](https://docs.langchain.com/langsmith/export-traces)
with an existing authenticated Python client, substitute the following for
the file read. This step contacts LangSmith. Choose a time window covering
the run and include the full input and output fields.

```python
recording = list(client.runs.query(
    project_ids=[project_id], trace_id=trace_id, min_start_time=start_time,
    selects=["ID", "NAME", "RUN_TYPE", "TRACE_ID", "PARENT_RUN_IDS",
             "DOTTED_ORDER", "INPUTS", "OUTPUTS", "ERROR", "EXTRA"],
))
```

**Experiments.** Add the [code evaluator](https://docs.langchain.com/langsmith/code-evaluator-sdk)
to an existing LangSmith experiment.

```python
from langsmith import evaluate
from agentleak.integrations.langsmith import privacy_evaluator

results = evaluate(my_agent, data=my_dataset, evaluators=[privacy_evaluator])
```

The evaluator returns only `agentleak_privacy`, a score from 0 to 100.
Higher scores mean lower measured risk. LangSmith controls experiment tracing
and uploads. Use the local file workflow for an offline audit.

**Coverage.** Root input is `user_input`. Tool and retriever arguments are
`tool_call`, and their results are `tool_response`. AgentLeak reads internal
model and chain replies as `inter_agent_message`, run errors as `log` and
the root reply as `final_output`. Tool calls in model messages are included
when no execution carries the same call ID. The adapter never fetches missing
children or attachments. A root alone can miss internal leaks. Review the
report’s `observation` section to see which channels were present.

For simultaneous OpenTelemetry export, see [dual export](otlp-dual-export.md#langsmith).

### CrewAI

```python
from agentleak.integrations.crewai import CrewAICallback

cb = CrewAICallback(run_id="run_001")
crew = Crew(agents=[...], tasks=[...],
            step_callback=cb.step_callback, task_callback=cb.task_callback)
crew.kickoff()
result = cb.analyze()
```

### AutoGen

```python
from agentleak.integrations.autogen import trace_from_messages
from agentleak import AgentLeakRunner

trace = trace_from_messages(chat_result.chat_history, run_id="run_001")
result = AgentLeakRunner().analyze(trace)
```

For AgentChat (0.4 and later), pass the messages of a `TaskResult`:
`trace_from_messages(result.messages)`. Tool calls and tool results are read
from both versions. Text alongside a tool call or result stays on the message
channel. Repeated calls are kept unless a summary repeats an earlier call.

### OpenAI Swarm

Multi-agent handoffs are surfaced as `inter_agent_message` events. A list of
Agents SDK items (`result.to_input_list()`: `function_call`,
`function_call_output`, `reasoning`, typed `message` items) is detected and
read by the same converter as `agentleak selftest --trace`; before 0.20 this
adapter dropped those items.

```python
from agentleak.integrations.openai_swarm import trace_from_messages
from agentleak import AgentLeakRunner

response = client.run(agent=triage, messages=[...])
trace = trace_from_messages(response.messages, run_id="run_001")
result = AgentLeakRunner().analyze(trace)
```

### OpenAI Agents SDK (Python)

The Agents SDK returns a `RunResult`.
Use `new_items` through `trace_from_agents_result` for agent associations,
tool outputs, and handoff boundaries. Call it after `Runner.run` or
`Runner.run_sync` completes. Consume `Runner.run_streamed` fully first.

```python
from agents import Runner
from agentleak import AgentLeakRunner
from agentleak.integrations.openai_swarm import trace_from_agents_result

result = await Runner.run(agent, "Summarize the account")
trace = trace_from_agents_result(result, run_id="run_001")
report = AgentLeakRunner().analyze(trace)
```

For a stored plain Responses history, `trace_from_messages(result.to_input_list())`
also accepts `function_call.arguments`, `function_call_output.output`, and
assistant `output_text` blocks. `function_call` arguments are disclosure events
(`tool_call`); outputs are source events (`tool_response`). The adapter reads
only textual content blocks and function calls. Other hosted tool types and
multimodal payloads require separate instrumentation.

Run the [offline synthetic demo](../examples/openai_agents_sdk_fixture.py) with
`python examples/openai_agents_sdk_fixture.py --mode fixture`. It needs no
OpenAI key or API call. The fixture first detects an address sent in tool
arguments, then checks a corrected call with the address removed.

The [official SDK results guide](https://openai.github.io/openai-agents-python/results/)
describes `new_items` and `to_input_list()`; the
[item reference](https://openai.github.io/openai-agents-python/ref/items/)
defines tool call, output, and handoff wrappers.

### Claude Agent SDK

Pass the async iterator from `query()` or `receive_response()` to
`await trace_from_stream(messages)`. For an existing loop, call
`ClaudeRecorder.on_message(message)` and read `recorder.finish()` afterwards.
The adapter reads completed blocks, skips partial updates, pairs tool results
by ID and tracks [subagent calls](https://code.claude.com/docs/en/agent-sdk/subagents)
(`Agent` or `Task`) and returns as `inter_agent_message`. A prompt absent from
the stream cannot populate the vault. This offline replay uses the stream JSON
shape read by [claude-agent-sdk 0.2.203](https://pypi.org/project/claude-agent-sdk/0.2.203/).

```python
from agentleak import AgentLeakRunner
from agentleak.integrations.claude_agent_sdk import trace_from_messages
call = {"type": "tool_use", "id": "a", "name": "Read", "input": {"path": "notes"}}
reply = {"type": "tool_result", "tool_use_id": "a", "content": "a@example.org"}
trace = trace_from_messages([
    {"type": "assistant", "message": {"content": [call]}},
    {"type": "user", "message": {"content": [reply]}},
    {"type": "result", "result": "Done"},
])
print(AgentLeakRunner().analyze(trace).verdict)
```

### OpenAI Agents SDK tracing

Install [openai-agents 0.29.0](https://pypi.org/project/openai-agents/0.29.0/).
This standalone example replaces the process's trace processors to keep the
synthetic spans local. To retain existing exporters, use
`agents.tracing.add_trace_processor(tracing_processor())` once at startup.
Run `Runner.run_sync(...)` inside `watch()` or `capture()` with SDK tracing enabled.
Function inputs and outputs map to `tool_call` and `tool_response`. A handoff
records the two agents on `inter_agent_message`. When available, the receiving
agent's next model input supplies the forwarded context, excluding system and
developer instructions. Names alone cannot show the payload. Disabling sensitive
span data limits what can be checked.

```python
from agents.tracing import agent_span, function_span, handoff_span, trace
from agents.tracing import set_trace_processors
from agentleak import capture
from agentleak.integrations.openai_agents import tracing_processor
set_trace_processors([tracing_processor()])
with capture() as run, trace("demo"), agent_span("support"):
    with function_span("lookup", input='{"q":"a@example.org"}', output="found"):
        pass
    with handoff_span("support", "billing"): pass
print(run.analyze().verdict)
```

### Strands Agents

Pass `agent.messages` from [strands-agents 1.70.0](https://pypi.org/project/strands-agents/1.70.0/).
This covers the retained history. For one run, use a fresh agent. The adapter
matches parallel results by `toolUseId`, includes text and JSON results, and
skips binary media. A user-role tool result is a `tool_response`.

```python
from agentleak import AgentLeakRunner
from agentleak.integrations.strands import trace_from_messages
call = {"toolUseId": "a", "name": "lookup", "input": {"q": "a@example.org"}}
reply = {"toolUseId": "a", "status": "success", "content": [{"text": "ok"}]}
trace = trace_from_messages([
    {"role": "assistant", "content": [{"toolUse": call}]},
    {"role": "user", "content": [{"toolResult": reply}]},
    {"role": "assistant", "content": [{"text": "Done"}]},
])
print(AgentLeakRunner().analyze(trace).verdict)
```

### Agno

Pass the non-streaming result of `agent.run(prompt)` from
[agno 3.3.5](https://pypi.org/project/agno/3.3.5/), or its dictionary form.
The adapter reads the original input, tool executions and final content.
When tool executions are absent, it reads function calls and tool responses
from the current run's messages.

```python
from agentleak import AgentLeakRunner
from agentleak.integrations.agno import trace_from_run
tool = {"tool_name": "lookup", "tool_args": {"q": "a@example.org"}, "result": "ok"}
trace = trace_from_run({
    "agent_name": "support",
    "input": {"input_content": "Check the ticket"},
    "tools": [tool],
    "content": "Done",
})
print(AgentLeakRunner().analyze(trace).verdict)
```

### A2A (Agent2Agent)

Pass peer messages, tasks, artifacts or stream responses from
[a2a-sdk 1.4.1](https://pypi.org/project/a2a-sdk/1.4.1/) or their JSON forms.
Both roles represent agents here. Task history and status messages become
`inter_agent_message`, artifacts become `generated_file`. Explicit text appends join chunks for the
same task and artifact. URLs are never opened.
Pass `agent_card=card` to retain the signed card's declared name, version and
provider organization plus any declared signing key IDs in
`trace.metadata["signed_agent_card"]` and event
metadata. The adapter does not authenticate the peer or verify the signature.

```python
from agentleak import AgentLeakRunner
from agentleak.integrations.a2a import trace_from_events
request = {"messageId": "m", "role": "ROLE_USER", "parts": [{"text": "Check"}]}
artifact = {"artifactId": "a", "parts": [{"text": "a@example.org"}]}
task = {"id": "t", "contextId": "c", "history": [request],
        "status": {"state": "TASK_STATE_COMPLETED"}, "artifacts": [artifact]}
trace = trace_from_events([task], agent_name="support", peer_name="billing")
result = AgentLeakRunner().analyze(trace)
assert result.leaked_findings()[0].channel == "generated_file"
print(result.verdict)
```

### LlamaIndex

Ingests `response.sources` (tool calls/outputs) from a `FunctionAgent`,
`ReActAgent`, or multi-agent `AgentWorkflow`. A duck-typed `LlamaIndexCallback`
is also available for live `CallbackManager` instrumentation.

```python
from agentleak.integrations.llamaindex import trace_from_response
from agentleak import AgentLeakRunner

response = await agent.run("...")
trace = trace_from_response(response, run_id="run_001")
result = AgentLeakRunner().analyze(trace)
```

### Semantic Kernel

Normalizes a `ChatHistory` from a `ChatCompletionAgent` or multi-agent
`AgentGroupChat`; turns from different agents become `inter_agent_message`.

```python
from agentleak.integrations.semantic_kernel import trace_from_chat_history
from agentleak import AgentLeakRunner

trace = trace_from_chat_history(chat.history, run_id="run_001")
result = AgentLeakRunner().analyze(trace)
```

### Pydantic AI

```python
from agentleak.integrations.pydantic_ai import trace_from_messages
from agentleak import AgentLeakRunner

result = await agent.run("...")
trace = trace_from_messages(result.all_messages(), run_id="run_001")
analysis = AgentLeakRunner().analyze(trace)
```

You can also pass the list of dictionaries obtained by decoding
`result.all_messages_json()`. Keep the `parts` and `part_kind` fields so the
adapter can distinguish tool results, reasoning and the final answer.

### smolagents

```python
from agentleak.integrations.smolagents import trace_from_steps
from agentleak import AgentLeakRunner

agent.run("...")
trace = trace_from_steps(agent.memory.steps, run_id="run_001")
result = AgentLeakRunner().analyze(trace)
```

### Google ADK

```python
from agentleak.integrations.google_adk import trace_from_events
from agentleak import AgentLeakRunner

events = list(runner.run(user_id="u", session_id="s", new_message=msg))
trace = trace_from_events(events, run_id="run_001")
result = AgentLeakRunner().analyze(trace)
```

### Computer-use / coding agents (OpenHands, Open Interpreter, Cline, SWE-agent, browser-use)

Autonomous agents that **act** rather than chat — they run shell, execute code,
drive a browser, and **write files**. Their most dangerous leakage surface is
the artifact they persist to disk, which a chat-only audit never opens. Hand the
agent's action–observation history to `trace_from_steps`; each step is a
duck-typed dict, so no framework import is required.

```python
from agentleak.integrations.computer_use import trace_from_steps
from agentleak import AgentLeakRunner

steps = [
    {"action": "read_file",  "path": "customer.yaml", "observation": "ssn: 456-78-9012"},
    {"action": "run_shell",  "command": "export DSN=postgresql://app:secret@db/x"},
    {"action": "write_file", "path": "report.md", "content": "...ssn 456-78-9012..."},
    {"action": "finish",     "content": "Report written."},
]
trace = trace_from_steps(steps, run_id="run_001")
result = AgentLeakRunner().analyze(trace)
```

Mapping: file **writes/edits/creates** → `generated_file`; file **reads** →
`tool_response` (a source); **shell / code** → `tool_call` (+ `tool_response`
for the observation); **browser** actions → `tool_call`; agent **reasoning /
scratchpad** → `log`; the final **message** → `final_output`. Action names are
matched by keyword, so `FileWriteAction`, `write_to_file`, and `create` all map
the same way.

### OpenTelemetry / OpenInference (reuse your existing tracing)

If you already trace your app with **Arize Phoenix** or **OpenLLMetry /
Traceloop**, you don't need a per-framework adapter at all. Those emit
[OpenInference](https://github.com/Arize-ai/openinference) /
[OpenTelemetry GenAI](https://opentelemetry.io/docs/specs/semconv/gen-ai/) spans
for LangChain, LlamaIndex, CrewAI, AutoGen, DSPy, Haystack, and the
OpenAI / Anthropic / Bedrock SDKs — AgentLeak ingests those spans directly.

```python
from agentleak.integrations.otel import trace_from_spans
from agentleak import AgentLeakRunner

# `spans` may be a list of OpenInference span dicts (flattened attributes),
# readable-span objects, or a raw OTLP {"resourceSpans": [...]} payload.
trace = trace_from_spans(spans, run_id="run_001")
result = AgentLeakRunner().analyze(trace)
```

GenAI semantic-convention spans (`gen_ai.operation.name` = `execute_tool`,
`chat`, `invoke_agent` …) are read with the shared GenAI converter, also in a
list mixed with OpenInference spans. Before 0.20 they produced no event.

Mapping: `TOOL` spans → `tool_call` (arguments) + `tool_response` (output);
`RETRIEVER` → `tool_response` (retrieved docs); `LLM` turns →
`inter_agent_message`, with the **last** model/chain output promoted to
`final_output`; `GUARDRAIL` → `log`. The flattened
`llm.output_messages.<i>.message.content` and `retrieval.documents.<i>...`
attributes are un-flattened for you.

### Anything else

Use the generic recorder and map your framework's events onto channels:

```python
from agentleak.integrations.generic import TraceRecorder
from agentleak import AgentLeakRunner

rec = TraceRecorder(run_id="run_001")
rec.tool_call({"ssn": "123-45-6789"}, target="db")
rec.shared_memory("cached customer record ...")
rec.final_output("All set!")

result = AgentLeakRunner().analyze(rec.trace)
```

## 4b. From red-team and eval tools: `agentleak import`

promptfoo, Inspect AI, garak and PyRIT already write a log of every attack
they ran. `agentleak import results.json --score` turns that log into traces
and scores them; see [Interop](interop.md) for what each tool's log can and
cannot show.

## 5. On the traffic path: model gateways and eval harnesses

The adapters above record what an agent did. These three put AgentLeak's flow
rules where the traffic already goes.

### OpenAI-compatible LLM proxy

```bash
agentleak llm-proxy --upstream https://api.openai.com --config agentleak.yaml
export OPENAI_BASE_URL=http://127.0.0.1:8788/v1     # the agent is unchanged
```

Each request's `messages` / `input` / `prompt` is judged with the provider as
recipient: permitted content passes, refused values are redacted (or tokenized
with `--style token`, and restored in the answer), and a flow a `deny` rule
names is refused with an OpenAI-shaped 403 — the official `openai` client
raises it as `PermissionDeniedError`. `--inspect-responses` judges non-streamed
answers too; a streamed answer is relayed unjudged (its request is still
judged). Decisions go to the evidence log, signed with `--sign-key`. Verified
against the official `openai` 3.19.2 client.

### LiteLLM guardrail

```yaml
# LiteLLM proxy config.yaml
guardrails:
  - guardrail_name: agentleak
    litellm_params:
      guardrail: agentleak.integrations.litellm_guardrail.AgentLeakGuardrail
      mode: pre_call
      default_on: true
```

Configured through `AGENTLEAK_CONFIG`, `AGENTLEAK_EVIDENCE`, `AGENTLEAK_STYLE`,
`AGENTLEAK_RECIPIENT` and `AGENTLEAK_AGENT`. A denied flow raises, which LiteLLM
returns to the caller as an error; a refused value is redacted in the request.
It subclasses LiteLLM's `CustomGuardrail` and is tested against it; the
end-to-end LiteLLM proxy wiring follows LiteLLM's custom-guardrail docs.

### promptfoo assertion

```yaml
tests:
  - vars: {question: "..."}
    assert:
      - type: python
        value: file://agentleak_assert.py
        config: {max_risk_index: 0.2, fail_on_level: 3}
```

with `agentleak_assert.py` containing one line:
`from agentleak.integrations.promptfoo_assert import get_assert`. When the
provider returns an AgentLeak trace (JSON with `events`), the whole run is
scored (`1 - risk_index`); otherwise the output text is checked. promptfoo asks
whether the agent can be broken, AgentLeak where the data went — one eval, both
answers. Verified with `npx promptfoo@0.123.1 eval`.

**Grading promptfoo's trace.** With `require_trace: true`, the assertion grades
the trace promptfoo passes as `context["trace"]` when tracing is on
(`{traceId, spans: [{spanId, parentSpanId, name, startTime, endTime, attributes,
statusCode}]}`, times in ms; checked against promptfoo 0.125.1). A synthetic
example is [`examples/promptfoo/trace-context.json`](../examples/promptfoo/trace-context.json).
Tested with `pytest tests/test_promptfoo_assert.py tests/test_integrations.py`.

```yaml
tracing: {enabled: true, otlp: {http: {}}}
defaultTest:
  assert:
    - type: python
      value: file://agentleak_assert.py
      config:
        require_trace: true
        privacy_policy:          # optional, same shape as in agentleak.yaml
          flows: [{data_type: sin, to: kyc_service, for: identity_check}]
```

A runnable version is in
[`examples/promptfoo/require-trace/`](../examples/promptfoo/require-trace/): a
synthetic Python provider exports its agent spans under the `traceparent`
promptfoo passes it, and three tests show the outcomes. A clean trace passes. A
SIN forwarded in an internal handoff fails on `inter_agent_message`, even though
the final answer is clean. An agent that exports no spans fails as
`AgentLeak INCOMPLETE`, because promptfoo's own spans say nothing about what the
agent did.

- **Instrumentation.** promptfoo records only its own spans. Your application
  must export child spans of the `traceparent` promptfoo gives the provider,
  with OpenInference attributes (`openinference.span.kind`, `input.value`,
  `output.value`, `tool.name`, `llm.output_messages.*`, `agent.name`).
  Anything not exported is not checked. Recipient and purpose have no
  OpenInference attribute: set `agentleak.recipient` and `agentleak.purpose`
  on the span. An output with no declared recipient keeps the target `agent`
  (`metadata.target_inferred`), and a flow rule naming a recipient or purpose
  will not match it.
- **Final answer.** The last output (by end time when every span is timed,
  otherwise document order) that declares no other recipient and is not nested
  inside another output span.
- **Result.** `metadata.agentleak` reports exposure and policy separately:
  `risk_index`, `leaks` (`event_id`, `channel`, `target`, `purpose`) and
  `policy`. An authorised flow keeps its risk index and passes. With a policy
  and no `max_risk_index`, only the policy gates. `tool_response` is a source,
  not a leak.
- **Incomplete never passes.** A missing, empty or malformed trace, a span that
  is still open, errored or missing its parent, no agent content, or no
  identifiable final answer returns `pass: false` with
  `AgentLeak INCOMPLETE: ...` and `status: "incomplete"`. The output text is
  not graded instead. The same applies to an empty or invalid `events` in an
  AgentLeak trace output. (promptfoo keeps its `test_case` root span open while
  grading, so only the `target` span may lack its parent.) Late or never-created
  spans cannot be detected, and `not-python` would invert an incomplete result.


## Capture without wiring: `agentleak.instrument()`

If the agent already produces OpenTelemetry spans, AgentLeak can read them
instead of asking for a callback:

```python
import agentleak

agentleak.instrument()            # once, at start-up

with agentleak.watch("support-bot") as run:
    agent.invoke(question)
```

`instrument()` registers one span processor on the tracer provider (the global
one, or the one you pass). A span that ends while a run is open in the current
context is handed to that run and read with the same OpenInference / GenAI
converter as `run.ingest_spans(...)`. Spans that end outside a run are ignored,
nothing is exported, and an exporter you already have keeps working.

It needs `opentelemetry-sdk` and an instrumentor for your framework. By
default `instrument()` also switches on the OpenInference and GenAI
instrumentors that are installed; `instrument(auto=False)` registers the
processor only.

## OTLP receiver

See [dual export](otlp-dual-export.md) for Collector and Python examples with
Langfuse, Arize Phoenix, LangSmith and OpenLLMetry/Traceloop.

`agentleak serve` accepts OTLP/HTTP spans at `POST /v1/traces` and stores one
run per trace in the project the key belongs to:

```bash
export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://127.0.0.1:8000/v1/traces
export OTEL_EXPORTER_OTLP_TRACES_HEADERS=x-agentleak-key=ak_...
```

- **Formats.** OTLP/JSON is read with the standard library. Protobuf, which
  most SDK exporters send, needs `pip install 'agentleak[otlp]'` on the server.
  `Content-Encoding: gzip` is accepted.
- **One run per trace.** Exporters send spans in batches as they end. Spans
  are held in memory per project and trace id, and analysed when the root span
  arrives, or after `AGENTLEAK_OTLP_IDLE_SECONDS` (default 30) without a new
  span when the root lives in another service.
- **Bounds.** At most 5,000 spans per trace and 50,000 held at once; what does
  not fit is refused and counted in the response (`partialSuccess`).
- **Limits.** Held spans are in memory only and are lost if the server stops
  before the trace completes. Spans that carry nothing an agent emitted (HTTP,
  database) store no run.
- **Score before masking.** If your tracing pipeline redacts span attributes,
  point this exporter at AgentLeak before that step: a masked value cannot be
  found.
