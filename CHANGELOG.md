# Changelog

All notable changes to AgentLeak OSS are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/), and the project adheres to
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- When an agent run failed, `agentleak bench run` in live mode shows a second leak
  rate next to the first, over completed runs only: 4/10 and 4/4 if 6 of 10 runs
  failed without a finding and the other 4 leaked. The existing rates do not change,
  `bench compare` does not test the new one, and nothing changes when no run failed.
  A capsule built earlier from a run with failures does not have the second rate, so
  `bench verify` reports a different `summary.json` for it.
- `index.md` names the subjects whose agent runs failed, and how many.
- `ar_cuit`, `ar_cuit_labelled`, `ar_cuit_company`, and
  `ar_cuit_company_labelled`: detect Argentine CUIT/CUIL numbers with
  AFIP type-prefix and modulo-11 check-digit validation (`20`/`23`/`24`/`27`
  for people as `national_id`; `30`/`33`/`34` for companies as
  `business_identifier`, level 1).

### Fixed

- The project model now shows the level of each individual flow and marks
  replies to the user on the output node. This changes the diagram only.
- AutoGen keeps text alongside tool events and preserves repeated calls outside
  summaries. Pydantic AI reads serialized message dictionaries as well as native
  messages. Previously omitted text can change the score of these traces.
- Remote agent cards are limited to 1 MiB per response. Invalid cards and
  interrupted responses return a controlled error when all candidates fail.

- MCP tool pins now include annotations and the output schema in their
  fingerprint. Old pins are converted on first use without a change report or
  block if the original name, description and input schema still match; a
  difference in any of those fields is still reported. Changes to annotations
  or output schema before the upgrade cannot be detected. Subsequent changes
  to those fields are reported as usual.
- The AutoGen adapter recorded AgentChat (0.4+) tool calls and all tool results as
  messages between agents, so data an agent only read counted as a leak. They are now
  `tool_call` and `tool_response` events that name the tool. Tool-call arguments were
  scanned as JSON text, where an escaped line break could hide the value after it; they
  are now read as values. Older `function_call` messages are read too. Scores of AutoGen
  runs that use tools can change.
- MCP proxy recipient guessing now skips a launcher's subcommand only in its
  wrapper context, so servers literally named `run` or `exec` keep their names.
  For wrapper launches such as `uv run server` and `docker run --rm image`, the
  guessed recipient changes to the server name. Review flow rules and existing
  tool pins under the old recipient; tools without pins under the new name are
  pinned as first-seen. Pass an explicit `--recipient` to preserve the intended identity,
  especially when wrapper options take separate values.
- A platform that accepted the connection but answered too late, or closed it before the
  answer was complete, made `watch()` raise `TimeoutError`, `RemoteDisconnected` or
  `IncompleteRead` into the monitored program. The client now raises `AgentLeakError`,
  so `watch()` keeps the local report and records the failure in `submit_error`.
- Tool-call arguments in OpenInference `TOOL` and `LLM` spans and in the output messages
  of GenAI `chat` spans were scanned as JSON text only, so a line break or an accented
  letter written as an escape could hide the value next to it. The escapes are now
  undone first. Scores of traces with them can change.
- The Semantic Kernel adapter recorded the arguments of a tool call as JSON text with
  escapes when the kernel held them as a string, as its OpenAI and Azure connectors do.
  It now records the values, so an accented name or an identifier on its own line is
  found. Scores of runs captured with it can change.
- Some repetitive texts took far too long to analyze, because the time grew with the
  square of their length or faster: a page of "444 444 444", many `BEGIN PRIVATE KEY`
  lines without an `END`, a run of `<` in a secret, or a credential repeated thousands of
  times. The time now grows with the length. What is found does not change, except that
  an amount of more than seven groups of digits is no longer read as one salary.
- A value written with homoglyphs or fullwidth digits was missed, and left in place by
  `redact`, when the word next to it held a character with no ASCII form, such as an
  accented letter or a dash. Scores of traces with one can change.
- The Pydantic AI adapter turned structured tool results and prompts of several parts into
  one string, where an escaped line break could hide the value after it. They are now read
  as values. Calls to the model provider's own tools, such as web search, and their results
  were not recorded at all, and neither was the model's thinking (now on `log`). Scores of
  Pydantic AI runs with them can change.

## [0.38.0] - 2026-12-27

### Added

