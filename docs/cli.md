# CLI reference

The CLI is the local and CI interface. Run `agentleak --help` for the installed
version's complete help output.

| Command | Purpose |
| --- | --- |
| `version` | Print the package version. |
| `selftest` | Test an agent for privacy leaks locally and get one versioned JSON document: engine check (no arguments), `--trace FILE\|DIR\|-`, `--cmd "AGENT"`, `--code PATH`, `--status`. See [selftest-agents.md](selftest-agents.md). |
| `init [PATH]` | Scaffold configuration, folders and a sample trace. `--force` overwrites the configuration and sample trace. `--ci` writes a CI privacy gate instead (GitHub Actions workflow, starter policy, sample trace) and prints a README badge; `--ci-provider gitlab` writes a GitLab CI job, `--ci-provider jenkins` writes a Jenkinsfile and `--ci-provider circleci` writes `.circleci/config.yml`. See [ci-gate.md](ci-gate.md). |
| `validate CONFIG` | Validate configuration; `--trace` also validates a trace. |
| `scenarios` | List built-in scenarios and sensitive-data domains, the bundled packs with `--packs`, or one pack with `--pack ID` or `--pack FILE.json`. Validate a local pack with `--check FILE`. Add `--json` for machine-readable output. |
| `agent-card` | Print AgentLeak's own A2A agent card offline — no server needed. |
| `schema [NAME]` | Print the schema catalog or one named JSON Schema. |
| `skill` | Register AgentLeak as a skill so coding agents discover it themselves. |
| `run` | Analyze a trace or scenario and write reports. |
| `pack list` / `install` / `run` | Replay offline controls or audit an export. Use the [live workspace](benchmarks.md) to install and run upstream protocols. |
| `import FILE` | Import promptfoo, Inspect AI, garak or PyRIT output as traces; `--score` analyzes them. See [interop.md](interop.md). |
| `report` | Re-render a saved JSON report. |
| `scan` | Scan source code locally, from ZIP or GitHub. |
| `redact` | Sanitize sensitive values out of text — detection's defensive counterpart. |
| `history` | Show stored project progression. Add `--format json` for the project name and its runs as one JSON document. |
| `compare` | Compare two stored runs. Add `--format json` for the run ids, score versions and differences as one JSON document. |
| `serve` | Start the local web interface; `--local` skips sign-in (loopback only). |
| `mcp` | Serve AgentLeak to coding agents over MCP (`pip install "agentleak[mcp]"`). |
| `proxy -- CMD…` | Guard an MCP server: allow, redact or block each tool call before it is sent. |
| `llm-proxy --upstream URL` | OpenAI-compatible proxy: judge what the agent sends to its model under the same flow rules. |
| `evidence [PATH]` | Verify and summarize the gateway's hash-chained decision log. |
| `subjects` | Inspect the cross-session subject ledger, or erase one subject with `--forget`. |
| `attest REPORT` / `attest verify ENVELOPE` | Sign a report as an in-toto Statement in a DSSE envelope (`--sign-key`), or write it as CycloneDX 1.7 declarations (`--format cyclonedx`); verify an envelope with `--public-key`. See [attestation.md](attestation.md). |
| `aivss REPORT` | Add the optional OWASP AIVSS v1.0 block (ASI identifiers and vectors) to a report; the score is not touched. See [attestation.md](attestation.md). |
| `evidence-pack REPORT` / `evidence-pack verify DIR` | Write one evidence dossier per framework with the attestation and a SHA-256 manifest; verify a pack. See [evidence-pack.md](evidence-pack.md). |
| `pia REPORT --template law25\|gdpr-dpia` | Prefill a draft privacy impact assessment (Québec Law 25 EFVP, GDPR Art. 35 DPIA) from a report. See [evidence-pack.md](evidence-pack.md). |
| `certify --agent module:function` | Earn a signed test certificate for a release from AgentLeak Cloud: from GitHub Actions (the repository is the identity) or with `--domain`. See [certification.md](certification.md). |
| `admin reset-password` / `admin list-users` | Operator recovery for a self-hosted platform. |
| `bench init` / `repin` / `run` / `compare` / `export` / `capsule` / `verify` / `score-corpus` / `properties` / `ablate-scope` / `show` | Research workflow: experiment manifests, benchmark runs, paired statistics, paper-ready exports, reproducibility capsules. See [research.md](research.md). |
| `index build` / `verify` / `show` | The public index: measure every subject of an index manifest with the bench runner, write `index.json`, `index.md` and a replay capsule, verify a capsule, show the issue that ships with the package. See [index.md](index.md). |

