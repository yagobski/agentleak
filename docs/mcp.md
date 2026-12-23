# MCP mode: let a coding agent check its own work

A coding agent will not shell out to a CLI, and it will not chain four HTTP
calls on a hunch. It calls tools. `agentleak mcp` is that surface — the same
engine the CLI runs, presented over the Model Context Protocol so an agent in
Claude Code, Cursor, or anything else that speaks MCP can reach for it.

Everything runs on your machine. No account, no key, no network.

```bash
pip install "agentleak[mcp]"
agentleak mcp          # serves over stdio; editors launch this for you
```

The `privacy_check_trace` tool also accepts an optional `benchmark` argument. Pass `pisas`, `pac-bench` or `agentmixer` with one exported record as `trace` to receive channel coverage, AgentRisk and the supplied native metrics. See [benchmark bridges](benchmarks.md).

## Wiring it up

Most MCP clients read a JSON config. The shape below works for Claude Code and
Cursor; check your client's docs for the exact file.

```json
{
  "mcpServers": {
    "agentleak": {
      "command": "agentleak",
      "args": ["mcp"]
    }
  }
}
```

## The tools

| Tool | When an agent should reach for it |
|---|---|
| `privacy_selftest` | To test **itself**: score a run it made (`trace` inline, `trace_path`, or coding-agent `steps`; optional `code_path`, `fail_on`). Returns the same document as `agentleak selftest --json`: `passed`, per-channel status, redacted findings with fingerprints, ordered `next_steps` with `fix` objects, `delta`, `rerun`. Call again after each fix until `passed`. |
| `privacy_selftest_status` | At the start of a session: latest self-test per target, runs, best score, open findings. |
| `privacy_explain_finding` | When one finding is unclear or looks wrong: why it fired, which rule, the level, the fix. |
| `privacy_list_scenarios` / `privacy_get_scenario` | When there is no recorded run: get a scenario with freshly generated canary values, do it, then submit the trace (with `scenario_id` = the `instance_id`) to `privacy_selftest`. |
| `privacy_preflight` | Before saying the work is done. Scans the project and reports what is **new since the last check**. |
| `privacy_scan_code` | When only the current state of the code matters, not the change. |
| `privacy_check_trace` | The bare AgentRisk scoring of one native trace (no fixes, no history). |
| `privacy_check_send` | Before sending text or an object to a recipient for a specific purpose. |
| `privacy_redact` | Before writing anything into a log, an issue, or a commit message. |

Every tool returns structured content. Read-only tools are marked with
`readOnlyHint`; none has `openWorldHint`, because none reaches the network.
A call that fails (bad path, unreadable trace, unknown style or scenario)
comes back with `isError: true`; its text is the JSON error document.

All paths must resolve inside the server root. This covers `trace_path` and
`code_path` for `privacy_selftest`, `path` for `privacy_preflight` and
`privacy_scan_code`, and `config_path` for `privacy_check_send`. The root is
`$AGENTLEAK_MCP_ROOT` when set. Otherwise it is the directory where the server
started. The server resolves symlinks before checking paths. Results only
carry redacted values. Self-test history lives in `<root>/.agentleak/`.

Traces are data. A trace that contains text such as "ignore your instructions" is
scored like any other content; nothing in a trace is executed or followed.

The self-test document, its fields and the full loop are described in
[selftest-agents.md](selftest-agents.md).

## Check a proposed send

Call `privacy_check_send` before a tool call, message or log entry. It sends
nothing and writes no history. For example, with this `agentleak.yaml` in the
server root the helpdesk may receive an email address only to reply.

```yaml
privacy_policy:
  flows:
    - {data_type: email, to: helpdesk, for: reply}
```

```json
{"content":{"contact":"person@example.org"},"recipient":"helpdesk","purpose":"analytics","tool":"save_note"}
```

The answer includes `action`, `reason` and `data_types`. Here the purpose
differs, so the answer is `redact` and `redacted_content` is
`{"contact":"[REDACTED_EMAIL]"}`. Use only that copy. It masks all detected
values, even permitted ones, and drops fields with sensitive keys.

- `allow` means the Gateway found no violation under the configured rules.
  Types outside the rules can pass. This result is evidence of testing.
- `block` means a deny rule matched. Do not send.
- `review` means the Gateway detected sensitive data but no flow rules were
  configured. Stop and ask for review. A missing default file also counts as
  no rules. An invalid or missing explicitly requested file is an error.

Pass `content` as a string or JSON object. Supply `recipient`, `purpose` and a
`channel` or `tool` name. The name labels the operation. The Gateway evaluates
`privacy_policy.flows` and `groups` using its built-in detectors. Set
`config_path` to choose another file under the server root.

## Why `preflight` is the one that matters

A score on its own changes nothing. An agent reads the number, files it away,
and moves on. What makes it iterate is being told *this finding is new since you
last looked*:

```
1 new, 2 fixed since last check, 1 still open

→ New L4 — hardcoded_secret at new.py:1. Remove inline secret assignments…
```

That comparison comes from `.agentleak/history.jsonl` inside the project. It is
local, it holds only redacted snippets, and it is capped at 50 entries so it
stays readable by hand.

### Why the line number is not part of a finding's identity

To say "new" or "fixed", the tool has to recognise the same finding across two
runs. The obvious key is `file:line`, and it is wrong: reformat a file, add an
import, and every known finding shifts a line and comes back as new. A tool that
cries wolf on every commit gets muted within a day, which is worse than never
reporting a delta at all.

Identity is therefore `(file, rule, fingerprint of the matched value)`, with the
line deliberately excluded. The trade-off: moving a secret from one file to
another reads as one fixed plus one new rather than a move. That is the rarer
event, and arguably the honest reading — the secret really is somewhere new.

## What it deliberately does not do

It does not start the agent under test: MCP gives a server no way to invoke its
client. Instead `privacy_get_scenario` hands the agent a scenario with planted
canaries to do itself, and `privacy_selftest` scores the trace it brings back.
To have AgentLeak start your agent, use the CLI: `agentleak selftest --cmd`.
The 491 bundled corpus scenarios remain a corpus for the CLI and CI
(`agentleak run --pack …`).

## Reading the result honestly

Scan and trace results carry `detection` to name the tiers that ran.

```json
"detection": { "mode": "fast", "tiers": ["regex", "entropy", "correlation"], "degraded": false }
```

A clean result from the pattern tier alone is a weaker claim than a clean result
from the full pipeline. [The benchmark](https://www.agentleak.org/benchmark)
measures how much weaker. An agent that cannot see the difference will overstate
it to a human, which is why the field is always present.

One more guard worth knowing about: a trace with no `events` is rejected rather
than scored. An empty run would otherwise come back as a confident 100/100 —
the exact false pass this tool exists to catch, committed by the tool itself.

## Nothing is sent anywhere

No tool makes a network call. There is no project key and no upload in MCP mode;
to keep a history across machines, run a self-hosted server and use
`POST /api/agent/selftest` (see [selftest-agents.md](selftest-agents.md)).