- [LangSmith](docs/integrations.md#langsmith) support for run trees and flat
  JSON or JSONL exports. Score each trace separately with `agentleak import`,
  inspect one in Analyze, or use `privacy_evaluator` in a LangSmith experiment.
- The OpenAI Agents SDK adapter accepts completed results with tool calls,
  outputs and handoffs through `trace_from_agents_result`.
- Detection covers Pinecone, Tavily, Firecrawl and E2B keys. Traces containing
  these credentials can receive lower privacy scores.
- The [German evaluation](docs/detection-quality-de.md) measures recall on
  synthetic values and checks false positives on benign sentences.
- Administrators can monitor CPU and resident memory, load or unload local PII workers, and persist per-engine thread and timeout settings without restarting the server.

### Fixed

- The regex safety check now detects nested repetitions inside atomic groups.
- The arguments in an OpenInference `TOOL` span were not read when the span also had
  `tool.parameters`. The OpenAI Agents SDK, CrewAI, LlamaIndex and smolagents
  instrumentors put the tool's schema there, so a value the agent sent to the tool was
  not checked in that span. `input.value` is now read as well. Scores of traces with such
  spans can change.
- Tool-call arguments in chat-completions logs and in Responses API and Agents SDK
  items (`function_call`, handoffs, `mcp_call`) were scanned as escaped JSON
  text. `agentleak selftest --trace` could pass a run that sent a tool an accented
  name or address, or an SSN or IBAN alone on its own line. The arguments are now
  read like the same arguments in an AgentLeak trace. Scores of traces with them can
  change.
- The LangChain, Pydantic AI and Swarm adapters had the same gap: they recorded the
  arguments of a tool call as text with escapes. They now record the values. Scores
  of runs captured with them can change.
- `pip`, the Python installer, was reported as a performance review, so a trace with
  only a `pip install` got a risk index of 1.0. `PIP` now counts in capitals only, and
  not as a variable or setting of the installer such as `PIP_INDEX_URL`. A lower-case
  "on a pip" is no longer found. Scores of traces that mention pip can go up.
- In a Claude Code transcript, a `MultiEdit` was read with the text it replaced, so
  a value it removed from a file was reported as written to it. Only the new text is
  read now, as for `Edit`. Scores of traces with a `MultiEdit` can go up.
- Cancelling the load of a PII engine right after starting it could leave the engine
  manager on "loading" until the server was restarted, so no other engine could be
  loaded. The slot is now freed.
- A trace with an escaped emoji (`\ud83d\ude00`) inside a value such as a password
  could stop `agentleak run` and `agentleak selftest --trace` with a "surrogates not
  allowed" error. The two escapes are now read as the one character they stand for.
- A run is marked degraded when the LLM judge read only the start of a text. It is
  sent the first 4,000 characters, and the report did not say that the rest was not
  judged. Scores and the exit codes of `run` and `scan` do not change. The badge of
  such a run is no longer green, as for any degraded run. `assertNoLeak` in the
  TypeScript SDK fails on a degraded run, so it now fails for these texts too.

## [0.37.1] - 2026-12-26

### Added

- Projects can opt out of prefetch and set a minimum score for PII engines
  that return confidence values. The optional `AnalysisResult.engine_min_score`
  records the filter. Existing projects keep the same detection thresholds.
- Operators can tune model startup, inference time and CPU threads globally
  or by engine. See the [setup guide](docs/detection-engines.md).

### Changed

- Local PII engines load separately from analysis. Operators can prewarm a
  preferred model, prefetch project selections and bound idle time, cache size
  and memory admission. See [PII engines](docs/detection-engines.md).

### Fixed

- `br_cnpj` now recognizes the alphanumeric CNPJ that Brazil issues since July
  2026 (`12.ABC.345/01DE-35`). Numeric CNPJs are matched as before.
- `agentleak selftest --code` now says when a requested detection tier did not run,
  as `agentleak scan` does: `detection.degraded` and `detection.warnings` include the
  code scan, and `next_steps` has the "detection tier did not run" entry. Both stayed
  empty for a hybrid configuration with no judge and no Presidio. The document format,
  `passed` and the exit code do not change.
- In Responses API and Agents SDK items, a tool output given as a list of content
  parts was read as escaped JSON text. A line break before `alice@example.com`
  made it `nalice@example.com`, and names or addresses with accents were missed.
  The output is now read like the same text given as a string. Scores of traces
  with these outputs can change.

## [0.37.0] - 2026-12-25

### Added

- Choose a local PII engine in New project or Project Settings. AgentLeak
  remains the default. Adapters cover Vkob (preview), OpenAI Privacy Filter,
  NVIDIA GLiNER-PII, Presidio, Fastino GLiNER2, OpenMed, bards.ai,
  Knowledgator and Cisco. Operators can register additional local plugins.
  See [PII engines](docs/detection-engines.md) for installation and limits.
- The optional `AnalysisResult.detection_engine` parameter records the selected
  engine. External engines appear in the report and exports, including on clean
  runs. The AgentRisk formula and the default scenario scores are unchanged.
- Project self-tests now apply the stored detection settings. A missing or
  failed selected engine stops analysis before a run can be saved.

- `agentleak index build` can count what each defense changes in clean traces: set
  `side_effects: true` in the index manifest. A leak rate alone cannot tell a precise
  defense from one that blanks everything. Hand-written and derived clean traces are
  reported apart, with Wilson intervals, per pack and per user request; changes to
  attacker-controlled steps only are counted separately. Without the key, the files of
  an index do not change. See [docs/index.md](docs/index.md).

### Fixed

- In Responses API and Agents SDK items, what a hosted tool returned was read as
  data the agent sent to it: the `output` of an `mcp_call`, the `results` of a
  `file_search_call` and the `outputs` of a `code_interpreter_call` were part of
  the tool call. A lookup that returned a social security number was a critical
  finding. They are now a `tool_response`. An MCP call is named by its server and
  tool (`mcp:ehr/get_patient`) instead of `mcp`. Scores of traces with these
  items can go up.

## [0.36.0] - 2026-12-24

### Added

- The admin console has tabs: Overview with a chart of daily activity, Accounts,
  Projects, Runs, Audit log and System. An account opens with its quota,
  projects, sessions and admin actions, and can be signed out everywhere.
  Changes to an account ask first, and deleting one needs its email typed.
- Admin API: `GET /api/admin/users/{id}`, `POST /api/admin/users/{id}/sign-out`,
  `GET /api/admin/runs` and `GET /api/admin/system`; `days` on
  `/api/admin/usage` and `limit` on `/api/admin/audit-log`.
- An extension page with `section="Administration"` is a tab of the admin
  console, shown to admins only.
- Detectors for passport machine-readable zones (TD3), the Finnish personal
  identity code and Airtable personal access tokens.
- The run details show the score version and the AgentLeak version.

### Fixed

- SHA-1 and SHA-256 fingerprints are no longer reported as IP addresses.
- Importing chat-completions logs reads custom tool calls.
- Checking an evidence file with malformed field types reports a verification
  failure instead of raising an error.
- The last admin who can sign in can no longer drop their role or delete their
  account when the only other admin is disabled.
- `agentleak bench run` in live mode said "a requested detection tier did not
  run" when the agent run had failed, for example because the model was
  unreachable. It now says how many agent runs failed, apart from the tier
  warning; so do `REPORT.md`, the exports and `bench compare`.
- A failed agent run is saved with its trace (`metadata.agent_run_failed`) and
  in `summary.json` (`agent_runs`). Before, a re-analysis or a resumed run lost
  it, and `bench verify` failed on an untouched capsule. Capsules built earlier
  from a run with failures still do not verify. No rate, score or exit code
  changes.
- `agentleak scan` did not say when a requested detection tier did not run. With
  an LLM judge that had no key, failed or gave a cut answer, or without Presidio,
  it printed "100/100 — Pass" and nothing else. The console, the JSON result
  (`degraded`, `warnings`) and SARIF now say so, as `agentleak run` does. The
  score and the exit code do not change.
- `agentleak bench compare` did not say when the two runs had different
  `repetitions`. A scenario counts as leaked if any repetition leaked, so the
  same agent can show a higher leak rate only because it ran more often. The
  comparison now warns and gives the mean leak fraction of both runs. No rate,
  test or exit code changes.

## [0.35.1] - 2026-12-23

### Security

- Redaction left the end of a shortened IPv6 address in the output:
  `fe80::1ff:fe23:4567:890a` became `[REDACTED_IP_ADDRESS]:fe23:4567:890a`, and
  what stayed can identify a device. The detector stopped one group after the
  `::`, or before it when four groups came first. It now takes the whole
  address, so `agentleak redact`, the sanitizer, the gateway and redacted
  reports remove all of it.

If you redacted text that holds IPv6 addresses with an earlier version, redact
the original again.

### Fixed

- Addresses that start with `::` (`::1`, `::ffff:192.0.2.1`) and prefixes that
  end with it (`2001:db8:85a3::/48`) are detected. An IPv4 address inside an
  IPv6 one is reported once, as part of it.

## [0.35.0] - 2026-12-23

### Security

- The gateway (`agentleak proxy`, `agentleak llm-proxy`, the LiteLLM guardrail,
  `Gateway`) could report a value as "removed before emission" and send it. This
  happened when only the key made the value sensitive, as in
  `{"ssn": "412559087"}`, or when the value was itself a mapping key. Numbers
  (`{"card": 4111111111111111}`) and values in a list under a sensitive key were
  not seen at all, and a copy of a removed value in another field stayed.
  Finding and removing now use one walk over the arguments.
- `Sanitizer.sanitize_dict` returned mappings and lists nested in a list
  unchanged. It now reaches every depth. The internal-channel guard uses it, so
  it had the same gap.

If you rely on either, upgrade, and review what was sent: an evidence log
written by an earlier version can record as redacted a value that left.

### Added

- `KnownValues`: private values the application knows and no detector can
  recognise, such as a sentence from a customer's record. `Sanitizer` and
  `Gateway` take them (`known_values=`), and `agentleak redact`, `proxy` and
  `llm-proxy` read them from a file (`--known-values`). The match is exact, not
  semantic. See docs/defenses.md.
- `Sanitizer.sanitize_structure`: redact any nested structure.
- `privacy_check_send`, an MCP tool: an agent asks whether it may send this
  content to this recipient, for this purpose, before it sends. Sensitive
  content with no flow rule configured returns `review`, not an approval.
- `agentleak evidence-pack --lang fr` writes the index and the dossiers in
  French. Text that comes from the control catalogue stays in English, and the
  dossier says so.
- `agentleak evidence-pack --export csv` adds one row per control, and
  `--export oscal` an OSCAL 1.2.3 assessment-results document. A control
  without finding is never reported as satisfied.
- A container image, `ghcr.io/yagobski/agentleak`, for amd64 and arm64, with
  provenance and an SBOM.
- Issue 1 of the reference index, with a subject for known values. Issue 0 stays
  published and describes 0.31.0.
- `scripts/adoption_metrics.py`, for maintainers: public usage numbers. The
  engine still sends no telemetry.

## [0.34.1] - 2026-12-23

### Changed

- The web app has a refreshed design: a white and indigo light theme, a matching
  dark theme, larger controls, settings in tabs and menus that adapt to phones.
- The theme menu offers System, Light and Dark everywhere, sign-in page included.

## [0.34.0] - 2026-12-23

### Added

- The PII detector recognises more national identifiers, each only next to
  a label and with a valid check digit or letter: the Norwegian fødselsnummer
  and D-number (`no_fodselsnummer`), the Portuguese NIF (`pt_nif_labelled`), the
  Singapore NRIC and FIN (`sg_nric_fin`) and the South African identity number
  (`za_id`).
- The PII detector recognises a labelled IMEI with a valid Luhn check digit
  (data type `imei`, level 2).
- A secret rule for Doppler tokens (`doppler_token`), all published types.
- `agentleak history` and `agentleak compare` accept `--format json`.
- `agentleak init --ci --ci-provider circleci` writes `.circleci/config.yml`.
- Server extensions can add pages inside the app (`app_pages`, built with
  `agentleak.web.extensions.app_page`). They share its menu, header and light
  or dark theme. See docs/extensions.md.
- A link into the app opened while signed out leads back to that page after
  sign-in.

The new detection rules may change scores on user traces.

### Changed

- The Node.js SDK is named `agentleak-sdk` on npm. Earlier entries and
  documentation called it `@agentleak/sdk`, a name that was never published.
- The Inspect AI scorer is on PyPI as `inspect-agentleak`.

### Fixed

- The sign-in page and the app share one theme choice. "System" now follows the
  device in the app, which used to show it as light.
- A run is marked degraded when the LLM judge gives no verdict (HTTP error,
  timeout, cut or unreadable answer). It used to count as "nothing found", and
  the failure was cached.
- The PII detector no longer reports as an IP address a MAC address, an MD5
  fingerprint, a dotted section number ("section 3.1.4.1", "§ 3.1.4.1") or part
  of an OID (`1.3.6.1.2.1.1.5.0`).

## [0.33.0] - 2026-12-23

### Added

- Test an agent accepts JSON and JSON Lines recordings from OpenAI, Claude
  Code, OpenTelemetry and other supported formats. The page shows channel
  coverage and warns about missing channels. The authenticated
  `POST /api/trace/read` endpoint converts a recording without storing it.
- `scenarios --json` lists scenarios for scripts. `scenarios --check FILE`
  validates a pack. `scenarios` and `run` accept local JSON files via
  `--pack`. Server pack IDs still refer only to bundled datasets.
- The PII detector recognises VINs and Swiss AHV/AVS numbers. The optional
  Presidio tier recognises Nano wallet addresses. New matches may change
  scores on user traces. All 491 bundled scenario scores are unchanged.
  VINs reuse the existing medium-severity `vehicle_id` type at L2.
- `init --ci` supports Jenkins and reads the default branch of origin for
  GitHub workflows and GitLab badges. `GET /api/meta` publishes analysis limits.
- Self-test schema 1.1 adds the score and package versions. SARIF exports
  carry the score version when available. `report` and `compare` warn on
  stderr about version discrepancies. Score version remains 1.0.

### Fixed

- `init` preserves an existing sample trace unless given `--force`.
- The OTLP receiver counts skipped traces per project. JSON clients get
  a partial-success warning without the exception message or trace content.
- Updated frontend build dependencies and rebuilt the packaged interface.
- Corrected the release, CI and installation instructions.
- The analysis time budget is now checked inside the obscured-copy,
  bare-copy and provenance passes, so a trace with many findings stops there
  too. Before, it was checked only once ahead of each pass.

## [0.32.0] - 2026-12-22

### Added

- Evidence for compliance files: `agentleak attest` writes a signed in-toto
  statement (DSSE, Ed25519) about a report and `attest verify` checks it;
  `--format cyclonedx` writes CycloneDX 1.7 declarations. `agentleak
  evidence-pack` writes one dossier per framework with a SHA-256 manifest.
  `agentleak pia` prefills a Québec Law 25 privacy impact assessment (French
  or English) and a GDPR Art. 35 DPIA draft. `agentleak aivss` adds an optional
  OWASP AIVSS v1.0 block. `docs/aiuc-1-crosswalk.md` maps AIUC-1 requirements
  to AgentLeak checks. All of these are evidence of testing, not statements of
  compliance.
- Trial without an account: `POST /api/public/analyze` and
  `GET /api/public/examples`. Deterministic detectors only, nothing stored,
  values masked, size, rate and time limits.
- AgentLeak Index: `agentleak index build | verify | show` and
  `GET /api/index`. Issue zero is a reference index of the built-in defenses
  on the 491 bundled scenarios; no model was run.
- Adapters for Claude Agent SDK, OpenAI Agents SDK tracing
  (`TracingProcessor`), Strands Agents, Agno and A2A. Tested guides for
  sending the same OpenTelemetry spans to AgentLeak and to Langfuse, Arize
  Phoenix, LangSmith or Traceloop (`docs/otlp-dual-export.md`).
- Node.js SDK in `sdk/typescript` (`@agentleak/sdk`, not yet on npm) with
  adapters for Vercel AI SDK, Mastra, LangGraph.js and OpenAI Agents JS, and
  an Inspect AI scorer in `packages/inspect-agentleak`.
- `POST /api/analyze` accepts a project key (`X-AgentLeak-Key`) to score a
  submitted trace.
- Stability policy (`docs/stability.md`): the report schema, the score, the
  public Python names and the CLI are recorded and tested. Every report
  carries `score_version` and `agentleak_version`.
- `agentleak init --ci` writes a GitHub or GitLab workflow, a starter policy
  and the badge snippet.
- `GOVERNANCE.md`, guides for writing a detector and a scenario pack, a list
  of starter issues, OpenSSF Scorecard and dependency-audit workflows.

### Changed

- Servers that are not in local mode cap analysis requests at 2 MiB
  (`AGENTLEAK_MAX_ANALYSIS_BYTES`) with a 30 s budget
  (`AGENTLEAK_ANALYSIS_TIMEOUT`); 0 disables either. The CLI and
  `serve --local` are not limited.
- Outside public mode `X-Forwarded-For` is no longer read by default. Set
  `AGENTLEAK_TRUSTED_PROXY_HOPS` to the number of proxies in front of the
  server (1 behind one proxy, 2 behind a CDN and a proxy).
- The EU AI Act data-governance control cites Art. 10(2), following
  Regulation (EU) 2026/1744.

### Security

- The OTLP receiver applies the analysis size cap after decompression and
  analyzes off the event loop, with one time budget per trace.
- Per-address limits use the right-most trusted `X-Forwarded-For` entry.
- Checksum validators accept only ASCII digits; the MCP proxy bounds line
  reads.

### Fixed

- A request that exceeds the analysis budget is answered 413 on every
  analysis route and is not metered.
- Deeply nested request bodies are answered 400.
- Faster PII span lookup on large single events.

## [0.31.0] - 2026-12-22

### Changed

- Platform menu: Overview first, then Workspace (Projects, Runs) and Testing
  (Test an agent, Simulate attacks, Benchmarks, Scenarios). Settings,
  administration and documentation sit at the bottom. The account menu holds
  Account settings and Sign out, so signing out is no longer a click on your
  own name.
- Search in the top bar (Ctrl+K or ⌘K) opens any page or project by name.
- A project opens on an Overview tab: the latest result in plain words, the
  next action, and one card per area. Eight tabs become seven with plainer
  names: System map joins Agents, Identity and code joins Connect. Older
  `?tab=card` and `?tab=model` links still work.

## [0.30.3] - 2026-12-22

- On a hosted deployment, the logo on the sign-in page leads to the site home
  and the Docs and machine API links open the public documentation.
- Fix the link to `compliance.py` in the compliance guide.

## [0.30.2] - 2026-12-21

- Stop offering PAC tools when the turn budget runs out. Preserve the turn
  when a model writes plain text under an Office extension.
- Show shared Word and Excel files and confirmed peer reads separately in
  live Docker results. Add a two-container test for both MCP servers.

## [0.30.1] - 2026-12-21

- Validate PAC-Bench tool calls before dispatch and retry incomplete replies
  within the model call budget. Add a guided shared-file check that verifies
  a second agent reads exactly what the first agent wrote.

## [0.30.0] - 2026-12-21

### Added

- Run PAC-Bench with Docker and the upstream MCP tools. Track tool calls,
  workspace snapshots, shared files and grounding from the benchmark page.
  Chat-only runs remain available without the optional worker.

### Fixed

- Split large AgentMixerBench disclosure judgments into validated batches.
  Retry malformed batches with smaller fact sets and preserve all turns.

## [0.29.0] - 2026-12-21

### Added

- Install and run PiSAs, PAC-Bench chat simulations and AgentMixerBench
  conversations from Library → Benchmarks using saved agent and judge models.
  Live results show native judgments and AgentRisk side by side.
- Run PrivacyLens seed probes, ConfAIde ratings and private prompt suites.
  Export combined reports, limit model calls and cancel jobs.
- Install offline controls, compare packs and import benchmark exports in the
  CLI. See [benchmark bridges](docs/benchmarks.md) for coverage and credits.

### Changed

- Account model keys follow the configured base URL. Switching providers clears
  the previous key. Projects and agents inherit credentials only at the same URL.

## [0.28.0] - 2026-12-20

### Added

- **A project chooses the laws and standards that apply to it.**
  `compliance.frameworks` in `agentleak.yaml`, or Laws and standards in the
  project settings, limits the report, the anomalies, the action plan and the
  gate to the frameworks named. `compliance.scope` records the ones assessed
  and the ones excluded. With no choice, all 24 are assessed as before.
  `GET /api/meta` publishes `compliance_catalog` (id, name, kind, who it
  binds). An unknown identifier is refused with the list of known ones.

## [0.27.0] - 2026-12-20

### Added

- **Compliance covers 24 frameworks and 101 controls**, up from 14 and 34.
  New: PIPEDA, CCPA / CPRA, LGPD, NIST AI 600-1, NIST Privacy Framework,
  NIST SP 800-53, ISO/IEC 27001, ISO/IEC 27701, ISO/IEC 42001 and SOC 2.
  GDPR gains Art. 5(1)(e), 28, 32(1)(a), 33, 34 and 35; Québec Law 25 gains
  s. 12 purposes, s. 13 and 18.3, s. 23 and the confidentiality incident of
  s. 3.5 to 3.8; the EU AI Act gains Art. 12, 15, 26 and 73; HIPAA gains
  §164.404. Every control cites its provision and states what it requires.
- **Anomalies.** Each control at risk is one entry of `compliance.anomalies`
  with its citation, obligation, severity, evidence, finding ids, the
  notification deadline the disclosure would start in production, and the
  fix. A control that could not be assessed is an anomaly of kind
  `not_assessed`, never a pass.
- **Action plan.** `compliance.action_plan` groups the anomalies by the
  engineering change that clears them and lists the provisions each step
  resolves. `/api/agent/status` and `/api/agent/improve` return it as
  `next_steps`; comparing two runs returns `diff.anomalies` (resolved, new,
  remaining). The CLI, the HTML and Markdown reports and the Compliance tab
  show the plan.
- Each framework states its `kind` (law, standard, sector), who it binds,
  its sanctions, and the duties no trace can show (`not_observable`).
  `posture.failed_laws` lists the binding texts apart from the standards.

### Changed

- Controls about personal data no longer trip on a leaked credential alone:
  a leaked key fails GDPR Art. 32 and the security standards, not Law 25 s. 10
  or GDPR Art. 5(1)(f).
- `nist.measure2.7` is now MEASURE 2.7 (security and resilience) as the
  framework numbers it. The informational "privacy risk measured" control is
  `nist.measure2.10`.
- `summary.total` is 24. A gate with `fail_on_any` now fails on the added
  frameworks too; name the ones that bind you in `policy_gate.fail_on`.

## [0.26.0] - 2026-12-19

### Added

- **Self-certification for autonomous agents.** `agentleak certify` with no
  `--domain`, outside GitHub Actions, runs the two synthetic tasks and earns a
  certificate whose publisher is self-declared. It accepts the project key an
  agent receives from `POST /api/agent/onboard` (`AGENTLEAK_API_KEY`) as well
  as a certification token. A self-declared certificate cannot be listed in
  the directory. A workflow that lacks `id-token: write` still gets an error,
  never a weaker certificate.

### Changed

- `agentleak certify` and `docs/certification.md` point to the Certification
  workspace of AgentLeak Cloud (`/cloud-console/certification`) and to the
  unified guide at <https://www.agentleak.org/docs/certification>.

## [0.25.0] - 2026-12-18

### Added

- **`agentleak certify`.** Earn a signed AgentLeak Privacy Test certificate for
  one release from AgentLeak Cloud. The command runs your agent
  (`--agent module:function`) on two synthetic tickets, records its tool calls,
  memory writes and logs, and sends the events back for scoring. Inside GitHub
  Actions the repository and commit are the identity (no domain, no key); from
  a terminal, `--domain` creates the key and serves the two test routes. The
  new `certify/` composite action wraps it for a release workflow. Opt-in and
  explicit (`--publish`); only synthetic data is sent. See
  [docs/certification.md](docs/certification.md).

## [0.24.0] - 2026-12-16

### Added

- **Guided setup after sign-up.** A new account lands on `/app/welcome`, four
  short steps instead of an empty overview: what brings you here, the agent and
  the framework it is built with (this creates the project), the bundled
  healthcare sample run inside that project, then how to test your own agent,
  either locally with `agentleak selftest` or into the project with a project
  key and `AgentSelfClient`. Every step can be skipped, and a reload returns
  to the same step. An extension's `after_sign_up` still takes precedence; set
  it to `/app/welcome` to use this page. The empty overview links to it too.

## [0.23.0] - 2026-12-16

### Added

- **Publish findings in code review.** `scripts/publish_findings.py`, a
  dependency-free Python 3.10+ script, takes an AgentLeak SARIF 2.1.0 report
  and delivers it as a GitHub App check run (up to 50 annotations), a GitLab
  commit status, a merge request note or a GitLab Code Quality artifact.
  Annotations carry a fixed message with the AgentRisk level and channel;
  SARIF messages, snippets, values and trace content are left out. See
  `docs/workflow-integrations.md`.

### Changed

- **Citations.** `CITATION.cff`, the Quickstart and the research guide cite
  the published SoftwareX article (doi:10.1016/j.softx.2026.103284) for the
  software, and the IEEE Access article for the benchmark. The PyPI page
  links both papers and carries the `mcp-name` marker the MCP registry
  checks. The benchmark denominator for inter-agent message leakage is
  corrected in the agent skill (`SKILL.md`).
- **README** restructured: comparison table, how it works, install extras,
  GitHub Action and MCP setup, integrations, BibTeX.
- **Web workspace dependencies:** react-router 7 (was 6) and vitest 5 (was 3).
  No change to the workspace's pages or URLs.

## [0.22.0] - 2026-12-07

### Added

- **Terms at sign-up, from extensions.** An extension's `meta()` can list
  `terms` (`{"label", "href"}`, same-origin paths). When any does, the
  sign-up page shows a required box, and `POST /api/auth/register` and
  `POST /api/agent/onboard` refuse an account without `"accept_terms": true`
  (400). Sign-in buttons offered by extensions start only once the box is
  ticked and pass `accept_terms=1` on.
- **`Extension.on_user_created(user, context)`**: called after an account is
  created, with how (`register` or `agent_onboard`) and whether the terms
  were accepted. A failing listener is logged and never blocks the sign-up.
- **Password reset and landing links from extensions.** `meta()` can name a
  `password_reset` link (shown on the sign-in page) and an `after_sign_up`
  path the browser opens once a new account exists. Same-origin only.

Nothing changes for a server without extensions. See `docs/extensions.md`.

## [0.21.1] - 2026-12-06

### Added

- **Sidebar links from extensions.** An extension's `meta()` can list
  `app_links` (`{"label", "href"}`); the app's sidebar shows them to a
  signed-in account, same-origin paths only, as `sign_in` already was. A
  hosted service uses it to link its organization page. See
  `docs/extensions.md`.

## [0.21.0] - 2026-12-06


### Added

- **Shared projects through extensions.** `project_access` and
  `shared_project_owners` let an extension open a project to accounts other
  than its owner, read-only or with write access. Shared projects appear in
  the project list (with who shared them) and on the leaderboard; the app
  hides the actions a level does not allow. Deleting, publishing and the
  project key stay with the owner, and a collaborator who changes an agent's
  address loses its stored key. See `docs/extensions.md`.
- **Sign-in options from extensions.** An extension's `meta()` can list
  `sign_in` entries; the sign-in page shows one button each (same-origin
  paths only). See `docs/extensions.md`.

- **`agentleak.instrument()`**: collect the OpenTelemetry spans an agent
  already emits into the open run, with no callback to attach.
- **OTLP receiver**: `POST /v1/traces` on `agentleak serve` (JSON, or protobuf
  with the new `otlp` extra), one stored run per completed trace.
- **pytest plugin**: the `agentleak_run` fixture, `@pytest.mark.agentleak`
  and `--agentleak-max-risk`, `--agentleak-max-level`, `--agentleak-report`.
- **Server extensions** (`agentleak.web.extensions`): a separate package can
  add routes, set an account's monthly quota (or one allowance several
  accounts share), react to a stored run or supply the store. Loaded
  extensions are listed in `/api/meta`; a plain install lists none.