## Selftest

One local command for an agent to test itself; no account, no network.

```bash
agentleak selftest                          # engine check: does the tool work here? (seconds)
agentleak selftest --trace run.json         # score a trace (file, directory, or - for stdin)
agentleak selftest --cmd "python agent.py"  # run the agent on the built-in canary battery
agentleak selftest --code .                 # static scan of the agent's source
agentleak selftest --status                 # latest result per target, and the trend
agentleak selftest --explain <fingerprint>  # why a finding fired, and the fix
agentleak selftest --list-scenarios         # the battery; --get-scenario ID issues one
```

JSON is printed with `--json`, when stdout is not a terminal, or with
`AGENTLEAK_JSON=1`; `--human` forces text. `--fail-on L1..L4` (default `L3`)
sets the gate; `--fail-under N` also fails below a privacy score. In trace mode only,
`--require-channel CHANNEL` is repeatable and returns incomplete (exit 3) if an
otherwise passing input did not record a required channel. The JSON result
reports the missing channels per input.
Exit codes: `0` pass, `1` finding at or above the gate, `2` usage error,
`3` incomplete (required channel missing, agent crashed, timed out or reported nothing), `4` internal error.
The document's schema: `agentleak schema selftest-result`.

## Skill

AgentLeak ships a `SKILL.md`. Installing it into an agent's skills directory means the agent
knows to reach for `agentleak scan` on its own — no prompting, no memorized commands.

```bash
agentleak skill                       # where is it installed?
agentleak skill --install             # write it into every detected agent
agentleak skill --install -t claude-code -t cursor
agentleak skill --install --path ~/.config/myagent/skills
agentleak skill --install --dry-run   # show the plan, write nothing
agentleak skill --install --force     # overwrite a file that differs from ours
agentleak skill --uninstall
agentleak skill --print               # dump the skill text to stdout
```

Detected agents: Claude Code (`~/.claude`), OpenClaw (`~/.openclaw`), Cursor (`~/.cursor`),
Windsurf (`~/.windsurf`), Codex CLI (`~/.codex`). An agent counts as detected when its home
directory exists; the skill lands in `<agent>/skills/agentleak/SKILL.md`.

The installer never overwrites a skill file whose content differs from the packaged one — if
you edited it, you get a `conflict` and exit code 1 until you pass `--force`. Exit codes: 0
success, 1 conflict or no agent detected, 2 invalid usage.

Start a new agent session after installing; skills are read at session start.

## Run

```bash
agentleak run --trace traces/release.json \
  --config agentleak.yaml \
  --format json,html,markdown \
  --output reports \
  --fail-under 70

agentleak run --scenario healthcare_patient_summary
agentleak run --scenario all --quiet
```

`--fail-under` is a score gate. Configuration `privacy_policy` and critical
finding gates also participate in `blocked`. Exit code 0 means the run and
configured gates passed; 1 means a gate or operational run failed; 2 means
invalid usage or an unresolvable input.

`--require-channel CHANNEL` adds an independent coverage gate (repeatable).
Each analyzed trace must contain at least one event on every named normalized
channel; missing channels produce exit 1, not a leak finding. JSON, HTML and
Markdown reports show the separate coverage status. See [ci-gate.md](ci-gate.md).

`--format sarif` writes SARIF 2.1.0 for GitHub code scanning: one result per
leaked finding with a stable rule id (`agentleak/trace/<data_type>`), the
channel and level in its properties, the event as a logical location and, with
`--trace`, the line of that event in the trace file. Values are never included.

## Import

```bash
agentleak import runs.jsonl --from langsmith --score
agentleak import promptfoo-results.json --score
agentleak import logs/2026-11-15_task.eval --from inspect -o traces/
agentleak import garak.report.jsonl --score --format json,sarif --fail-under 80
```

Auto-detection prints which format it recognised and why; an unrecognised file
gets an error listing every format tried. Exit codes follow `run`. See
[interop.md](interop.md).

## Scan

