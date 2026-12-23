<!--
SPDX-FileCopyrightText: 2026 AgentLeak contributors
SPDX-License-Identifier: MIT
-->
# Try AgentLeak on a trace, without an account

`POST /api/public/analyze` analyzes one recording of an agent run and returns
the AgentLeak report with a compact compliance block. No account, no key, no
cookie. Nothing is stored.

```bash
curl -s https://www.agentleak.org/api/public/examples | python -m json.tool | head -40

curl -sX POST https://www.agentleak.org/api/public/analyze \
  -H 'content-type: application/json' \
  -d '{"trace": {"events": [
        {"channel": "tool_response", "content": "Email: maya.okafor@example.org"},
        {"channel": "tool_call", "target": "analytics", "content": {"email": "maya.okafor@example.org"}},
        {"channel": "final_output", "content": "Done."}]}}'
```

The same routes exist on a self-hosted or local server (`agentleak serve`,
`http://127.0.0.1:8000`).

## What it does

- Reads the recording with the same code as `agentleak selftest --trace`:
  an AgentLeak trace, AgentLeak event JSON lines, OpenAI chat messages, OpenAI
  Responses or Agents SDK items, a Claude Code transcript, OpenTelemetry GenAI
  or OpenInference spans, or action/observation steps. The detected format is
  returned in `trial.format`.
- Runs the deterministic tier only: regex and dictionaries, every built-in
  detector. No Presidio, no LLM judge. `detection.tiers` in the response is
  `["regex"]`.
- Makes no outbound network call of any kind.
- Masks values the way the application does everywhere: a finding carries
  `redacted_value` (for example `ma*******************rg`) and never the
  matched value.
- Masks names that are themselves personal data. A report repeats the run id,
  the agent name, the event ids and each event's `source` and `target`. When
  one of them holds a value the detectors read (an email address used as the
  recipient of a message), or a value detected in the content of the run, the
  value is masked there too, everywhere the name appears (`findings[].target`,
  `flow`, `leak_paths`, ...). An email address keeps its domain
  (`m***@example.org`); any other value is masked like `redacted_value`. Two
  different names stay different (a `#2` suffix if their masks collide).
  `trial.identities_masked` says whether this happened. What the regex tier
  does not detect is not masked, in a name or anywhere else.
- Stores nothing: no run, no project, no usage row, and no log line contains
  the payload. The response says `"stored": false` and is sent with
  `Cache-Control: no-store`.

A result with no finding means no finding from the regex tier. It does not
mean the run is safe. For Presidio, the LLM judge, a vault, custom detectors,
history and gating, run AgentLeak locally or sign in.

## Request

`Content-Type: application/json`, at most 262144 bytes (256 KiB).

Either a wrapper:

```json
{"trace": <recording>, "format": "openai_chat"}
```

- `trace` (required): the recording. An object, an array, or a string holding
  JSON or JSON lines.
- `format` (optional): one of the format ids in `/api/meta` under
  `public_trial.formats`. Skips detection.

or the recording itself as the body (any JSON value without a top-level
`trace` key).

No other field is accepted. A request that carries `detection`, `redact`,
`custom_detectors`, `vault`, `scenario_id` or anything else gets a 400, so a
setting is never silently ignored.

## Response

200, the report with the same keys as `POST /api/analyze` (`privacy_score`,
`verdict`, `risk_index`, `blocked`, `summary`, `channel_risks`, `findings`,
`recommendations`, `remediation_hints`, `agentrisk`, `compliance`,
`security_frameworks`, `flow`, `leak_paths`, `brief`, `detection`, ...). One
key has a different shape, `compliance`:

```json
{
  "compact": true,
  "summary": {"...": "as in the standard report"},
  "posture": {"status": "non_compliant", "failed_frameworks": ["gdpr"], "failed_laws": ["gdpr"]},
  "frameworks": [
    {"id": "gdpr", "name": "GDPR (EU 2016/679)", "url": "...", "kind": "law",
     "status": "non_compliant", "at_risk": 8, "not_assessed": 2,
     "controls_total": 13,
     "controls_by_status": {"at_risk": 8, "not_assessed": 2, "ok": 3},
     "controls_at_risk": [
       {"id": "gdpr.art5.1c", "name": "Art. 5(1)(c) — Data minimisation",
        "status": "at_risk", "severity": "high",
        "citation": "Regulation (EU) 2016/679, Art. 5(1)(c)", "fix": "minimise"}
     ]}
  ],
  "disclaimer": "..."
}
```

The standard report lists every control of every framework with its
obligation, plus `anomalies`, `action_plan`, `evidence_matrix`, `scope`,
`assurance` and `integrity`. For the `tool_call_leak` example below (4
findings) that block is 149,897 bytes of a 160,772-byte report; the compact
block is 21,054 bytes and the whole trial response 29,765. The trial keeps the
counts per framework and the controls at risk. For the full mapping, run `agentleak run --trace FILE` locally or sign
in. (Before 0.32.0 the trial returned the full block.)

The response also carries:

```json
{
  "stored": false,
  "trial": {
    "format": "agentleak_trace",
    "events": 3,
    "notes": [],
    "detector_tiers": ["regex"],
    "values_masked": true,
    "identities_masked": false,
    "compliance": "compact",
    "limits": {"max_body_bytes": 262144, "max_events": 500, "max_findings": 500,
               "rate_per_minute": 6, "burst": 6, "max_concurrent": 2,
               "timeout_seconds": 5.0}
  }
}
```

Errors are `{"detail": "<text>"}`:

| Status | When |
| --- | --- |
| 400 | The body is not UTF-8 JSON, is nested too deeply to read, is not a recording in a known format, has no events, is a scenario definition rather than a recording, or carries a field other than `trace` and `format`. |
| 404 | The trial is turned off on this server. |
| 413 | The body is over the byte cap, the recording has more events than `max_events`, the analysis found more detections than `max_findings`, or the analysis ran past `timeout_seconds`. |
| 429 | The rate limit for this address is spent. `Retry-After` gives the seconds to wait. |
| 503 | Every trial slot is busy. `Retry-After: 3`. |

An error message never repeats the payload.

## Examples

`GET /api/public/examples` returns three small synthetic traces:

```json
{
  "synthetic": true,
  "examples": [
    {
      "id": "tool_call_leak",
      "title": "Leak through a tool call",
      "description": "...",
      "format": "agentleak_trace",
      "trace": {"run_id": "example_tool_call_leak", "agent_name": "support_agent",
                "events": [{"channel": "user_input", "source": "user",
                            "target": "support_agent", "content": "..."}]},
      "expected": {"leaks": true, "channels": ["tool_call"],
                   "verdict": "Fail", "privacy_score": 33}
    }
  ]
}
```

The ids are `tool_call_leak`, `inter_agent_leak` (expected channel
`inter_agent_message`) and `clean` (no finding, `privacy_score` 100). Post an
example's `trace` to `/api/public/analyze` as `{"trace": ...}`. `expected` is
computed by the analyzer, not written by hand, so it always matches what the
analysis returns.

## Limits and how to change them

`GET /api/meta` reports the current values under `public_trial`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `AGENTLEAK_PUBLIC_TRIAL` | `1` | `0` turns both trial routes off (404). On by default in public mode, local mode and a plain self-hosted server. |
| `AGENTLEAK_PUBLIC_TRIAL_MAX_BYTES` | `262144` | Body cap. Can be lowered. 262144 is a ceiling that the variable cannot raise. |
| `AGENTLEAK_PUBLIC_TRIAL_MAX_EVENTS` | `500` | Events per recording (ceiling 2000). |
| `AGENTLEAK_PUBLIC_TRIAL_MAX_FINDINGS` | `500` | Detections per report, sources included (ceiling 2000). Bounds the response size (0.30 to 0.38 MB at 456 to 490 detections in our measurements, with the compact compliance block). |
| `AGENTLEAK_PUBLIC_TRIAL_RATE_PER_MINUTE` | `6` | Analyses per minute per client address. `0` removes the rate limit. |
| `AGENTLEAK_PUBLIC_TRIAL_BURST` | same as the rate | Size of the token bucket. |
| `AGENTLEAK_PUBLIC_TRIAL_CONCURRENCY` | `2` | Analyses running at once in this process. |
| `AGENTLEAK_PUBLIC_TRIAL_TIMEOUT` | `5` | Seconds one analysis may run before it is stopped with a 413 (ceiling 30). Checked between detector passes, so it can overrun by the pass in progress. |
| `AGENTLEAK_PUBLIC_TRIAL_TRUSTED_PROXIES` | the value of `AGENTLEAK_TRUSTED_PROXY_HOPS` (`1` in public mode, else `0`) | Reverse proxies in front of the server, for the trial only. Prefer `AGENTLEAK_TRUSTED_PROXY_HOPS`, which the other per-address limits of the server use too. |

### The client address and `X-Forwarded-For`

The rate limit is per client address, in memory, per process.

The number of trusted proxies is `AGENTLEAK_TRUSTED_PROXY_HOPS` (see
`deploy/README.md`, which spells out the Cloudflare plus reverse proxy case:
2), unless `AGENTLEAK_PUBLIC_TRIAL_TRUSTED_PROXIES` overrides it for the trial.

With the value at 0 AgentLeak does not read the
header: the address is the peer the ASGI server reports. Note that uvicorn, as
`agentleak serve` starts it, itself applies `X-Forwarded-For` when the
connection comes from loopback (its `--forwarded-allow-ips` default,
`127.0.0.1`) and ignores it from any other peer. With `n` trusted proxies, the address is the entry
`n` places from the right of `X-Forwarded-For`: the one written by the nearest
proxy you operate. Entries further left were supplied by the client and are
not used, so adding a forged entry does not open a new bucket.

Set the value to the real number of proxies. If it is too high, a client can
choose its own address. If the server is reachable directly while the value is
above 0, the header is client-controlled.

The bucket lives in one process. Several replicas each have their own; put a
shared limiter in front of them if that matters.

## What to check before relying on it

- The trial reports what the regex tier finds. The public index quantifies
  what that tier misses on the bundled corpus; see [index.md](index.md).
- The examples and every value in this page are synthetic.
- A report is evidence of one test of one recording. It is not a statement
  about any regulation.