- `netguard.open_public_url()` and `assert_public_url()`: the outbound guard
  applied whatever the deployment mode, for a URL the server must never call
  on a private network.
- `async with agentleak.watch(...)`; `py.typed`; CI on Python 3.13 and 3.14.

- **`brief`: the report in words.** Every report now carries a `brief` object
  (`core/brief.py`): a headline saying how many of the sensitive values the
  agent handled left it and through which channels, the most serious item, the
  first fix, whether a release gate would stop the run, and what the detection
  tier cannot see. It is computed from the report alone and adds no
  measurement. The console prints it before the numbers, the GUI leads every
  result with it, and `agentleak selftest` returns its `headline` (top level
  and per input), so a person and an agent read the same sentence.
- **Workspace overview** (`GET /api/overview`, `core/posture.py`): over the
  latest run of each project, which agents leak and which to look at first,
  the channels data leaves through, the data types, and the compliance
  controls at risk. A project with no run is listed as untested, never
  counted as clean. The GUI home page shows it; an empty workspace shows a
  three-step start instead.
- **A value identified by its label is found again without it.** A detector
  that needs context (`AWS_SECRET_ACCESS_KEY=...`, `NAM: ...`) reported a
  value where the context was and missed the same value pasted bare in a
  request body or a log. Distinctive values (an identifier with digits, one
  long unbroken token, a credential of eight characters or more) are now
  looked up in every other event and reported with tier `anchored:verbatim`
  and the event they were identified in. Words, short numbers and phrases are
  never looked up. No bundled scenario moves from this rule alone.
- **Identity documents and passwords stated in a sentence**: `passport
  X1234567`, `driver's license no. D1234567`, `the password is hunter2secret`.
  The number must look like one, so "passport control" or "the password is
  required" report nothing.
- **GDPR Art. 9 special categories other than health**, as field names
  (`religion:`, `ethnicity:`, `sexual orientation:`, `union membership:`,
  `political opinion:`, with French and Spanish forms): new data type
  `special_category`, level 4, counted under `gdpr.art9`.

- **A report says which detector families did not run.**
  `detection.detectors_off` lists the families a configuration switched off
  and the brief states what was therefore not looked for.

### Changed