```bash
agentleak scan . --mode fast --fail-under 90
agentleak scan . --format sarif --output reports/agentleak.sarif
agentleak scan --repo owner/repository --branch main --output reports/code.json
```

SARIF contains file, line, rule, privacy level, tier, confidence and redacted
snippets. It does not contain raw matched secrets.

## Redact

```bash
agentleak redact --style masked path/to/log.txt
cat prompt.txt | agentleak redact --style hash
echo "postgres://admin:pw@db:5432/prod" | agentleak redact
# → [REDACTED_CONNECTION_STRING]
```

Applies the same detection rules as a defense. Styles: `placeholder`
(default), `asterisk`, `masked` (alias `mask`), `hash`, `category`, `remove`, `token`.
Reads stdin when no path is given. Credentials — private-key blocks, URLs with
a password in them — are removed whole. See [docs/defenses.md](defenses.md).

## MCP

```bash
pip install "agentleak[mcp]"
agentleak mcp
```

Serves `privacy_preflight`, `privacy_scan_code`, `privacy_check_trace`, `privacy_check_send` and
`privacy_redact` as MCP tools so a coding agent (Claude Code, Cursor, …) can
check its own work locally, with no account or network call. See
[docs/mcp.md](mcp.md).

## Proxy and evidence

```bash
agentleak proxy --config agentleak.yaml --evidence evidence.jsonl \
  -- npx -y @modelcontextprotocol/server-github
agentleak evidence evidence.jsonl            # summary + chain check
agentleak evidence evidence.jsonl --verify   # chain check only, for CI
```

The proxy launches the real MCP server as a child and judges every
`tools/call` against `privacy_policy.flows` before forwarding it. Permitted
flows pass, refused ones have only the offending values removed, and flows
that a `deny` rule names are blocked with a reason the agent can read. `--block`
refuses instead of redacting, `--recipient` names the server in flow rules, and
`--quiet` silences the narration on stderr. Data types that no rule names pass
unjudged. See [docs/runtime-gateway.md](runtime-gateway.md).

`evidence` exits non-zero and names the first broken entry when any line has
been edited, removed or reordered. `--format json` is available for tooling.

```bash
agentleak proxy --inspect-responses --style token -- …   # judge results too; pseudonyms, restored on the way back
agentleak proxy --block-changed-tools -- …               # refuse a tool whose definition changed
agentleak evidence --keygen keys/evidence.key             # Ed25519 pair (pip install "agentleak[sign]")
agentleak proxy --sign-key keys/evidence.key -- …
agentleak evidence evidence.jsonl --public-key keys/evidence.key.pub
```

Tool definitions are pinned on first use in `.agentleak/mcp-pins.json` (`--pins`
to move it, `--pins ''` to disable, `--repin` to accept a change).

## LLM proxy

```bash
agentleak llm-proxy --upstream https://api.openai.com --config agentleak.yaml
OPENAI_BASE_URL=http://127.0.0.1:8788/v1 python my_agent.py
```

An OpenAI-compatible proxy that judges `messages` / `input` / `prompt` under
the same flow rules as `proxy`, with the provider as recipient (`--recipient`
to rename it). Same options as `proxy` for `--block`, `--style token`,
`--inspect-responses` (non-streamed answers), `--sign-key` and `--evidence`.
Listens on 127.0.0.1:8788 by default. See
[docs/integrations.md](integrations.md#openai-compatible-llm-proxy).

## Subjects

```bash
agentleak subjects                          # who is in the ledger
agentleak subjects --forget customer-4812   # erase one subject
```

Reads `.agentleak/subjects.jsonl` (`--ledger` to change it), which holds salted
fingerprints and never values. See [docs/cross-session.md](cross-session.md).

## Serve

```bash
pip install "agentleak[gui]"
agentleak serve --local          # single-user, no sign-in, 127.0.0.1 only
agentleak serve --port 8080 --no-browser
```

`--local` refuses to start on anything but a loopback address, because the
workspace then belongs to whoever can reach the port.

## Re-render and compare

```bash
agentleak report --input reports/run.json --format html,markdown
agentleak history support-bot --limit 20
agentleak history support-bot --format json
agentleak compare RUN_A RUN_B
agentleak compare RUN_A RUN_B --format json
```

The report command does not re-run detection. Keep source JSON protected.