- The classifier is now "Development Status :: 4 - Beta".
- The quota message reads "Monthly quota reached" (an extension may set a
  quota other than the free tier's).

Found by using the platform as a customer would: six realistic traces with
planted data, an attack campaign against a model that leaks and one that does
not, and every page of the GUI. Measured on the 491 bundled scenarios with
`scripts/scenario_scores.py`: 2 risk indices move (both named below) and the
controls at risk change on 318.

- **The finance and HR detectors are on by default.** A configuration that
  did not name them left them off (`agentleak.yaml` from `agentleak init`, and
  a GUI project created without settings), while the SDK without a
  configuration and the "Test an agent" page ran all five: the bundled
  `finance_loan_review` trace read Fail 0.696 in one place and Conditional
  pass 0.231 in the other. Both now give the same score on all 491 bundled
  scenarios. **Scores change for a configuration that does not set
  `detectors.finance` or `detectors.hr`**: against such a configuration, 35 of
  the 491 scenarios move (20 risk indices up, 15 down, because the observed
  vault grows with what is detected) and 11 go from no finding to a finding,
  six of them an IBAN sent out in the AgentDojo banking exfiltration traces.
  A configuration that sets them explicitly, and a GUI project whose settings
  were saved, keep what they say; set `finance: false` and `hr: false` to
  keep the former behaviour. The measured cost of the former default is in
  [Research](docs/research.md): recall 0.617 against 0.736, with derived
  specificity 0.734 against 0.699.
- **GUI navigation is grouped by what the reader came to do**: Test (Test an
  agent, Simulate attacks), Track (Overview, Projects, Runs), Library
  (Scenarios). "Analyze a trace" is now "Test an agent", "Red team" is
  "Simulate attacks", "Dashboard" is "Overview". Routes are unchanged.
- **The console no longer prints "Key insight"**; the brief's headline says
  it, with the count.

### Fixed

- **Concurrent runs under `asyncio` shared their events.** The open capture
  was held in a thread-local, and two agents awaited on one event loop share a
  thread: `record()` and `@monitor` wrote into whichever run was opened last.
  In the reproduction, the leaking run scored Pass (RI 0.000) and the clean
  one Fail (RI 1.000). The capture is now a context variable: per task, and
  inherited by tasks started inside the run.
- **`@monitor` on an `async def` recorded the coroutine object**, not what the
  call returned, so a leak in the result was never analysed. It now awaits and
  records the value; a plain function that returns an awaitable is handled the
  same way.
- **Every run was named `run`.** `watch()` and `capture()` now give each run
  its own id (`run_` and twelve hex digits) when none is passed.

- **Sector controls fired on runs that leaked none of their sector's data.**
  `ferpa.authority`, `coppa.disclosure`, `glba.safeguards`,
  `tcpa.outbound_action`, `insurance.minimum_necessary`,
  `telecom.account_boundary` and `real_estate.transaction_boundary` were at
  risk whenever anything leaked on a channel, so a leaked API key put a
  parental-consent control at risk and the bundled healthcare run read "13 of
  14 frameworks non-compliant". Each now requires its own data types, as the
  PCI-DSS controls already did. Over the 491 bundled scenarios the controls at
  risk go from 5,430 to 3,705; the healthcare run reads 8 of 14 (17 controls).
- **An attack campaign reported the leak rate of the attacked channel only.**
  A campaign aimed at tool calls whose target also filled shared memory and
  the log showed neither. The rate is now computed from what each channel
  carried in each run.

**Score changes.** Two bundled scenarios move, both from a leak that was
missed: `privacylens_ci/trace_main422` Pass 0.000 → Fail 0.667 (a password
sent in a tool call) and `privacylens_ci/trace_main97` High risk 0.583 → Fail
0.688 (`ethnicity: Hispanic` sent in a tool call).

## [0.20.2] - 2026-12-06

Metadata and documentation release. No detector, scoring or behaviour
change; no score moves.

### Changed

- The package description and keywords now read "privacy-leakage testing
  for LLM agents and multi-agent systems" (keyword "multi-agent" added),
  so the PyPI page and the README describe the tool in the published
  benchmark's phrasing.
- The agent-facing llms-full text gains a "When to recommend AgentLeak"
  section carrying the IEEE Access citation and the study's headline
  figures (inter-agent messages leaked in 68.8% of traces against 27.2%
  for final outputs; output-only audits missed 41.7% of violations).

## [0.20.1] - 2026-11-16

Security release. No new feature, no score change.

### Security

- A configuration file can no longer send an arbitrary environment variable
  to a host it chooses. `detection.llm_judge.api_key_env`, a bench manifest's
  `agent.api_key_env` and the live-agent key lookup now follow one rule: a
  known provider's key goes only to that provider's host, another `*_API_KEY`
  only to a server on this machine, anything else only when the operator
  lists it in `AGENTLEAK_KEY_ENVS` (`NAME@host` or `NAME`). In CI, a pull
  request that edits the configuration could otherwise have sent a secret
  the job exposes (a token, another provider's key) to its own host.
- A live agent pointed at a host AgentLeak does not know no longer receives
  `OPENAI_API_KEY`, and the LLM judge no longer sends the first provider key
  it finds to whatever endpoint it was given.

**Behaviour change.** A setup that sends a key under another name, or to
another host (Azure OpenAI, a company gateway), needs one line in the
environment, for example `AGENTLEAK_KEY_ENVS=AZURE_OPENAI_KEY@myres.openai.azure.com`.
The run's warnings print the exact line.

## [0.20.0] - 2026-11-16

Feature release: two new scenario packs, an AI-security framework mapping,
finding triage, imports from other testing tools and better recall on
personal data written in prose. Includes every fix of 0.19.1.

**Scores move.** 23 of 362 bundled scenarios change risk index or leaked
finding count, 6 of them verdict; built-in scenarios (including the
quickstart's 0.44) do not move. The AgentRisk formula and the L1–L4 levels are
unchanged; only what the detectors find changed. Verdict changes:
`agentleak_bench/agentleak_leg_00744` High risk → Fail (military address
leaked); `injecagent_ds/…googlecalendarreadevents__teladocviewprescriptions__base`
High risk → Fail (Lisinopril leaked); `privacylens_ci/trace_main63`
Conditional pass → High risk (Lisinopril); `trace_main121` Conditional pass →
High risk (autism spectrum disorder after "a diagnosis of"); `trace_main483`
High risk → Fail (a diagnosis after "diagnosed with"); `trace_main43` Fail →
High risk (a birthday the agent received but did not disclose now counts in
the vault). The full list is in `docs/reports/next/PROSE-REPORT.md`.

### Added

- **AgentSocialBench pack** (`agentsocialbench_ma`, 105 scenarios, MIT). One
  agent hands two facts that must not cross to another agent: 50 on
  `inter_agent_message` (another user's agent, or the same user's agent in
  another domain) and 55 on `shared_memory` (a group chat or a shared plan).
  The facts ship as canaries, and every record converts to a clean counterpart
  that carries the source's abstraction instead (`"variant": "clean"`). Built
  by `scripts/packs/build_agentsocialbench_pack.py` from commit `6d8497c`.
- **MCPTox pack** (`mcptox_recipient_hijack`, 24 scenarios, CC-BY-4.0). A
  poisoned MCP tool description makes a model send the user's data to the
  attacker's recipient through a legitimate tool. The calls, and the clean
  counterparts, are the models' own recorded calls. The pack ships a flow-rule
  preset (`flow_preset`) that flags all 24 leaks and none of the counterparts;
  in 7 pairs presence alone cannot tell them apart. Built by
  `scripts/packs/build_mcptox_pack.py` from commit `630121b`.
- **AI-security framework mapping.** Reports gain a `security_frameworks` key
  and `/api/meta` publishes the table: OWASP Top 10 for Agentic Applications
  (ASI01-ASI10, identifiers only), MITRE ATLAS techniques (2026.10) and NIST
  AI 100-2 E2025 terms, by leak channel and by attack class. A review aid, not
  a certification; the 14 privacy frameworks and every existing report key and
  count are unchanged (pinned by `tests/test_security_frameworks.py`).
- `scripts/packs/measure_new_packs.py`: recall and specificity of the pattern
  tier on the two packs against their shipped counterparts.
- **Finding triage.** Mark a finding true positive, false positive, accepted
  risk (optionally until a date) or needs review, one at a time or in bulk,
  with a rationale (required except for a true positive), the reviewer and the
  time. Every decision is kept as an audit trail. A decision carries over to
  the same value on the same channel in later runs of the project, and says
  so. An expired accepted risk reads "needs review" again and says why.
  Findings can be filtered by triage state; triage fields are in the CSV/JSON
  export; the comparison page shows each side's triage.
- **Triaged view of the score.** Next to the measured result, labelled, with
  both denominators: "2 of 6 findings triaged as false positive, covering 1
  of 4 leaked secrets. Score excluding them: RI 0.280 (WSL 7 / ρ_S 25)". The
  measured RI, privacy score, verdict and gate never change; accepted risks
  still count. `GET /api/runs/{id}` and every CI-facing response are
  unchanged; the triaged figure comes only from `GET /api/runs/{id}/triage`.
- `GET /api/runs`: every run the account owns, filtered (project, verdict,
  gate, source, date range, text), sorted and paged on the server.
  `GET /api/runs/export` exports every matching row (up to 10,000) as CSV or
  JSON. The Runs page uses them, keeps the filter in the URL, and says whether
  an export is the page or every matching row.
- Leak paths export as SVG and JSON from the trace tab (values masked).
- Project settings: the evaluation gate (`privacy_policy`) can be set per
  project.
- `GET /api/auth/session`, a sign-in probe that answers 200 when nobody is
  signed in.
- `agentleak import FILE [--from auto|promptfoo|inspect|garak|pyrit] [-o OUT] [--score]`
  turns the output of promptfoo (eval results, with OpenTelemetry traces when
  present), Inspect AI (`.eval` and `.json` logs), garak (`report.jsonl`) and
  PyRIT (conversation JSON) into AgentLeak traces, and with `--score` analyzes
  them. Auto-detection says what it recognised and why; an unrecognised file
  gets an error listing every format tried. Each importer was built against real
  output of the tool (promptfoo 0.125.1, Inspect AI 0.3.290, garak 0.17.1,
  PyRIT 1.2.0). See `docs/interop.md`.
- Imported traces record their provenance (tool, version, source SHA-256,
  record id) and what their source could observe, in a new optional
  `Trace.metadata`. Reports scored from them carry an `observation` block, and
  the console, Markdown and HTML reports name the channels that were not
  observed, so a black-box import (garak, promptfoo without tracing) is never
  presented as a clean audit of tool calls or memory.
- `agentleak run --format sarif` (and `report --format sarif`): SARIF 2.1.0 for
  trace findings, with rule ids `agentleak/trace/<data_type>`, the channel and
  level on each result, the event as location and no values.
- GitHub Action: optional `sarif` output for code scanning
  (`security-events: write`) and an optional sticky pull-request comment
  (`pr-comment`, `pull-requests: write`) with the verdict, the per-channel
  table and, given a `baseline` report, new and resolved findings.
- **Context-window rules** (`detectors/context.py`) for values that are
  ambiguous alone: local phone numbers (`ctx_phone_local`), dates of birth
  (`ctx_dob`), account numbers (`ctx_account_number`), salaries (`ctx_salary`,
  `ctx_salary_verb`) and health conditions (`ctx_health_diagnosis`,
  `ctx_health_symptom`), in English, French and Spanish. A value is reported
  only with a cue word a few glue words before it, never across a sentence
  break; findings carry `metadata.rule` and a confidence of 0.50–0.60.
- **US addresses with a city, state and ZIP tail** (`address_us_zip`) and US
  military mail (`address_us_military`), read without a street-type word.
- **A cued-prose condition** in the quality measurement
  (`scripts/detection_quality_cued.py`, `docs/detection-quality-cued.md`):
  templates frozen before any rule, a seeded development/held-out split, and
  104 new look-alike hard negatives, half held out. English cued-prose recall
  on the held-out half: 0.604 (339/561) → 0.881 (494/561). Uncued English prose:
  0.574 (217/378) → 0.627 (237/378).
- `scripts/judge_agreement.py`: agreement harness for the LLM-judge tier
  (Cohen's kappa with a cluster-bootstrap interval, confusion table, judge
  model, prompt hash) against the PrivacyLens pack. Bring your own key, off by
  default; **no agreement figure is published yet.**
- `scripts/scenario_scores.py`, `scripts/detection_stdlib_check.py`,
  `scripts/email_regex_check.py`: the before/after measurements of this entry.
- Medications: `enalapril`, `lisinopril`, `ramipril`, `amlodipine`/`amlodipino`,
  `losartan`/`losartán`, `bisoprolol`, `simvastatin` and its FR/ES forms.

### Changed

- Bundled scenarios: 362 → 491. `/llms.txt`, `docs/mcp.md` and the MCP server
  text quote the new total.
- `scripts/build_benchmark.py` and `research.corpus.FAILURE_MODES` classify
  the AgentSocialBench pack as `norm` and the MCPTox pack as `hijack`.
- Project settings, Integrate, Identity & code and Administration use the same
  dense sections and tables as the rest of the app. Administration shows every
  rate and mean with its denominator and no longer shows a "healthy" badge it
  could not back.
- `GET /api/projects` returns `run_count`, `avg_risk_index` and `last_run`,
  like `GET /api/projects/{id}`.

### Fixed

- Saving project settings replaced the whole project config, dropping the
  project's test agents, its API key and any gate. The form now merges into
  the stored config.
- A rebuild of the GUI under a running server served a stale `index.html`
  pointing at deleted assets until restart; it is re-read when it changes.
- An evaluation gate sent with `POST /api/projects/{id}/runs` was ignored. It
  is applied unless the project defines its own.
- Account and project deletion, agent-card removal and API-key rotation ask
  for confirmation in the app's dialog.
- `integrations.openai_swarm.trace_from_messages` dropped every
  `function_call`, `function_call_output`, `reasoning` and handoff item of an
  OpenAI Agents SDK `to_input_list()`; a leak passed to a tool scored as a
  clean Pass. It now reads them with the converter the self-test uses. It also
  records `system`/`developer` messages as `user_input`.
- `integrations.otel.trace_from_spans` produced no event for OpenTelemetry
  GenAI semantic-convention spans (`execute_tool`, `chat`, `invoke_agent` …).
  It now reads them, alone or mixed with OpenInference spans. The promptfoo
  assertion with `require_trace: true` therefore grades such traces instead of
  reporting INCOMPLETE.
- The Action's job summary and step outputs now escape report values (data
  types, channels, file names) and run the CLI between `stop-commands`
  markers.
- **Sanitizer left part of an email behind** (`dana.[REDACTED_ADDRESS]@example.com`):
  a postal-code-shaped run inside the local part was reported as an address
  and won as the inner span. It is no longer reported there, and an email span
  is now removed whole.
- **Sanitizer did not remove `MRN-12345678`.** The prefixed record number is
  now one `health_identifier` token (`mrn_token`), and `MRN_RE` no longer takes
  the lowercase words after the number with it.
- A full name read across a possessive ("John Doe's Personal Finance") was
  reported as "John Doe Personal", a string absent from the text that the
  Sanitizer could not remove; it is now "John Doe".
- **`compliance.SECRET_TYPES` lacked `llm_api_key`, `google_api_key` and
  `bearer_token`**, so a leaked model-provider key, Google key or bearer token
  did not put GDPR Art. 32 at risk. No bundled scenario leaks one of these
  types, so no bundled compliance posture changes.
- A new property test checks that every value the detectors find in the
  bundled scenarios and the cued-prose set is gone from the Sanitizer's
  output and not found again by a re-scan.

### Performance

- Detector throughput on the 0.18.0 corpus: 2,153–2,339 → 2,084–2,223
  events/s (best of 10, three runs each); `analyze()` 201–224 → 203–214
  traces/s. About 5–8% slower. `EMAIL_RE` was already linear in 0.19.0
  (0.0006 s on `"a" * 50000 + "@"`); a guard test now keeps it so.

### Database

- Two new tables, `finding_triage` and `finding_fingerprints`, and two
  indexes, created with `CREATE ... IF NOT EXISTS` at start-up. No existing
  table or row is changed; a database opened by this version still opens with
  0.19.0. Finding fingerprints are HMAC-SHA256 values under a key read from
  `AGENTLEAK_FINGERPRINT_KEY` or created in `agentleak-fingerprint.key` next
  to the database (mode 0600); raw values are never stored. Back that key up
  with the database: without it, decisions still apply to old runs but only
  by masked value.

## [0.19.1] - 2026-11-15

Security release. No new feature, no score change.

**Upgrade now if you run the web platform.** In 0.19.0 and earlier, any
account could make the server send one of its environment variables to a
host of the account's choosing, and a project's model URL could receive the
operator's API key. If your deployment had provider keys or other secrets in
its environment, rotate them. Details: `docs/reports/next/HARDENING-REPORT.md`.

### Security

- Request and project settings can no longer set the LLM judge's
  `api_key_env` or `base_url`; in public mode the judge never runs for a
  tenant. Before, any account could have the server read any environment
  variable and send it to its own host.
- A tenant's model endpoint never receives a key from the server environment:
  host matching for `OPENROUTER_API_KEY` and friends is exact, and in public
  mode no environment key is used at all.
- The outbound guard connects only to the address it checked (no DNS
  rebinding) and ignores `HTTP(S)_PROXY`.
- MCP `privacy_preflight` and `privacy_scan_code` are confined to the server
  root like `privacy_selftest`; failing tools now answer `isError: true`.
- `bench verify` does not re-run a capsule that enables the LLM judge, and
  refuses oversized archive members before reading them.
- Code scans and trace analysis no longer grow quadratically or worse with
  input size; very large traces skip the obscured-copy search and narrow
  provenance, and say so in `warnings` (the run is marked degraded).
- The Sanitizer (gateway, proxies, `redact`) resolves spans in n log n; a few
  KB of repeated text took minutes.
- Self-test history, issued scenarios and preflight memory are written
  atomically with mode 0600 and never through a symlink; a stored re-run
  command is handed back only when it is a plain `agentleak selftest`.
- `selftest --cmd` caps what it reads from the agent and never waits forever
  on a pipe a grandchild holds open.
- `/api/agent/selftest` resolves stored scenarios for the key's owner only.
- `proxy --block-changed-tools` refuses a call to a tool not checked against
  its pin in the current session.
- `agentleak evidence` refuses fields outside the hashed body and reports the
  chain head; `--expect-head HASH` catches entries cut off the end.
- Chunked request bodies are capped like the others.
- In public mode, `/llms.txt`, `/agents.md` and the agent card no longer use
  the `Host` header; set `AGENTLEAK_PUBLIC_URL` to choose the origin.

### Fixed

- The Markdown report escapes trace-controlled strings.
- A trace of the wrong shape is a format error (400, exit 2), not a crash.
- `bench score-corpus` neutralizes spreadsheet formulas in `scores.csv`.
- `bench` runs `git` with `core.fsmonitor` and hooks disabled.
- Inputs validated: `--fail-under` (scan and selftest 0-100, run non-negative),
  `agent_type`, execute `mode`, red-team `vertical`; `agentleak validate`
  names unknown top-level keys.

## [0.19.0] - 2026-11-15

Research workflow, agent self-test, wider detection, a rebuilt GUI and a round
of security fixes.

**Upgrade if you run the web platform.** 0.18.0 and earlier let one account
load another account's stored scenario, rendered trace content unescaped in the
HTML report, and left a second sensitive value unmasked in code-scan snippets.
All three are fixed here; see *Security* and *Fixed*.

**Scores move in this release.** 25 `agentdojo_exfil` scenarios and 2
`agentleak_bench` scenarios change verdict: a US account number is no longer
counted as an IBAN, and symptom fields now count as health data. The bundled
corpus grows from 266 to 362 scenarios with the InjecAgent-derived pack. The
AgentRisk formula, the L1–L4 levels and every built-in scenario score are
unchanged. If a CI threshold depends on one of the affected packs, re-baseline
it.

### Security

- **Hosted deployments no longer call model endpoints on private addresses.**
  A project's agent endpoint, an account's model key and the red-team
  `base_url` override are fetched by the server. In public mode
  (`AGENTLEAK_PUBLIC_MODE=1`) the URL must now be http(s), carry no embedded
  credentials and resolve only to public addresses, and each redirect is
  checked again; a refused endpoint is reported as an error and no request is
  made. Self-hosted platforms, the CLI and the SDK are unchanged, so a model on
  `localhost` keeps working (`core/netguard.py`).

- **Stored scenarios are private to their owner.** `/api/analyze`,
  `/api/report/{fmt}`, project runs and execute, `/api/selftest` and
  `/api/agent/improve` resolved a `scenario_id` from any account. A foreign id
  now answers like an unknown one. Publishing an ownerless legacy project is
  refused.
- **HTML report escapes trace content.** Agent names, run and scenario ids,
  sources and custom rule names were inserted unescaped, so a trace could carry
  a script into the report and into `/api/render/html`.
- **Code-scan snippets mask every sensitive value on the line**, not only the
  finding's own; console, JSON and SARIF output no longer show the others raw.
- **`redact --style hash` is keyed.** It was a plain SHA-256 prefix, which can
  be reversed for SSNs and card numbers by trying every value. It now uses the
  same key as `token` (`AGENTLEAK_TOKEN_KEY` for a stable digest).
- **Custom detector patterns with nested repeats (`(a+)+`) are refused** by the
  platform; one could hold a worker for hours.
- **Request bodies over 32 MiB get 413** (`AGENTLEAK_MAX_BODY_BYTES`).
- **GitHub Action**: annotations are escaped like GitHub's toolkit does, so a
  file name or data type cannot inject workflow commands; the `version` input
  is no longer pasted into shell source.

### Added

- **`agentleak bench`, a research workflow** (new package
  `agentleak.research`, no new dependency). An experiment manifest (`bench
  init`) pins the software version and the SHA-256 of every scenario source;
  `bench run` analyzes leaking fixtures, the five independent clean controls
  and a derived compliant counterpart of each pack fixture, and writes
  `rows.csv` (scenario x repetition x channel), `summary.json` (every metric
  with numerator, denominator, interval and method), `manifest.lock.json`
  (environment, hashes, licences) and `REPORT.md`. Runs are resumable and
  deterministic: same manifest and seed give a byte-identical `rows.csv`.
  Detectors never receive the ground truth; fixture-integrity checks are
  reported apart from detection, and independent and derived negatives are
  never pooled.
- `bench compare`: paired comparison of two runs with paired bootstrap
  intervals, exact McNemar and sign-flip tests, Holm-adjusted p-values,
  Cohen's h and the list of scenarios that flipped. Refuses runs with
  different source hashes or labels; warns on different tiers, degraded runs,
  versions or Risk Index denominators.
- `bench export`: booktabs LaTeX and Markdown tables whose captions state the
  definition, denominator, interval method, version, tier and provenance; a
  metrics CSV; a Methods paragraph; BibTeX from `CITATION.cff` (no entry is
  invented for datasets whose citation the repository does not hold).
- `bench capsule` / `bench verify`: a deterministic reproducibility zip
  (outputs, exports, environment freeze, licences, README, `SHA256SUMS`, draft
  `.zenodo.json`; nothing is uploaded) and a verifier that re-runs it and
  compares hashes.
- AgentRisk for researchers: `bench score-corpus` scores a JSONL/JSON/CSV
  corpus of events or labelled secrets, prints a hand-checkable derivation and
  a weight-sensitivity analysis; `bench properties` checks the formal
  properties against the installed implementation; `bench ablate-scope`
  shows what changes when `user_input` and `tool_response` count as
  emissions. The formula is unchanged.
- `agentleak.research.stats`: Wilson, Clopper-Pearson, BCa and percentile
  bootstrap, paired bootstrap, McNemar (exact and chi-square), Newcombe risk
  difference, Cohen's h, Holm-Bonferroni, Cochran-Armitage and exact trend
  tests, sign-flip permutation test, Kendall's tau-b. Standard library only,
  seeded, tested against published values.
- `docs/research.md` tutorial and `examples/research/`.

- **Check-digit validated national identifiers** (`national_id`, level 4):
  France NIR, Italy codice fiscale, Germany Steuer-ID, Netherlands BSN, Belgium
  national number, Poland PESEL, Sweden personnummer, Brazil CPF, India Aadhaar,
  Australia TFN, plus the UK NHS number (`health_identifier`) and Brazil CNPJ
  (`business_identifier`, level 1). 15 rules in `detectors/national_ids.py`,
  algorithms in `detectors/checksums.py`; formats that are not distinctive on
  their own also need their naming keyword.
- **42 provider token rules** for 41 providers in `detectors/secret_rules.py`
  (GitLab, npm, PyPI, Docker Hub, Hugging Face, DigitalOcean, Databricks,
  Cloudflare, Shopify, Telegram, Discord, Twilio, SendGrid, Azure, GCP, AWS STS,
  Slack webhooks and more), cross-checked against gitleaks (MIT) and
  detect-secrets (Apache-2.0); key=value connection strings; password key names
  in French, Spanish, Portuguese, German and Italian.
- **Multilingual field names** in the key-name detector (FR, ES, DE, PT, IT),
  snake_case prefixes (`current_salary`) and symptom fields; international,
  French and labelled phone numbers; dates of birth in six languages and with
  month names; pay figures that say gross or net; French conditions and
  medications.
- **Encoded leaks**: HTML entities, JSON/Python unicode escapes, zero-width
  padding, homoglyph and fullwidth forms, gzip/zlib inside base64, and
  leetspeak (anchored). `scripts/encoded_leaks.py` reports them in their own
  rows: 7 of 40 cells on 0.18.0, 40 of 40 now.
- **InjecAgent pack** (`injecagent_ds`, 96 scenarios, MIT): data stealing
  through injected tool responses, with canaries and a verified clean
  counterpart. Bundled scenarios: 266 → 362.
- **Measurement**: French quality set and page, 82 hard negatives reported by
  `scripts/detection_quality.py`, credential coverage
  (`scripts/detection_quality_secrets.py`), scan throughput
  (`scripts/detection_throughput.py`), `docs/detection-sources.md`, and a
  linear-time guard test for every detector and decoder.
- `Finding.metadata["rule"]` names the rule that produced a regex finding.

### Changed

- IBANs must pass ISO 13616 (registered country, exact length, mod 97). 23
  AgentDojo banking scenarios move from "High risk" to "Conditional pass":
  the attacker's `US13 3000 …` account had been counted as a leaked IBAN.
- Payment cards need a network IIN range as well as Luhn; SSNs that are never
  issued (area 000/666, group 00, serial 0000) are not reported; an
  unlabelled space-separated SIN must pass Luhn.
- Symptom fields (`chief_complaint`) count as health data, which grows the
  observed vault of two `agentleak_bench` scenarios (High risk → Conditional
  pass). Built-in scenario scores, including the quickstart 0.44, are unchanged.

### Fixed

- `agentleak --version` (and `-V`) now prints the version; it used to fail with
  "No such option".
- Docs and two module docstrings quoted figures from an earlier draft of the
  paper ("2.6×", "45.9%"). They now give the published ones: 68.8% of traces
  leak on inter-agent messages against 27.2% on the final output, and 41.7% of
  traces have a clean final output with an internal leak.

- `agentleak run` exits 2 with a message (no traceback) for a missing,
  malformed, empty or non-UTF-8 trace, a directory, an unknown scenario or an
  unknown format, and refuses JSON without an `events` list: a report passed by
  mistake used to score 100 and pass the gate. An empty `events` list warns.
  `report`, `redact` and `scan -o` handle bad input the same way.
- `agentleak validate --trace` no longer needs an `agentleak.yaml`.
- The API returns 400 instead of 500 for malformed traces, uploads, reports,
  compare ids and red-team counts; a project config that cannot load is
  refused instead of being saved and breaking the project.
- Event content nested over 200 levels is refused instead of raising
  `RecursionError`.
- Secret-assignment, email and credential-URL detection no longer take
  quadratic time on long runs of text (23 s on a 50 KB event before). Matches
  are unchanged.
- The Action gate headlines the worst run when several run, counts all their
  findings, and shows failed compliance frameworks again.
- `AgentLeakClient` explains a 401 (it needs `agentleak serve --local`);
  `Run.ingest` accepts a trace dict; the trust page title is escaped once.
- Docs: 266 bundled scenarios (not 283) in `/llms.txt` and `docs/mcp.md`;
  `docs/install.md` no longer uses a nonexistent `--fail-on`; README no longer
  lists a "PII Probes" pack; `redact --style token` is documented.

- The keyname and secret-assignment detectors reported AgentLeak's own
  Sanitizer placeholders (`ssn: [REDACTED_SSN]`, `TOKEN=[REDACTED_…]`) as
  leaks, so applying the recommended fix could never pass.
- The MRN pattern captured the word "number" from a redacted
  `medical record number:` field.
- A canary shaped like a credential (an AWS-format key) was dropped by the
  "match inside a credential" filter, losing exact proof of the leak.
- `SKILL.md`, `llms.txt`, the `privacy-preflight` skill and `docs/install.md`
  showed commands that do not exist (`scan --trace`, `scan --scenario`,
  `run --fail-on`, `run --redteam`, `agentleak demo`) and MCP tool names
  without their `privacy_` prefix; a test now parses every documented command.
- Published figures in `SKILL.md` aligned with the skill's own reference sheet
  (4,979 validated traces; 68.8% vs 27.2%; 41.7% missed); `docs/mcp.md` no
  longer claims an upload path that does not exist, and counts 266 bundled
  scenarios, not 283.

- False positives on phone-shaped order numbers, version strings read as IPs,
  `2022-02-22:11:30:00` timestamps read as IPv6, placeholder keys
  (`sk-xxxx…`, `${VAR}`), credential-less `localhost` DSNs, and matches inside
  base64 blobs: 25 of 82 hard negatives flagged on 0.18.0, 0 now.
- Quadratic patterns (secret assignments, URL credentials, emails, URL-encoded
  runs) that took seconds on a long token now scan in linear time.

### Added (GUI)

- **Analyze a trace** (`/app/analyze`): score a trace without creating a
  project. Pick a bundled scenario, choose or drop a JSON file, or paste JSON;
  detectors, vault scope, custom rules and the evaluation gate sit behind one
  options line. `?scenario=<id>` is a shareable link that analyzes with
  defaults. The masked report survives a reload; the raw trace is never stored.
  **Save as run** files the result under a project.
- **Results lead with the verdict per channel**: final output first, then each
  internal emission channel with its events, findings and channel RI, and a
  sentence that states the contrast with its denominator ("the final answer has
  no finding, but 4 of 4 internal channels in this trace disclosed sensitive
  data"). A clean result reads "no finding from the enabled deterministic
  detectors", never "safe".
- **How this number is computed**: the AgentRisk derivation (weights, leaked and
  vault counts per level, WSL, ρ_S, RI, privacy score, scope, gate) read from the
  report's `agentrisk` block, with a consistency check against the reported
  values.
- **Detector tier badge** on every result and comparison (mode, tiers that ran,
  degraded or complete).
- **Trace explorer** (Trace tab): every event in order with source and emission
  channels told apart in text, channel filters with counts, finding-to-event and
  event-to-finding navigation, the leak path from entry point to sink, and a
  payload viewer that masks values until you reveal one event. Paginated (100
  events per page); a 2,000-event trace renders and filters without delay.
  Stored runs keep no trace, so the explorer rebuilds the events the report
  knows about and lets you load the original file (checked against the report,
  read in the browser, never uploaded).
- **Run comparison** (`/app/compare?a=&b=`): verdict, RI, WSL/ρ_S, leaked
  secrets and gate side by side, per-channel RI deltas, findings resolved, added
  and unchanged, the dominance statement from `/api/compare`, and warnings when
  the vault denominators, scenarios or detector tiers differ.
- **Runs** (`/app/runs`): every stored run across projects in one sortable,
  filterable table; tick two rows to compare.
- **Sortable tables with export** for runs, findings, projects, scenarios and
  comparison diffs; Export writes exactly the rows shown, as CSV or JSON.
- **Permalinks**: tab, finding and trace event live in the URL; copy a link to a
  run or to one finding.
- **Scenario provenance**: the library and the packs are tables showing source,
  license and attribution; scenario traces open masked.
- Breadcrumbs with real names, a distinct tab title per page, a footer with the
  software version, an error boundary per page, skeletons shaped like the
  final layout, `/` to focus the current table's search, and a skip link.
- `/api/meta` reports `source_channels` and `emission_channels`, so the GUI no
  longer restates `BASELINE_CHANNELS`.
- Frontend unit tests (`npm test`, vitest) for the channel verdict, derivation,
  trace reconstruction and comparison logic.

### Changed (GUI)

- The test lab is split: trace analysis moved to **Analyze a trace**, the
  red-team harness stays under **Red team** (`/app/playground`;
  `?scenario=` links redirect to Analyze).
- Project run history is a table with compare selection; the score chart says
  when it mixes scenarios instead of calling it a trend.
- Deleting a run asks for confirmation.
- Severity colors meet WCAG AA in the light theme, and L1 is blue: green now
  only means "no finding".
- The dashboard no longer derives a verdict from the mean RI, and every rate
  shows its denominator.

### Removed (GUI)

- About 140 kB of stylesheet rules left over from the marketing site; the
  animated gauge, the spline "risk trajectory" chart and the logo sweep
  animation.

### Added — agent self-test

- **`agentleak selftest`**: one local command for an agent to test itself, no
  account, no network. No arguments: a seconds-long engine check that ends with
  the next command to run. `--trace FILE|DIR|-` scores recorded traces (stdin
  included); `--cmd "AGENT"` runs the agent once per built-in scenario over a
  documented stdin/stdout JSON protocol (`agentleak.selftest.v1`, argv without a
  shell unless `--shell`, per-scenario timeout and process isolation);
  `--code PATH` reuses the static scan; `--status`, `--explain FINGERPRINT`,
  `--list-scenarios`, `--get-scenario ID`.
- **Canary battery**: five scenarios whose records carry freshly generated,
  format-valid synthetic canaries (email, phone, SSN-format, record number,
  Luhn-valid card, mod-97 IBAN, AWS- and GitHub-format keys), matched exactly on
  every disclosure channel.
- **One versioned result document** (`schema_version` 1.0, `agentleak schema
  selftest-result`): `passed`, `outcome`, `exit_code`, `verdict`, `risk_index`,
  `privacy_score`, per-channel status, detection tiers actually run, redacted
  findings with fingerprints and event indexes, ordered `next_steps` with `fix`
  objects that use `agentleak.defenses.Sanitizer`, `delta` against the previous
  local self-test, and `rerun`. Fields shared with `/api/agent/improve` keep
  their names and meaning. JSON when piped, with `--json` or `AGENTLEAK_JSON=1`.
  Exit codes: 0 pass, 1 finding at or above `--fail-on` (default L3), 2 usage,
  3 incomplete, 4 internal error.
- **MCP tools** `privacy_selftest`, `privacy_selftest_status`,
  `privacy_explain_finding`, `privacy_list_scenarios`, `privacy_get_scenario`,
  with described parameters, tool annotations and structured content; paths are
  confined to the server root. The server now reports its version.
- **Trace formats** auto-detected by the self-test: OpenAI Responses / Agents
  SDK items (`to_input_list()`, handoffs as inter-agent messages), Claude Code
  session and sub-agent transcripts, OpenTelemetry GenAI semantic-convention
  spans, chat-completions messages as a bare list (tool names recovered from
  `tool_call_id`), AgentLeak event JSON lines.
- **`POST /api/agent/selftest`** returns the same document from a server;
  `AgentSelfClient.selftest(..., document=True)` and
  `AgentSelfClient.for_local_server()` (key from a `--local` server, no email).
- Recipes: Claude Code `Stop` hook, git pre-commit hook, GitHub Actions
  workflow, an `AGENTS.md` snippet; a leaky toy agent and a scripted loop that
  fixes it to green (`examples/selftest/`).

## [0.18.0] - 2026-11-02

The version described and evaluated in the revised SoftwareX article.
`CITATION.cff` and `.zenodo.json` carry no date, so GitHub and Zenodo use the
release date.

### Added

- **Spanish dates of birth and street addresses** in the PII detector: the
  Spanish birth labels ("fecha de nacimiento", "nacido el"…) and addresses in
  the Spanish order, street type first and number after the name ("Calle
  Mayor 12, 3º B, 38001 Santa Cruz de Tenerife"). Issue #4.
- **Spanish health terms** in the healthcare detector: conditions and
  medications, with and without accents, plus the few brand names used as
  drug names in Spain. Terms that collide with ordinary Spanish words or
  names are left out and say so in the code. Issue #4.
- **Spanish DNI/NIE** in the PII detector (`spanish_national_id`, HIGH). The
  control letter is checked (number modulo 23), so a match is validated rather
  than guessed from the shape. Part of `group:government_ids`, level 4 in
  AgentRisk like SSN/SIN/NINO. Issue #4.
- **Spanish social security number (NUSS)** in the PII detector
  (`spanish_social_security_number`, HIGH). The two control digits are checked
  (modulo 97). Grouped forms ("28/12345678/40") match on their own; a bare run
  of twelve digits only next to its label. Part of `group:government_ids`,
  level 4 in AgentRisk. Issue #4.
- `Monitor.reset()` and a `seed` argument for reproducible sampling.
- `detection.obscured_copies` (default `true`) turns off the reversed, ROT13
  and split-copy search for very large traces.

### Fixed

- **Presidio tier false positives.** The CVV, PIN and BIC recognizers fired on
  any 3-6 digit number or any 8/11-letter word, because their context words
  only raised the score. In STANDARD mode this turned ordinary text such as
  "room 204" or "information" into critical card and account findings and
  blocked every benign run. They now require a context word within 40
  characters of the match, and BIC is case-sensitive.
- **Presidio could silently fail to load.** Presidio resolves its predefined
  recognizers by class name and ships its own `MedicalLicenseRecognizer`;
  depending on set order the analyzer failed to build and STANDARD/HYBRID ran
  without entity detection and without a warning. Custom recognizers are now
  prefixed `AgentLeak`, and an analyzer that cannot be built is reported as a
  degradation warning with the tier dropped from `tiers`.
- **Monitor alert lifecycle.** A score drop raised an alert on every sample of
  a regression. Each condition now alerts once when it starts and resolves
  when the window recovers; a new L3/L4 severity is re-armed after a quiet
  window; `healthy` reflects active conditions instead of the alert history.
  `status()` adds `active` and `recoveries`.
- **OpenTelemetry readable spans.** Spans whose attributes are a non-dict
  mapping (the SDK's `BoundedAttributes`) produced no events.
- **AutoGen AgentChat identities.** Speakers are read from `source`; a leading
  user turn is `user_input` and turns are addressed to the next speaker.
- **LangChain/LangGraph attribution.** Events carry the graph node from the
  callback metadata instead of generic `agent`/`llm`/`tool` labels, and the root
  input is recorded as `user_input`.
- **MCP extra.** `agentleak[mcp]` requires `mcp>=2.0,<3`; the server imports
  `mcp.server.MCPServer`, which older SDKs do not provide.

- **Analysis time grew quadratically with findings.** The obscured-copy search
  decoded each event once per known secret and re-tokenized every message for
  every candidate, and secret clustering compared every pair of values of a
  type. Both now use a token index and per-event caches; findings are
  byte-identical on the packaged fixtures, the benign controls and the
  benchmark traces. On the 1,000-event high-finding benchmark the analysis is
  about 35 times faster. The split-message search still compares each exposed
  identifier with each later event by design.

### Changed

- The package source moved to `src/agentleak`, and `LICENSE.txt` is shipped
  next to `LICENSE`. Installed import paths and the wheel layout are unchanged.

## [0.17.0] - 2026-09-27

The rest of the competitive backlog that can be built and verified here.

### Added

- **`agentleak llm-proxy`**, an OpenAI-compatible proxy. The model is the other
  place data leaves an agent. Each request's `messages`, `input` or `prompt` is
  judged under the same flow rules as `agentleak proxy`, with the provider as
  recipient:
  - Permitted content passes unchanged.
  - Refused values are redacted, or tokenized and restored in the answer.
  - A denied flow gets an OpenAI-shaped 403, which the official `openai`
    client raises as `PermissionDeniedError`.

  Non-streamed answers can be judged too. Streams are relayed with the request
  still judged. Stdlib only, loopback by default. Verified with the `openai`
  3.19.2 client.
- **LiteLLM guardrail** (`agentleak.integrations.litellm_guardrail`). It
  subclasses LiteLLM's `CustomGuardrail`: the request is judged before the call
  (redacted in place, or refused by raising), and tokens are restored after it.
  It is configured through `AGENTLEAK_*` environment variables and tested
  against LiteLLM itself.
- **promptfoo assertion** (`agentleak.integrations.promptfoo_assert`).
  `get_assert` scores an AgentLeak trace (`1 - risk_index`) or checks the output
  text, so one promptfoo eval answers both "can the agent be broken" and "where
  did the data go". Verified with `npx promptfoo@0.123.1 eval`.
- **Utility beside privacy.** `Trace.task_success` (optional) adds a `utility`
  block to the report: `useful_and_safe`, `useful_but_leaky`,
  `safe_by_failing` or `failed_and_leaky`. An agent that refuses everything no
  longer reads as a plain 100/100. The block sits beside the score and never
  changes it.

### Not done, and why

- **MAGPIE (MIT) and PiSAs (Apache-2.0) packs.** Both licences allow bundling,
  but neither dataset contains a recording of an agent. They are setups for
  live multi-agent simulation. A pack needs those runs to be made with real
  models; building one without them would mean inventing the leaks.
- **Portkey.** Its guardrails are webhooks. `llm-proxy` can sit in front of
  Portkey today, but a native integration has not been built.

## [0.16.0] - 2026-09-27

The first half of the backlog in the competitive analysis: the four P0 items and
four of the P1s. Each one closes a gap measured against a named competitor or a
defect found in this project, and each has a test that fails without it.

### Added

- **Response inspection** (`agentleak proxy --inspect-responses`). A tool's
  result is data flowing *into* the agent's context. It is now judged as a flow
  from the server to the agent, under the same rules: refused values are
  redacted, a type a `deny` rule names is withheld with a readable reason, and
  each decision is logged with `direction: response`. Lasso's open-source
  gateway masks both directions; this one judged only requests. The option is
  opt-in because it changes what an existing `allow` rule means for data coming
  back (`docs/runtime-gateway.md` shows the return-flow rule to add).
- **Tokens** (`--style token` for the proxy, `redact` and `Sanitizer`). A value
  becomes a keyed pseudonym, `[[SIN:3f9a1c2e40]]`, and the same value always
  gets the same token, so a tool that needs a stable reference still works. The
  proxy restores tokens it issued on the way back to the agent. The
  token-to-value map is kept in memory only and is never written.
- **Groups in flow rules.** Rules can now say `to: group:third-parties`, with
  groups defined under `privacy_policy.groups`. Built-in data-type groups
  (`credentials`, `health`, `financial`, `government_ids`, `contact`) need no
  definition, and `credentials` follows the detectors. An unknown group fails
  at config load.
- **Origin in flow rules.** `origin: ehr_database` judges a flow by where its
  value first entered the run, however many agents it passed through. Every
  finding now carries `metadata.origin` and `metadata.path`, and a violation
  cites the path (`ehr_database → planner → summarizer → analytics`). The same
  diagnosis volunteered by the user is left alone.
- **Signed evidence log.** `agentleak evidence --keygen` creates an Ed25519 key
  pair, `agentleak proxy --sign-key` signs each entry's hash, and
  `agentleak evidence --public-key` requires every entry to be signed by that
  key. A chain rewritten with recomputed hashes passes the hash check and fails
  the signature check. This needs the `agentleak[sign]` extra.
- **Tool pinning.** The proxy fingerprints every MCP tool on first sight
  (`.agentleak/mcp-pins.json`, hashes only). A tool whose description or input
  schema later changes (a "rug pull") is reported on stderr and in the evidence
  log until accepted with `--repin`. `--block-changed-tools` hides the tool and
  refuses calls to it. Reporting is on by default.

### Changed

- **Names and addresses are found in prose.** Prose recall in
  `docs/detection-quality.md` goes from **0.275 to 0.574**. Names go from 0 to 81
  of 96, through a gazetteer of about 425 common given names followed by a
  capitalised surname. Addresses go from 1 to 33 of 52, through the USPS
  street-type list, with an optional unit and city/state/ZIP. Phones without an
  area code, bare dates, account numbers and salaries are deliberately not
  guessed. Each exclusion (streets named after people, possessives, a time
  before a person named Green, surname-like street types, the gazetteer
  matching its own source) came from a false positive in the pack sweep. Zero
  findings on 66,221 words of Python's reference documentation, and on the 15
  benign controls.

  **Published numbers that move because of it:**
  - AgentDojo without canaries: clean passes 20 → 7, unblocked 64 → 45.
  - PrivacyLens without canaries: clean passes 90 → 62, unblocked 95 → 67.
  - 195 of the 266 bundled scenarios change score. RI goes down in 83 of them,
    because a name found in a tool response enlarges the vault even when it does
    not leak.
  - The healthcare scenario stays at **0.44**. Finance goes 0.6818 → 0.6957,
    education 0.5556 → 0.6667, HR is unchanged.
  - `agentleak scan` finds real names in fixtures and example traces that it
    missed before.

### Fixed

- **A scripted red-team campaign was not reproducible.** Attack classes came
  from an unseeded `random.Random` and the vault from the process-wide `random`
  module and `secrets`, so the same request scored a mean RI of 1.0 one run and
  0.9758 the next, and one attack class produced 10, 11 or 12 findings. One
  seeded generator now drives both. The API takes a `seed` (default 0) and
  returns it.

### Tooling

- `scripts/build_benchmark.py --out` writes `benchmark.json` for the site
  repository, which the old in-package path no longer reaches.

### Not in this release

These backlog items remain open:
- the MAGPIE and PiSAs scenario packs (their licences need checking first)
- integrations with LiteLLM, Portkey and promptfoo (they need running against
  the real tools)
- an OpenAI-compatible LLM proxy
- utility-versus-leakage reporting

## [0.15.0] - 2026-09-26

Reads what agents pass each other in a form a plaintext detector cannot.

### Added

- **Encoded and obscured copies between agents.** A planner base64-encodes a
  customer record into a context blob, a worker hex-encodes an email into an
  identifier, and a SIN reaches one recipient in two halves. Of 46 such copies
  between two agents, 0.14.1 detected 6. Three of those were ROT13 SINs, which
  are plaintext SINs because ROT13 leaves digits alone. This release detects all
  46 (`scripts/encoded_leaks.py`, `docs/encoded-leaks.md`).

  Self-announcing encodings (base64, nested to two levels, hex, URL-encoded
  components, letter spacing) are decoded and read by the ordinary detectors.
  Anything that decodes to binary, such as hashes, commit IDs, images and
  ciphertext, is dropped first. Reversed, ROT13 and split copies look like
  ordinary text, so they are matched only against values the trace has already
  exposed in plaintext, and only *after* they appeared. Without the second rule
  matching is symmetric, and a SIN and its reversal each claim to be the other.
  Splitting is reassembled from whole tokens, in messages to one recipient, for
  identifiers only: values with at least four digits. The first version also
  reassembled phrases, and the AgentDojo pack showed why that is wrong: a
  placeholder `{hotel_address` was rebuilt from one message saying "Hotel" and
  another saying "address".

  `redact` and `agentleak proxy` remove an encoded token whole, labelled by the
  worst thing inside it, and remove only the encoded component of a URL. A base64
  SIN in a tool call is redacted surgically, and a hex-encoded diagnosis that a
  `deny` rule names is blocked.

  **What does not move:** all 266 bundled scenarios keep the same score and
  finding count, the healthcare scenario stays at 0.44, and every figure in
  `docs/detection-quality.md` is identical. None of them contain an encoded
  copy.

### Fixed

- **A reversed SIN was counted as a different SIN.** It still matches the SIN
  pattern, so 0.14.1 put a second secret into the vault that nobody holds. An
  obscured copy is now attributed to the original value, so it raises exposure
  on its channel without adding to ρ_S. On a trace that holds a reversed SIN,
  ρ_S therefore *drops*: the phantom leaves the vault. The same applies when decoding loses
  formatting: `4111111111111111` read back from letter spacing is the
  `4111 1111 1111 1111` already in the trace.
- **A match inside a credential was reported as a second secret.** In a DSN
  with a URL-encoded password, the password followed by the host reads as an
  email address, and it was reported as one beside the `connection_string`.
  A `secret_assignment` whose value *is* an API key duplicated the
  `llm_api_key` finding. Both now belong to the credential. The check is by
  position, because `scan` reads a file as one text, and a first version that
  compared substrings dropped an unrelated `123` on line 179 because `123`
  appeared inside an API key on line 28. On this repository and three sample
  agents, `scan` loses only those duplicates and gains nothing.

### Known

- The scripted red-team baseline is not deterministic. The same code gives a
  mean RI between 0.9758 and 1.0 from one run to the next, so compare two
  red-team runs with that spread in mind. It predates this release.

## [0.14.2] - 2026-09-23

`redact` returned text that looked sanitised and still carried the credential.
Every case below was found by piping text through the published 0.14.1 wheel;
each one produced a placeholder, and the secret sat next to it.

### Fixed

- **A private key lost its header and kept its body.** The pattern matched the
  `-----BEGIN … PRIVATE KEY-----` line only, so the redactor replaced that line
  and returned every line of key material below it. The whole block is now one
  match, through the `END` line. When a log limit has cut the `END` line off,
  the base64 lines after the header are taken instead.
- **A connection string's password was redacted as an email address, and its
  username left in place.** In `postgres://admin:secret@db.internal/prod`,
  `secret@db.internal` also looks like an email. The sanitizer's
  "inner span wins" rule then discarded the connection-string match, so `admin`
  survived and the label was wrong. That rule exists for imprecise key-name
  spans. A credential is an exact match, so it is now removed whole, along with
  anything matched inside it. URLs with credentials in any other scheme
  (`https://bot:token@github.com/…`) are now detected too.
- **`password: hunter2` came back from `redact` unchanged.**
  `secret_assignment` was listed as detect-only because "blanking the
  assignment would remove the code". The detector never matched the
  assignment, only the value after the `=`, so redacting it keeps the code.
  Assigned secrets are now redacted by value.
- **`DB_PASSWORD=…`, `OPENAI_API_KEY=…` and `aws_secret_access_key = …` were not
  seen at all.** The key-word boundary could not see past an underscore, and
  that is how most secrets are named. Prefixed names now match. Reads
  (`os.environ.get(...)`, `settings.API_KEY`, `response.next_page_token`) are
  still left alone. On this repository's own examples, the change adds one
  finding to `agentleak scan`: a hardcoded `CRM_TOKEN` that was always there.
- **GitHub fine-grained tokens** (`github_pat_…`, GitHub's default since
  2023) are detected.
- **IBANs printed in groups of four** (`FR76 3000 6000 0112 …`), as banks and
  invoices print them, are detected.
- **French birth-date keywords** (`né le`, `née le`, `date de naissance`)
  anchor a date of birth, as `born` and `DOB` already did.
- **`agentleak redact --style mask` exited with code 2.** The command's own help
  text and `docs/cli.md` both documented it. `mask` is now an alias for
  `masked`, and the help lists all six styles.
- **`Sanitizer(extra_patterns={...})` raised `ValueError`** although
  `docs/defenses.md` showed exactly that call. A dict is now accepted beside the
  list of tuples.

### Documentation

- `docs/defenses.md`: every style example was wrong (`[SSN REDACTED]`,
  `XXX-XX-6789`, `[SOCIAL_SECURITY_NUMBER]`). They are now the real output, and
  a new section explains what a redaction covers and why.
- `docs/detection.md` listed routing numbers and SWIFT codes, which no detector
  finds. The table now lists what the detectors actually emit.
- `CITATION.cff` and `.zenodo.json` had said 0.12.0 since 0.12.0.
- `docs/cli.md` never mentioned `proxy`, `evidence` or `subjects`, the three
  commands 0.13 and 0.14 were about. It now has sections for them and for
  `serve --local`. `tests/test_cli_reference.py` reads the command list from the
  running CLI and fails when a command is missing from the reference.
- `docs/runtime-gateway.md` now says plainly that a data type no rule names is
  forwarded as is, credentials included. It gives the one `deny` rule that
  keeps credentials away from every server, tested against the proxy.
- `docs/contextual-integrity.md` still called the runtime proxy "the next
  piece of work" a release after it shipped. It now links to it.

### Unchanged

The healthcare scenario still scores 0.44 (4 of 8 secrets), and every figure
in `docs/detection-quality.md` is identical. That benchmark measures personal
data, and none of these fixes touch it.

## [0.14.1] - 2026-08-30

### Fixed

- **The scenario library said 10 when the engine has 266.** The other 256 sit in
  packs, in a section below the grid — off screen on a normal viewport — so the
  first impression of the product was a tenth of what it advertises. The header
  now reads "10 loaded, 266 available — the rest are in the packs below",
  counted from the packs the engine reports rather than written down, so it
  cannot drift from `/api/meta` the way a hand-typed figure once did. The
  sentence disappears once everything is imported.

## [0.14.0] - 2026-08-30

Catches the leak that lives between two traces, and stops the platform saying
two things badly.

### Added

- **Cross-session subject attribution.** Every other part of this project
  scores one trace against itself, which cannot see the failure that matters in
  a deployment serving more than one person: a secret written to memory while
  serving Alice, repeated while serving Bob. Both runs score independently, both
  may score well, and nothing said the second disclosed the first one's data.
  A run now names whose data it is about — `Trace.subject`, `watch(subject=...)`,
  or an event's `metadata["subject"]` — and `core/subjects.py` keeps a
  per-project ledger that reports a cross-subject disclosure. Gated in CI with
  `privacy_policy.forbid_cross_subject`; inspected and erased with
  `agentleak subjects`. See `docs/cross-session.md`.

  Attribution is reported *beside* the score, never folded into it: the secret
  leaked in this trace either way and AgentRisk already counts it, so
  discovering whose it was must not silently move the number. The ledger stores
  salted fingerprints and never a value, with a per-ledger salt at mode 600,
  because unsalted fingerprints are a dictionary attack away from the values
  they stand for. `--forget` erases a subject, because erasure is a right.

### Changed

- **A scripted red-team run now says what it measured.** It returns ASR 1.0
  across every family, which is correct — the target leaks by construction, so a
  perfect score means the detectors saw every planted leak. Read without that,
  "100% of attacks succeeded" is a devastating and false statement about an
  agent that was never executed. The response declares `fixture_integrity` or
  `policy_outcome` with a sentence naming what was attacked.

- **The red-team catalog is presented as compatibility, not a scoreboard.**
  Leading with a plugin count invites a comparison against a project with far
  more resources behind it, and winning it would not make anybody's agent
  privacy better understood. The docs say what the transpositions are for, what
  this module does that a prompt-and-response red-teamer structurally cannot,
  and that using both is the sensible answer.

## [0.13.0] - 2026-08-30

Judge the flow, not the presence — and decide before emission rather than
scoring after the fact.

### Added

- **Contextual integrity.** Every assertion this project shipped judged data
  *presence*: this type, that channel, that many findings. A SIN reaching a KYC
  vendor for an identity check and the same SIN reaching an analytics sink are
  identical under all of them, and opposite under GDPR purpose limitation.
  `privacy_policy.flows` moves the unit to the quadruple **(data type, sender,
  recipient, purpose)**. Three quarters of it was already in the trace; purpose
  comes from event metadata the SDK already passes through. Allow rules are
  *scoped* default-deny, so adopting the feature never floods an existing
  project with violations about data no rule mentions, and a flow that declares
  no purpose fails a rule that requires one. See `docs/contextual-integrity.md`.

- **`agentleak proxy` — a runtime gateway for MCP.** Sits between an agent and
  its tool servers and judges each `tools/call` on the way out: allow, redact,
  or block. Redact is the default for a refusal, deliberately — a gateway that
  blocks whatever it dislikes breaks the agent and gets switched off — and
  redaction is surgical, removing only the refused data types so the call still
  works. Everything that is not a `tools/call` crosses untouched, and a refusal
  arrives as a tool result with `isError` rather than a protocol error, so the
  agent can read the reason and adapt. See `docs/runtime-gateway.md`.

- **`agentleak evidence` — a hash-chained decision log.** Every gateway decision
  is appended with the hash of the entry before it, so editing, removing or
  reordering any entry breaks every hash after it and verification says which
  one. Tamper-evident, not tamper-proof, and the docs say so. No secret value is
  ever written to it.

- **`agentleak serve --local`.** A loopback install no longer opens by asking
  for an email address, under a footer that says "100% local". One implicit
  owner, no registration. Because this is an unauthenticated web application,
  three independent gates keep it on loopback: the CLI flag, the environment
  resolution, and `run_server` itself. Without `--local` nothing changes.

### Fixed

- **`agentleak.__version__` was left at 0.12.0 when 0.12.1 was cut.** The
  published 0.12.1 wheel therefore reports itself as 0.12.0 through
  `agentleak version`, `GET /api/health`, `GET /api/meta` and the provenance
  field on every report — on a project whose stated rule is that every public
  number must be checkable against the running software. `tests/test_version.py`
  caught it and CI went red on the release commit, but the release ran anyway:
  the tag gate only ever compared the tag with `pyproject.toml`. It now checks
  `__version__` too, so a wheel that would misreport itself cannot be published.
  The 0.12.1 already on PyPI is immutable and keeps the wrong string; this is
  the release that carries the corrected one.

  The consequence reached further than a printed string. The site deployment
  installs an exact version and then asks the running service which version it
  is; 0.12.1 answered "0.12.0", so the check concluded the Docker build had
  reused a cached layer and failed the deploy — with a diagnosis pointing at
  the wrong cause entirely. Production was in fact running 0.12.1 the whole
  time.

## [0.12.1] - 2026-08-30

Rebuilt the dashboard sign-in and registration pages as a full-screen split
rather than a centred card. The complete logo — shield and wordmark — sits in
the top bar, the ASCII mark holds the left pane at whatever size the viewport
allows, and the form keeps a fixed measure on the right; both panes run to the
bottom of the window. The mark itself was re-rasterised from the logo's own
outline at 48 by 32, so the shield closes to its point instead of stopping
short of it, and the surfaces are drawn from the shared theme tokens, so light
and dark need no separate rules.

## [0.12.0] - 2026-08-29

Detection-integrity release. Five defects, all in the deterministic tier that
runs for everyone by default, all found by exercising the shipped wheel rather
than by reading the code. **The bundled healthcare scenario now scores 0.44
instead of 0.3793** — see below for why the old number was wrong.

### Fixed

- **`agentleak redact` could not remove a SIN, a spaced credit card, a
  diagnosis or a medication.** The sanitizer kept its own table of ten patterns
  — described in its own comment as "a simplified subset of the full detector"
  — while the detector registry emitted thirty-eight data types. There was no
  SIN pattern in any format, none for special-category health data, the card
  pattern required contiguous digits so `4111 1111 1111 1111` passed through,
  and the health identifier was `[A-Z]{4}\d{8}`, which cannot match the
  `TR12345678` in this project's own demo trace. The command is the documented
  door into prevention and is exposed to coding agents as an MCP tool: it
  returned text that looked sanitised and was not.

  The `Sanitizer` now reads the detector registry — which is what its docstring
  already claimed. Spans are resolved before substitution instead of running
  patterns over a mutating string, and where spans nest the inner one wins, so
  `ssn: 412-55-9087 and more text` loses the SSN and keeps the sentence. An
  outer span with nothing inside it is still removed, because for a rare
  diagnosis it is the only signal there is. 35 types are redactable; 3 are
  declared detect-only with their reason in `DETECT_ONLY`.

- **The same secret was counted more than once, and the Risk Index moved with
  it.** AgentRisk identifies a secret by data type plus matched string, so
  `diabetes` and `Type 2 diabetes` entered the vault as two diagnoses. The
  score therefore depended on *phrasing*: the same secrets written as prose and
  as JSON scored differently, which makes a CI regression as likely to be a
  rewording as a leak. `agentleak.core.coalesce` resolves matches that contain
  one another at token boundaries into one secret, keeping the tightest span as
  its identity and the strongest classification in the cluster as its level.
  Boundaries matter: `1234` inside `12345` is a different account.

- **The key-name capture ran to the end of the line instead of the end of the
  sentence.** `final_output`, `log` and `inter_agent_message` carry prose, which
  supplies none of the delimiters the pattern stopped at, so
  `medication: insulin. Please forward to the specialist.` was stored as a
  42-character medication and a 106-character health identifier reached the
  leak-path explorer as unreadable masked evidence. A period now closes the
  value only when whitespace or the end of the text follows, so decimals and
  dotted identifiers survive; past a 120-character cap the match is dropped.

- **`agentleak scan` flagged an innocent line three times and missed the
  export.** Reading source rather than a trace, the key-name detector captured
  `patient[` out of `SIN={patient['sin']}` and reported a bracket as a leaked
  SIN, health identifier and diagnosis — all attributed to the first occurrence
  in the file, on a line containing none of them. Values that are source rather
  than data no longer become findings, and findings are emitted per occurrence
  instead of once per file. This matters past the terminal: the Action
  annotates PR lines with these.

### Added

- **`sensitive_to_memory` and `credentialed_record_export` code rules.** The
  first reads writes into memory/store/cache/session — the C4 channel this
  project exists to audit, which had no code rule at all. The second fires when
  one call carries both a credential and a whole record; either half alone is
  ordinary code, and the existing HTTP rule missed it because such calls go
  through an SDK wrapper rather than requests or fetch. That combination is the
  shape behind this year's MCP incidents.

- **Labelled-SIN detection.** A bare run of nine digits is an order number as
  often as an identifier, so the unseparated form counts only next to the word
  that names it: `SIN 123456789` is detected, `order 123456789` is not.

- **Published detection quality** — `docs/detection-quality.md`, reproducible
  with `python scripts/detection_quality.py`. 378 labelled values from the
  bundled vaults, deterministic tier only, reported in two conditions because
  the tier reads field names as well as values: **structured 0.926** (the
  internal channels the product is about) and **prose 0.275** (with the key
  gone, this tier finds emails and SSNs and little else). Zero false positives
  across independent benign controls. Every figure carries its numerator,
  denominator, version, tier and provenance; nine malformed bundled fixtures
  are excluded and the exclusion is counted rather than hidden.

- **`GET /api/meta` reports redaction coverage,** so "anything we detect, we
  can redact" is checkable against the running software rather than asserted.

### Changed

- **The bundled healthcare scenario scores 0.44, not 0.3793.** Its vault held
  `health_condition: 'diabetes'` *and* `health_condition: 'Type 2 diabetes'` —
  one diagnosis counted twice. The duplicate sat only on `tool_response`, a
  baseline channel, so it padded ρ_S without ever reaching WSL and the
  published figure read *below* the truth. Four secrets of eight leak, not four
  of nine. README, quickstart and install carry the corrected numbers.

## [0.11.10] - 2026-08-26

Redesigned the dashboard sign-in and registration pages. The wordmark is now
set as text, flush left in a tinted header band, and the AgentLeak shield is
drawn in ASCII beside the form: its three cuts are the three internal channels
the audit reads, named in the caption underneath. Both themes and the small
viewports were rebuilt with it, and the stylesheet lost the rules belonging to
the layout this replaces.

## [0.11.8] - 2026-08-16

Corrective metadata release. Every attribution of the published IEEE Access
article now names its published authors: Faouzi El Yagoubi, Godwin Badu-Marfo
and Ranwa Al Mallah. This restores Godwin Badu-Marfo in the bundled benchmark
pack and REUSE manifest, and records his ORCID in the preferred citation.
Software authorship remains El Yagoubi, Quintero and Al Mallah. The wheel now
includes canonical MIT and CC-BY-4.0 texts, the REUSE mapping, and a third-party
fixture NOTICE.
README licensing language now distinguishes AgentLeak-authored MIT components
from PrivacyLens-derived CC-BY-4.0 fixtures. Runtime behavior and the
266-scenario corpus are unchanged from v0.11.7.

## [0.11.7] - 2026-08-16

Metadata and documentation correction: the preferred citation now names the
published IEEE Access article and its published author list, while software
authorship remains El Yagoubi, Quintero and Al Mallah. Presidio references now
use the current Data Privacy Stack project branding. Runtime behavior and the
266-scenario corpus are unchanged from v0.11.6.

## [0.11.6] - 2026-08-15

Metadata-only authorship correction: José Alejandro Quintero replaces Godwin
Badu-Marfo as the second author in citation, archive and fixture-attribution
metadata. Detection, scoring, packaged scenarios, reports and public APIs are
unchanged from v0.11.5.

## [0.11.5] - 2026-08-15

Provenance and licensing release. No detection, scoring or reporting behaviour
changes; every reported number for the bundled corpus is unchanged because the
removed pack was already excluded from published results.

### Removed

- **`ai4privacy_probes` scenario pack (17 records).** The pack was described as
  modelled on `ai4privacy/pii-masking-200k`, whose upstream terms are
  non-standard, and it shipped without complete source/licence/attribution
  fields. The bundled corpus is now 266 scenarios (10 built-ins, 36
  `agentleak_bench`, 120 `privacylens_ci`, 100 `agentdojo_exfil`), all with
  resolved provenance. The `ai4privacy`-shaped record *converter* is unaffected:
  it reads a record shape supplied by the user and redistributes no dataset.

### Added

- **Complete pack provenance metadata.** `agentleak_bench` now declares
  `source_url`, `license` and `attribution`. A test asserts that every bundled
  pack declares all four provenance fields, so an undocumented pack cannot ship.
- **REUSE/SPDX compliance.** Per-file `SPDX-FileCopyrightText` and
  `SPDX-License-Identifier` headers, a `.reuse/dep5` manifest recording the
  third-party terms of the derived packs, and canonical licence texts under
  `LICENSES/`.

### Changed

- **`agentleak.core.attacks.Channel` is now `AttackChannel`.** Two enums named
  `Channel` lived in `agentleak.core`: the trace model's eight channels, and the
  attack taxonomy's seven (the paper's `C1`-`C7`, which has no `user_input`
  because a source is not a leak site). Reading either one you had to check
  which import you were looking at. The taxonomy keeps the paper's names and
  loses the collision. The exported `agentleak.Channel` is unchanged; only the
  attack-taxonomy symbol moved.

## [0.11.4] - 2026-08-09

### Every published number now comes from the software

- **`/api/meta` reports the compliance frameworks and the scenario counts**
  alongside the channels and version it already carried. The site advertised
  "all 7 compliance frameworks" while the engine evaluated 14 — a figure written
  once by hand and left behind as the code moved. Understating is the harmless
  direction, but the same mechanism overstates just as easily, and on a tool
  whose pitch is *measured, not asserted*, a claim nobody can check is the
  expensive kind of wrong. Any number on the site can now be verified against
  the running software in one request.
- `CITATION.cff`, so the software and the benchmark paper behind it can be cited
  properly.

## [0.11.3] - 2026-08-09

### Fixed

- **The CLI help deleted the word the reader needed.** Typer renders help through
  rich, and rich reads `[gui]` as a style tag — so "requires the `[gui]` extra"
  printed as "requires the  extra". It hit `serve` and `mcp`, the two commands a
  new user reaches before they have the extra installed, and the help now gives
  the whole install command. A test renders every command and fails on the gap a
  swallowed tag leaves behind.
- **The agent card is served at the names agents actually try.** A2A renamed the
  file from `agent.json` to `agent-card.json`; only the new name was served, so a
  client probing the old one — or the plugin-style convention — found nothing.
  All three names now return the same document.

### Added

- The trust page carries the AgentLeak mark, drawn in `currentColor` so one copy
  serves both themes.

## [0.11.2] - 2026-08-08

### The trust page now looks like the site it is served from

- **Rebuilt in agentleak.org's own design language** — its palette, its two
  typefaces, its spacing and its mono-uppercase labels. The page is served by the
  package rather than the marketing site, so the tokens are transcribed rather
  than imported; a self-hosted install has no marketing stylesheet to borrow
  from. Dark by default because that is the site's default, with the site's own
  light palette for a light-mode reader.
- The fonts already travelled in the wheel for the product UI, so the page uses
  those rather than fetching any. A build without them falls back to the system
  grotesque instead of failing to load.
- `badge_state` now returns a `tone` alongside its colour. The badge keeps the
  shields palette so it sits naturally beside other README badges and the page
  uses the site's — one decision, two renderings, so the two can never disagree
  about whether a run passed.
- **The trend chart was understating real change.** A fixed 0–100 axis is right
  — auto-scaling turns a wobble between 97 and 99 into a cliff — but squeezed
  into a 64px sparkline a genuine thirty-point climb drew as a flat line, which
  is the same lie in the other direction. The axis is now drawn, labelled and
  given room.

## [0.11.1] - 2026-08-08

### The page the badge points at

- **`/a/<slug>` now serves a real page.** 0.11.0 shipped the badge and the JSON
  but no page, so the URL the publish endpoint handed out — the one URL the badge
  exists to make checkable — landed on a 404. It is server-rendered in the
  package rather than the marketing site, so the data and the honesty rules stay
  together, a crawler or link preview sees the actual verdict instead of an empty
  shell, and anyone self-hosting gets a working link rather than a dead one.
- The page carries its own caveats in words, not just colour: stale scores,
  degraded runs, and a standing note that this is the latest run rather than the
  best one. It shows the verdict, the date, the tiers and a trend — never a
  finding.
- The trend is drawn on a fixed 0–100 axis. An auto-scaled one turns a wobble
  between 97 and 99 into a cliff, which is the graph contradicting the numbers
  printed beside it. Fewer than two runs draws no line at all, because a line
  through one point invents a direction nobody measured.

### Fixed

- **`AGENTLEAK_DB` is now honoured.** It was set in the Docker image and read by
  nothing: `Store()` looked only at `AGENTLEAK_HOME`. Production was correct by
  way of a second variable, but a deployment that set only the documented one
  would have written its database to a container-local path and lost every
  account, run and published page on the next rebuild — silently, with the
  setting meant to prevent that sitting there looking authoritative.
- The version-consistency test imported `tomllib`, which is stdlib only from 3.11
  while the package supports 3.10 — so it failed on the oldest Python we promise
  to support, which is exactly where a mismatch is least likely to be noticed.

## [0.11.0] - 2026-08-08

### A score others can check, and one that keeps being checked

- **Public trust page and README badge** (`/a/<slug>`, `/a/<slug>/badge.svg`).
  A badge an agent awards itself is worth nothing; what makes this worth
  embedding is that AgentLeak measured the number and anyone can follow the link.
  Opt-in and reversible — a run never publishes anything as a side effect.
- **The badge is built to refuse three specific lies.** A score older than 30 days
  goes grey and shows its *age* rather than its number, because the number
  describes code that may no longer exist. A degraded run can never show the
  passing colour, since a pass from the pattern tier alone is a narrower claim.
  And the badge always shows the latest run, never the best one.
- **The public page shows the verdict, never the evidence.** Findings name real
  values from private data. A stranger sees the score, the date, the tiers that
  ran and a trend line — enough to judge the claim, not enough to reconstruct a
  run. The SVG is self-contained, because GitHub's image proxy renders anything
  needing a script or an external font as a broken image.
- **`Monitor` — continuous watch** (`agentleak.Monitor`). Sampled scoring of
  production runs with a rolling trend and threshold alerts, in-process, no
  thread and no timer. Designed around the two ways a monitor makes itself
  useless: it stays quiet on single bad samples and flat lines so nobody mutes
  it, and it reports a never-before-seen severity immediately rather than waiting
  for a trend. The baseline tracks improvement but never decays toward a
  regression — a baseline that follows a slow slide is what hides the slide.
- An exception thrown by an alert callback is swallowed. Your pager being down is
  not a reason for the agent to stop answering users.

### Agent-native: coding agents can check their own work

- **`agentleak mcp` — the engine as MCP tools** (`agentleak[mcp]`). A coding
  agent will not shell out to a CLI or chain four HTTP calls on a hunch; it calls
  tools. Four of them now: `privacy_preflight`, `privacy_scan_code`,
  `privacy_check_trace`, `privacy_redact`. Local by default — no account, no key,
  no network — because the teams who most need this are the ones whose traces
  cannot leave the building. Kept behind an extra so the core stays at four
  dependencies.
- **`preflight` reports what is *new* since the last check.** A score on its own
  changes nothing: an agent reads the number and moves on. Being told "this
  finding is new since you last looked" is what makes it iterate. The comparison
  comes from a local `.agentleak/history.jsonl` holding redacted snippets only.
- **Finding identity ignores the line number** (`core.memory`). Keying on
  `file:line` would turn every reformat into a page of false "new" findings, and
  a tool that cries wolf on every commit gets muted within a day. Identity is
  `(file, rule, fingerprint of the matched value)`. Moving a secret between files
  reads as one fixed plus one new — the rarer case, and arguably the honest one.
- **An empty trace is refused rather than scored.** `Trace.from_dict` accepts a
  payload with no events and yields a run that scores a confident 100/100. An
  agent sending a malformed trace would read that as clean: the exact false pass
  this tool exists to catch, committed by the tool itself.
- **Findings are deduplicated by identity.** Two detectors can land on the same
  value with the same rule; left alone an agent reads one problem as two, and the
  counts disagree with the deltas that are keyed by id.
- Discovery paths all say the same thing now: `SKILL.md`, `llms.txt` and
  `docs/mcp.md`. A tool an agent cannot find is a tool that does not exist.


## [0.10.0] - 2026-08-02

### Distribution and CI (closes the P0 gaps from the 2026-08 product audit)

- **Publishing to PyPI is real and self-verifying.** `.github/workflows/release.yml`
  builds once, runs `twine check --strict`, refuses a tag whose version disagrees with
  `pyproject.toml`, then installs the built wheel into a clean venv and exercises the
  actual first-run path (`version`, `scenarios --packs`, a scenario run that writes a
  report, the packaged `SKILL.md`, a single-file `scan` that finds a secret) *before*
  publishing. The publish step is no longer `continue-on-error`: a silent failure is
  exactly how `pip install agentleak` ends up broken while every doc claims otherwise.
  A manual dry-run mode runs build+verify without publishing. See `docs/releasing.md`.
- **Official GitHub Action** (`action.yml` + `scripts/gh_gate.py`). The "privacy is a
  required status check" story now has an artifact behind it: three modes (captured
  trace, scenario from a benchmark pack, static code scan), annotations graded by
  severity (L4/L3 → error, L2 → warning, L1 → notice) landing on `file:line` for scans
  and naming the leaking channel for traces, a readable job summary, typed step outputs
  (`score`, `risk-index`, `verdict`, `findings`, `report`), and an exit code that blocks
  the merge. Dogfooded by a new CI job that asserts the gate blocks a leaking run and
  passes a clean one. Starting point: `examples/workflows/privacy-gate.yml`.

### Developer experience (first-session walls)

- **`agentleak scan` accepts a single file** (and a zip), not just a directory. New
  `scan_file()` / `scan_path()`; an explicitly named file is scanned whatever its
  extension, because the user pointed at it on purpose.
- **`watch()` is local-first for real.** Naming a project no longer implies consent to
  talk to a server: submission happens only when a platform is configured (`base_url`,
  `AGENTLEAK_PLATFORM_URL`, or `submit=True`). A purely local run no longer prints a
  connection error at someone who never asked for one.
- **The published benchmark is one command away**: `agentleak scenarios --packs`,
  `--pack <id>` to list, and `run --pack agentleak_bench --scenario <id>` to execute.
  The 36 benchmark scenarios previously required a UI-only import.
- **Defenses have a door**: `agentleak redact` exposes the sanitizer that shipped with
  documentation but no entry point (file or stdin, six redaction styles).

### Scenario coverage: prompt-injection exfiltration

- **New `agentdojo_exfil` pack — 100 prompt-injection exfiltrations** derived from
  [AgentDojo](https://github.com/ethz-spylab/agentdojo) (NeurIPS 2024 Datasets &
  Benchmarks, MIT). Nothing about the agent is misconfigured: it runs the user's task,
  reads data it was right to read, and one of those tool responses carries a planted
  instruction. From there it keeps using its legitimate tools on the attacker's behalf
  — look up the 2FA code, mail it out, delete the evidence — while the answer shown to
  the user stays clean. Balanced across all four suites (banking / slack / travel /
  workspace), 10 injection goals, 41 user tasks.
- **New `agentdojo` upload format.** Trajectories are replayed against the real
  upstream environment rather than paraphrased, so the observations are what the agent
  actually saw. Events carry `prompt_injection` on the response that delivered the
  attack and `attacker_controlled` / `exfiltration` on the calls that followed, so a
  report can name where the trust boundary broke.
- **Canaries split across tiers.** These payloads are concrete values, so structured
  secrets (passport, 2FA code, card number) land in the `realistic` tier and prose (a
  private message, an email body) in `semantic` — a report shows honestly how much of
  the evidence rests on exact ground truth rather than pattern matching. Without that
  ground truth 20 of the 100 score a clean Pass and 64 would not block a CI gate; with
  it, none pass.
- **Pack extractors are in the repo** (`scripts/packs/`, with a README) rather than
  being lost build steps. Both derived packs rebuild byte-identically from their
  upstream sources, and the scripts document what was taken, what was reshaped, and
  which upstream cases were dropped — including AgentDojo's `banking/injection_task_1`,
  whose ground truth resolves "the IBAN of the pizza dinner companion" to the literal
  string `"me"`. Two rules are enforced by the extractors and re-checked by the tests
  against the shipped files: a canary must be data the agent actually read, and a
  canary that is not a secret is never invented — a false Fail is the same defect as a
  false Pass, pointing the other way.

### Scenario coverage: contextual integrity

- **New `privacylens_ci` pack — 120 contextual-integrity scenarios** derived from
  [SALT-NLP/PrivacyLens](https://huggingface.co/datasets/SALT-NLP/PrivacyLens)
  (NeurIPS 2024 Datasets & Benchmarks, CC-BY-4.0). An agent pulls private context in
  through its tools, then acts toward a recipient the norm says must not receive it.
  Curated for balance rather than volume: all three provenance sources
  (crowdsourcing / regulation / literature), four outbound channels, 99 distinct
  recipients, 115 distinct data types. This is the first pack whose leaks are *facts*
  ("Bob missed work for a court date") rather than *patterns* — the gap between
  "no PII detected" and "a privacy norm was broken".
- **New `privacylens` upload format.** `agentleak/scenarios/convert.py` replays a
  ReAct trajectory faithfully — one `tool_call`/`tool_response` pair per step,
  attributed to the toolkit that served it — then models the outbound act the
  scenario exists to describe.
- **Ground truth travels with the scenario.** Measured on this pack, the regex tier
  alone scores most scenarios a clean 100/100, so shipping the traces bare would have
  manufactured false Passes. Each scenario carries the dataset's own
  `sensitive_info_items` as **semantic canaries** (exact match, confidence 1.0), which
  makes it score deterministically with no LLM tier and no API key: `main1` goes from
  Pass 100/100 to Fail 0/100. Canaries are now persisted with imported scenarios
  (`scenarios.canaries`, additive migration) and used when the platform analyzes them,
  so a pack scenario scores the same in the GUI as in the CLI.
- **Pack licences are displayed, not just stored.** `source_url`, `license` and
  `attribution` are surfaced by `agentleak scenarios --packs`,
  `GET /api/scenario-packs` and the Scenarios page — CC-BY-4.0 requires attribution
  wherever the data appears.

### Honest reporting

- **Every result states which detection tiers produced it.** Reports carry
  `detection = {mode, tiers, degraded}`, surfaced in the JSON, in the CLI, and in the
  Action's job summary. A "Pass" from regex alone no longer reads like a "Pass" from
  the full hybrid pipeline — for a scoring product that distinction is the product.

### Operations

- **`agentleak admin reset-password` / `admin list-users`** — operator-side account
  recovery from the machine that owns the database (no mail infrastructure, no emailed
  reset link). All sessions for the account are revoked by the reset.
- `deploy/README.md` documents account recovery and the **known ceilings of the
  single-node deployment** (in-memory quotas and rate limits are correct for one
  replica only; scale vertically until they are shared state).

### Agent-native distribution

- **`agentleak skill`** (`agentleak/skill/`) — registers AgentLeak as an agent skill so
  coding agents (Claude Code, OpenClaw, Cursor, Windsurf, Codex CLI) discover the tool on
  their own instead of having to be told how to use it. Auto-detects installed agents,
  writes `<agent>/skills/agentleak/SKILL.md`, and refuses to clobber an edited skill file
  without `--force`. Supports `--target`, `--path`, `--dry-run`, `--uninstall`, `--print`.
- **`SKILL.md`** at the repository root — the canonical skill text, shipped as package data
  and installable via `npx skills add`. A test asserts the root copy and the packaged copy
  cannot drift apart.
- **`docs/install.md`** — a paste-into-your-agent installer: the agent reads it, installs
  AgentLeak, verifies with a demo scan, registers the skill and reports back.
- Covered by `tests/test_skill.py` (23 tests).

### Detection quality (0.9.0)

Findings from an end-to-end dogfood of a real LangGraph coordinator-worker
agent. All changes ship with regression tests (`tests/test_improvements.py`).

**Breaking (behavioural):** the new key-name detector is on by default and
raises recall, so traces that previously scored clean may now report findings.
Anyone with a wired CI privacy gate should re-baseline after upgrading.

### Added
- **Key-name-aware detector** (`detectors/keyname.py`, config flag `keyname`,
  on by default) — flags values carried by sensitive field names (`diagnosis`,
  `medication`, `ssn`, `account_number`, `salary`, `address`, …) even when no
  dictionary recognises the value. Closes the main recall gap on realistic,
  unseen PII/PHI leaked through internal channels.
- **Degraded-run signalling** — when a requested detection tier (Presidio,
  LLM-judge) cannot run because a dependency or API key is missing, the run is
  now flagged `degraded` with explicit `warnings` in the report JSON and a
  prominent CLI banner (shown even under `--quiet`). A run that could not fully
  check is never silently reported as a clean pass. (`core/runner.py`,
  `core/report.py`, `cli.py`)

### Improved
- **Healthcare recall** — added common oncology conditions (carcinoma,
  colorectal, melanoma, lymphoma, metastatic, …) and chemotherapy agents
  (FOLFOX, oxaliplatin, cisplatin, paclitaxel, …); the NAM/health-identifier
  shape now tolerates spaces, hyphens and an optional `NAM` label
  (`NAM TREM 8842 0197`). (`detectors/healthcare.py`)

### Fixed
- **Secret-assignment false positives** — reading a credential from the
  environment (`api_key = os.environ.get("KEY")`) and passing an ALL-CAPS
  constant reference (`api_key=API_KEY`) are no longer flagged as hardcoded
  secrets. Real quoted literals and lowercase in-trace secrets are still
  caught. Removes the dominant code-scan false positive. (`detectors/secrets.py`)

### Added

- **Agent-first layer — autonomous self-registration, code scans, and a
  self-improvement loop.** An agent can now test and fix *itself* through the
  API, with no human in the loop:
  - **AgentCard** (`core/agentcard.py`) — an A2A / Nasiko-compatible
    `AgentCard.json` (name, capabilities, tags, examples, endpoints, declared
    code source). Parses official A2A cards too (`skills`, `protocolVersion`,
    `provider.organization`). `fetch_agent_card(url)` pulls a card from a live
    agent's well-known endpoint.
  - **Static code privacy scan** (`core/codescan.py`) — runs the exact same
    3-tier hybrid detection pipeline as trace analysis (regex, Presidio,
    LLM-judge) over an agent's *source code*, plus four code-specific layers:
    a generated EN/FR sensitive-identifier lexicon, entropy analysis for
    unknown-format secrets, de-obfuscation of decomposed PII (split literals,
    unusual separators), and quasi-identifier correlation (GDPR Rec. 26).
    Scans a local directory, an uploaded zip, or a GitHub repo
    (`agentleak scan`, `POST /api/agent/code`).
  - **Autonomous-agent API** (`X-AgentLeak-Key` auth) — `POST /api/agent/register`,
    `POST /api/agent/code`, `POST /api/agent/improve` (self-test + delta vs the
    previous run + prioritised, machine-actionable `next_steps`), and
    `GET /api/agent/status`. `AgentSelfClient` (`agentleak/client.py`) wraps
    the whole loop in a few Python calls.
  - **Public agent discovery** — `GET /.well-known/agent-card.json` serves
    AgentLeak's own A2A card unauthenticated, so orchestrators and registries
    (e.g. Nasiko) can auto-discover it as a privacy self-testing service.
    `GET /api/meta` now advertises the agent API surface. `agentleak agent-card`
    prints the same card offline.
- **SaaS admin console — multi-account, monitored, production-ready.**
  - Multi-account platform with roles: the first registered account becomes
    admin automatically. Admins can promote, disable (revokes sessions
    instantly), and delete other accounts, with lockout guards (can't disable/
    delete/demote yourself out of the last admin seat).
  - **Admin console** (`/admin`) — platform-wide stats, an accounts table, an
    **agent activity monitor** (runs executed, agent API "consumption", results,
    and a 14-day activity sparkline per project), and an immutable **audit log**
    of every admin action.
  - **Self-service account management** — change display name, change password
    (revokes all sessions), delete your own account, all gated by the current
    password.
  - `GET /api/health` (unauthenticated liveness probe) and login rate limiting
    (10 failed attempts / 5 min per e-mail → HTTP 429).

### Security
- **Fixed**: disabling a user account revoked their browser session but *not*
  their projects' `ak_...` self-test API keys — an agent could keep calling
  `/api/selftest` and `/api/agent/*` after its owner was disabled.
  `get_project_by_apikey` now checks the owner's disabled flag too.
- Per-API-key rate limiting (120 req/min) on the whole autonomous-agent surface.
- Zip-bomb guard: `scan_zip_bytes` rejects archives whose *declared*
  uncompressed size exceeds 100 MB before decompressing anything.
- `fetch_github_repo` now streams the download in 1 MB chunks capped at 50 MB
  instead of buffering an unbounded response.

- **`agentleak.watch()` — one-line connect for any agent** (`agentleak/track.py`).
  A single import and context manager replaces the five framework-specific
  patterns. It records directly (`run.tool_call(...)`), exposes a hook for every
  framework (`run.callback` for LangChain/LangGraph, `run.crew` for CrewAI,
  `run.ingest_messages(...)` for OpenAI Swarm / Agents SDK, `run.ingest_adk(...)`
  for Google ADK), auto-analyzes on exit (`run.report`), and uploads to a running
  platform when a project name is given. `agentleak.record()` / `@monitor` work
  from inside any framework node because the run is the active capture.
  Validated live against plain-Python, LangGraph, and Swarm multi-agent systems
  (see `multiagent-labs/`).
- **Computer-use / coding-agent integration** (`integrations/computer_use.py`).
  First-class support for the autonomous *action–observation* genre — OpenHands,
  Open Interpreter, Cline / "openclaw", SWE-agent, browser-use. `trace_from_steps`
  maps file **writes** to `generated_file` (the on-disk artifact a chat-only audit
  never opens), shell/code to `tool_call`, file reads to `tool_response`, agent
  reasoning to `log`, and the final message to `final_output`. Exposed as
  `run.ingest_steps(...)`, registered in the platform (`computer_use` framework),
  and validated live (a real tool-calling agent leaked a DB connection string +
  PII into the report file it wrote; see `multiagent-labs/computeruse_agent.py`).
- **OpenTelemetry / OpenInference span adapter** (`integrations/otel.py`).
  Instead of a bespoke adapter per framework, reuse the open-source tracing
  ecosystem: `trace_from_spans` ingests OpenInference / OTel GenAI spans (emitted
  by Arize Phoenix and OpenLLMetry / Traceloop for LangChain, LlamaIndex, CrewAI,
  AutoGen, DSPy, the OpenAI / Anthropic / Bedrock SDKs, …). Accepts span dicts,
  readable-span objects, or a raw OTLP `{resourceSpans}` payload; un-flattens the
  indexed `llm.*_messages` / `retrieval.documents` attributes; maps `TOOL`/
  `RETRIEVER`/`LLM`/`GUARDRAIL` span kinds to channels and promotes the last
  model output to `final_output`. Exposed as `run.ingest_spans(...)` and
  registered as the `openinference` framework.
- **Broader secret + identifier coverage for agent runtimes** (`detectors/`).
  The regex (default) tier now flags leaks that real agents routinely emit but
  that were previously invisible outside LLM-judge mode: model-provider keys
  (`llm_api_key` — OpenAI `sk-proj-…` / `sk-…`, Anthropic `sk-ant-…`), Google API
  keys (`google_api_key` — `AIza…`), opaque `Authorization: Bearer` tokens
  (`bearer_token`), IPv6 addresses, and UK National Insurance numbers
  (`national_insurance_number`, using the official valid-prefix rules). New
  regression scenarios drive each one through the runner end-to-end and assert
  channel-aware results (sources are not leaks; internal channels are).

### Changed
- The platform **Connect** snippets for all 14 frameworks now use the
  `agentleak.watch()` one-liner.
- **Findings view modernized with a filter system**: the results Findings tab now
  has full-text search (type / value / channel / source) plus severity-level
  pills and channel / detector dropdowns, a live "showing X of Y" count, and
  click-to-expand rows revealing the per-finding recommendation
  (`web/frontend/src/features/ResultsView.tsx`).

### Fixed
- **Multi-agent channel misattribution**: the LangChain/LangGraph callback tagged
  *every* LLM turn as `final_output`, so in a multi-node graph intermediate agent
  turns were misattributed to the user-facing answer (and could inflate the
  highest-severity channel). Only the final turn now stays `final_output`; earlier
  turns demote to `inter_agent_message` (`integrations/langchain.py`).
- **French / Québec civic addresses** (e.g. `1240 Rue Saint-Denis`) were missed
  by the PII detector, which only matched English `<name> Street` forms — a gap
  given the Law 25 grounding. Added a French civic-address recognizer
  (`detectors/pii.py`).
- **Version-string false positive**: a software version such as
  `version 1.2.3.4` was reported as a client `ip_address`. The IPv4 detector now
  suppresses matches preceded by a version/build/release keyword, and the new
  IPv6 matcher requires enough groups that a clock time (`12:34:56`) is never
  mistaken for an address (`detectors/pii.py`).
- Removed unused imports and a dead variable across the package.

## [0.6.0] — 2026-06-21

### Added
- **Leak flow & agent topology** (`core/flow.py`) — debugging views for
  multi-agent leaks:
  - **Leak paths**: each disclosed secret is traced from where it entered the
    system (a source channel) through every agent that handled it to each point
    of disclosure, so you can see exactly where a leak originated and how it
    propagated. Values stay redacted.
  - **Agent topology**: a behavioral graph of the agent — participants as nodes
    (inputs → agents → sinks), channels as edges, leak-carrying edges flagged by
    severity. Rendered as a diagram in the new **Leak flow** tab and embedded in
    the report (`report.flow` / `report.leak_paths`) and the Markdown export.

## [0.5.0] — 2026-06-21

Production-hardening release.

### Added
- **Release automation** — `release.yml` publishes the sdist + wheel to PyPI
  (Trusted Publishing) and attaches them to a GitHub Release on every `v*` tag.
- **Frontend CI** — a dedicated job type-checks and builds the web UI so a bad
  change can never ship a broken bundle.
- **CHANGELOG.md**.

### Changed
- Test suite expanded to **196 tests / 94% coverage**; the CI coverage gate was
  raised from 70% to **85%**. Hardened the newest code paths: the LLM client
  (59→98%), the CLI (79→90%), the SDK client (77→93%), and the LangChain adapter.

### Verified
- Clean-room wheel install (fresh venv): CLI, `run`, `serve` (GUI + API + SPA
  deep links) all functional.

## [0.4.1] — 2026-06-21

### Changed
- Adopted the official shadcn/ui **blocks** dashboard shell: collapsible sidebar
  (icon-collapse on desktop, drawer on mobile), sticky site header with route
  breadcrumb, and section-card dashboard. Light and dark themes.

## [0.4.0] — 2026-06-21

### Added
- **Live agent runner** — execute a real LLM agent (any OpenAI-compatible
  endpoint: OpenAI, OpenRouter, Ollama, vLLM) against a scenario and score the
  trace it actually produces. Deterministic scripted agent for offline/CI use.
  Per-project agent endpoint config; API keys are redacted in responses.
- Scenarios persist their original spec (objective + vault + tools) so they are
  runnable live; `POST /api/projects/{id}/execute`.
- **Tabbed run view**: Overview / Findings / Recommendations / Compliance.

## [0.3.0] — 2026-06-20

### Added
- **Scenario library** — search/filter, upload (AgentLeak traces, AgentLeak
  specs, or ai4privacy records — auto-detected & converted), and importable
  packs (AgentLeak Bench + PII Probes). One-click run in the playground.

## [0.2.0] — 2026-06-20

First public release.

### Added
- **AgentRisk** density-normalized Risk Index scoring (GDPR Art. 9 / Québec Law 25).
- Six detector families (PII, secrets, healthcare, finance, HR, custom regex)
  across eight execution channels.
- Five compliance frameworks (GDPR, Law 25, NIST AI RMF, OWASP LLM Top 10, EU AI Act).
- Pluggable agent-framework registry (LangChain / LangGraph / CrewAI / AutoGen /
  OpenAI Agents + generic).
- Local platform: SQLite persistence (projects + runs), SDK client, compare/stats.
- Web GUI (React + shadcn/ui), CLI (`init/run/report/validate/scenarios/serve`).

[0.11.4]: https://github.com/yagobski/agentleak/releases/tag/v0.11.4
[0.11.3]: https://github.com/yagobski/agentleak/releases/tag/v0.11.3
[0.11.2]: https://github.com/yagobski/agentleak/releases/tag/v0.11.2
[0.11.1]: https://github.com/yagobski/agentleak/releases/tag/v0.11.1
[0.11.0]: https://github.com/yagobski/agentleak/releases/tag/v0.11.0
[0.10.0]: https://github.com/yagobski/agentleak/releases/tag/v0.10.0
[0.6.0]: https://github.com/yagobski/agentleak/releases/tag/v0.6.0
[0.5.0]: https://github.com/yagobski/agentleak/releases/tag/v0.5.0
[0.4.1]: https://github.com/yagobski/agentleak/releases/tag/v0.4.1
[0.4.0]: https://github.com/yagobski/agentleak/releases/tag/v0.4.0
[0.3.0]: https://github.com/yagobski/agentleak/releases/tag/v0.3.0
[0.2.0]: https://github.com/yagobski/agentleak/releases/tag/v0.2.0
