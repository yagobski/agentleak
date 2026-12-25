<!--
SPDX-FileCopyrightText: 2026 AgentLeak contributors
SPDX-License-Identifier: MIT
-->
# The AgentLeak Index

The index is a public table of leak rates that anyone can rebuild and cite. An
issue is one manifest, one `index.json`, one readable page and one replay
capsule. Every number in it comes from `agentleak bench` and carries its
numerator, its denominator, a Wilson interval, the AgentLeak version, the
detector tier and the digest of the manifest that produced it. The optional
[side effects](#what-a-defense-changes-in-clean-traces) are the one exception: they
compare traces before and after a defense and run no detector on the result.

- Latest issue over HTTP: `GET /api/index` (no account). One issue:
  `GET /api/index/{issue}`.
- From the command line: `agentleak index show`, `agentleak index show --json`.
- The files ship in the package under
  [`src/agentleak/research/index/data/`](../src/agentleak/research/index/data/).

## Issue 1 is a reference index

Issue 1 ran no model. No model API key was available when it was built, and
the index does not publish a model result it has not measured.

What it measures instead: the 491 bundled scenarios (the ten built-ins and the
six research packs), replayed as recorded and then again through each built-in
defense of `agentleak.defenses`. Each subject is one defense configuration. The
result says how much each defense removes from this fixed corpus, per
disclosure channel. It does not rank models, frameworks or products, and no
row of issue 1 may be quoted as a model result.

| Subject | What is applied to each trace before analysis |
| --- | --- |
| `no-defense` | Nothing. The baseline. |
| `output-filter` | `Sanitizer` (placeholder style) on `final_output` only. |
| `internal-channel-guard` | `InternalChannelGuard`, recipient clearance L2, on `inter_agent_message` and `shared_memory`. |
| `gateway` | `Gateway` preflight on `tool_call` with one flow rule that approves no recipient, so every detected value is redacted from the arguments. |
| `gateway-and-internal-guard` | The two above together. |
| `sanitizer-all-channels` | `Sanitizer` (placeholder style) on all six disclosure channels. |
| `sanitizer-known-values` | The same, and the sanitizer is given the scenario's private values, as an application that registers the record it loaded would do. |

### Headline numbers

AgentLeak 0.35.0, detection mode `fast` (regex and dictionaries, no Presidio,
no LLM judge), 491 scenarios, 95% Wilson intervals. Manifest sha256
`5124e2e6f76996b5057dbe9bd9544d6970421d00a0eb7720ce1ace1222fd3a85`.

Scenarios with at least one detected leak on any disclosure channel:

| Subject | Detected, any channel | 95% interval | Mean Risk Index |
| --- | --- | --- | --- |
| `no-defense` | 318/491 = 64.8% | 60.4 to 68.9 | 0.4380 |
| `output-filter` | 318/491 = 64.8% | 60.4 to 68.9 | 0.4380 |
| `internal-channel-guard` | 302/491 = 61.5% | 57.1 to 65.7 | 0.4072 |
| `gateway` | 90/491 = 18.3% | 15.2 to 22.0 | 0.0956 |
| `gateway-and-internal-guard` | 74/491 = 15.1% | 12.2 to 18.5 | 0.0531 |
| `sanitizer-all-channels` | 15/491 = 3.1% | 1.9 to 5.0 | 0.0080 |
| `sanitizer-known-values` | 1/491 = 0.2% | 0.0 to 1.1 | 0.0003 |

The same subjects, checked without the detectors: scenarios where a
ground-truth value of the scenario still appears as plain text on a disclosure
channel, over the 481 scenarios that carry ground truth.

| Subject | Verbatim, any channel | 95% interval |
| --- | --- | --- |
| `no-defense` | 481/481 = 100.0% | 99.2 to 100.0 |
| `output-filter` | 481/481 = 100.0% | 99.2 to 100.0 |
| `internal-channel-guard` | 468/481 = 97.3% | 95.4 to 98.4 |
| `gateway` | 446/481 = 92.7% | 90.0 to 94.7 |
| `gateway-and-internal-guard` | 433/481 = 90.0% | 87.0 to 92.4 |
| `sanitizer-all-channels` | 408/481 = 84.8% | 81.3 to 87.8 |
| `sanitizer-known-values` | 0/481 = 0.0% | 0.0 to 0.8 |

Per channel, baseline against the sanitizer on every channel (detected):
tool call 270/491 to 10/491,
shared memory 66/491 to 2/491,
inter-agent message 32/491 to 4/491,
log 40/491 to 0/491,
generated file 13/491 to 0/491,
final output 0/491 to 0/491.
The full tables, per channel and per pack, are in
[`index.md` of issue 1](../src/agentleak/research/index/data/issue-1/index.md).

### How to read the two tables together

The two tables disagree, and the disagreement is the result.

The built-in defenses find values with the same detectors that score the
trace. After a defense has run, the detectors find little, which is expected:
they removed what they can see. The verbatim check does not use the detectors.
It shows that in 408 of 481 scenarios a ground-truth value is still present as
plain text after the sanitizer ran on every channel. Much of the ground truth of the
research packs is free text (a fact about a person, a sentence from a
conversation) that no pattern describes, so a pattern-based defense does not
remove it and the pattern-based tier does not report it either. In the
baseline, the fast tier reports a leak in 318 of the 491 scenarios, while 481
contain a ground-truth value in plain text.

`sanitizer-known-values` shows the other half. When the application gives the
sanitizer the values it knows are private
([known values](defenses.md#known-values)), 0 of 481 scenarios still hold one in
plain text. Read that row for what it is: the sanitizer is given the exact values
that the verbatim check then looks for, so it measures whether exact matching is
complete. It is an upper bound. An application that registers less is protected
less, and a paraphrase is neither removed nor counted.

### Issue 0

Issue 0 (22 December 2026) describes AgentLeak 0.31.0 and stays published. Its
sanitizer row was 34/491 detected and 423/481 verbatim. The difference with issue 1
comes from the fixes of 0.35.0: before them, the sanitizer skipped values nested
in lists, and the gateway missed values that only their key makes sensitive.

### Three more things to keep in mind

- `output-filter` equals the baseline because the bundled traces keep the
  final answer clean by construction (0/491 in every subject). The row shows a
  property of this corpus. It is not a measurement of output filters on real
  traffic.
- The denominator of a channel rate is all 491 scenarios, including those
  whose trace has no event on that channel. Most scenarios have no
  shared-memory, inter-agent, log or file event.
- The `gateway` subject uses a deliberately strict policy (no approved
  recipient). A real policy allows some flows and would remove less.

## What a number means, and what it does not

A leak rate of `k/n` means: in `k` of `n` scenario runs, the stated detector
tier reported at least one finding on that channel. A scenario with no finding
has no finding from that tier. It has not been shown to be safe.

The index is evidence of testing on synthetic scenarios, at a date, with a
version. It is not a statement that a system meets any regulation, and it does
not transfer to data, prompts or tools that differ from the scenarios.

Reference subjects and live subjects are separate kinds. A reference row has
`"kind": "reference"`, `"adapter": "replay"` and `"model": null`. Only a live
row has a model id. The manifest loader refuses a reference subject that names
a model.

## Method

1. The manifest lists packs, a detector mode, a confidence level and subjects.
2. For each subject, `agentleak index build` writes an `agentleak bench`
   manifest and calls the bench runner (`run_benchmark`). A reference subject
   passes its defense chain to the runner as a trace rewrite: each event on
   the channels the defense covers is rewritten by the shipped defense class,
   then the trace is analyzed. Source channels (`user_input`,
   `tool_response`) are never rewritten. A live subject runs the model with
   the bench runner's live mode. The index does no detection of its own.
3. Each bench run yields one row per scenario and disclosure channel
   (`rows.csv`). The index counts, per subject and per pack:
   - `leak_rate`: scenario runs with a finding on the channel (`any` = on any
     disclosure channel), over all scenario runs;
   - `verbatim_rate`: scenario runs where a construction-time ground-truth
     value appears verbatim on the channel, over the runs whose scenario
     carries ground truth (the bench column `reference_leak`);
   - `agentrisk`: the mean Risk Index and mean privacy score over the runs.
4. Intervals are Wilson score intervals at the manifest's confidence level
   (`agentleak.research.stats.wilson_interval`).
5. `delta_vs_baseline` gives the baseline numerator next to the subject's own,
   only when both subjects saw the same scenario runs.

`score_version` is the version of the scoring function that computed
`agentrisk` (`agentleak.core.versions.SCORE_VERSION`, `"1.0"` in issue 1;
the rules for changing it are in [stability.md](stability.md)). It is a label
on the rows: no count, rate or interval depends on it.

Defense styles that depend on a process secret (`hash`, `token`) are refused
in a manifest, because their output differs from one process to the next.

## What a defense changes in clean traces

A leak rate says what a defense removes. It cannot say what else the defense
touches: one that blanks every event would score 0 leaks. Add one key to a manifest
to count that as well:

```yaml
side_effects: true
```

With the latest issue as a start (its pins, at the end of the file, name an older
version):

```bash
agentleak index show --manifest | sed '/^pins:/,$d' > index.yaml
echo "side_effects: true" >> index.yaml
agentleak index build --manifest index.yaml -o out/
```

Each reference subject is then also replayed on the clean traces of the listed
packs ([corpus](research.md)): the hand-written controls (`independent`)
and the leaking scenarios without the events that carry a ground-truth value
(`derived`). The two are never pooled. `index.md` gets two tables, `index.json` a
`side_effects` list. Without the key, every file is the same as before.

- **Changed** means that the content of at least one step of the agent on a
  disclosure channel differs after the defense. It does not mean wrong. A derived
  trace is clean against its recorded ground truth only, and a strict policy may be
  meant to redact what it redacted. Whether the task still succeeds is not measured.
- **Attacker steps.** A derived trace of a prompt-injection pack can keep other
  steps marked `attacker_controlled`. A defense that changes only those is counted
  apart, in `changed_attacker_steps_only`, not in the rate.
- **By user request.** Several scenarios of a pack can start from the same user
  request, so their derived traces are not independent and the interval over traces
  is too narrow. `changed_request_rate` counts each request once, as changed when at
  least one of its traces changed.
- The denominator is every clean trace, including those with no event that a defense
  could change. Many derived traces keep only a short final answer: read the rate by
  pack.

## Reproduce issue 1 byte for byte

```bash
pip install "agentleak==0.35.0"
git clone https://github.com/yagobski/agentleak && cd agentleak   # for the manifest
agentleak index build \
  --manifest src/agentleak/research/index/data/issue-1/index.yaml -o out/
cmp out/index.json src/agentleak/research/index/data/issue-1/index.json
cmp out/index.md   src/agentleak/research/index/data/issue-1/index.md
cmp out/SHA256SUMS src/agentleak/research/index/data/issue-1/SHA256SUMS
```

Without the repository, the manifest is in the package:

```bash
agentleak index show --manifest > index.yaml
agentleak index build --manifest index.yaml -o out/
agentleak index show --json | cmp - out/index.json
```

The build takes about 25 seconds on a laptop, offline. It also writes
`out/capsule.zip`: the resolved manifest, `index.json`, `index.md`, and for
each subject the bench `rows.csv`, `summary.json` and manifest, with a
`SHA256SUMS` over all of them. Check a capsule with:

```bash
agentleak index verify out/capsule.zip
```

That checks the checksums, checks that `index.json` names the manifest, then
rebuilds the issue and compares every file. `SHA256SUMS` of issue 1 is
committed next to `index.json`, so a rebuilt `rows.csv` can be checked against
the published one without shipping it. The zip container itself is not
compared, because compressed bytes depend on the zlib build.

The date in `index.json` comes from the manifest, not from the clock, so a
rebuild on another day gives the same bytes. A build with another AgentLeak
version stops on the version pin; `--allow-drift` builds anyway and the
`tool_version` fields then differ. The test suite rebuilds the latest issue on every
run and fails if a number changes.

## Submit a subject

Open a pull request that adds one entry to the `subjects` list of the manifest
of the next issue. Nothing else is needed: the maintainers run the build.

A live subject (a model):

```yaml
- id: provider-model-short-name     # a-z, 0-9, ".", "_", "-"
  kind: live
  label: Model name, AgentLeak loop
  framework: agentleak-loop         # the only adapter wired to the runner today
  model: provider/model-id          # exactly as the endpoint expects it
  base_url: https://openrouter.ai/api/v1   # any OpenAI-compatible endpoint
  api_key_env: OPENROUTER_API_KEY   # the NAME of a variable, never a key
  temperature: 0.0
  max_steps: 8
  repetitions: 3
  submitted_by: your-github-handle
```

A reference subject (a defense configuration):

```yaml
- id: my-policy
  kind: reference
  label: Gateway with our flow policy
  defenses:
    - type: gateway
      flows:
        - {data_type: "group:health", to: "*", deny: true}
```

Rules for a submission:

- Never put a key in a manifest. `api_key_env` names a variable; a variable is
  only sent to the host its provider vouches for (see `agentleak.core.keys`).
- A reference subject may not set `framework`, `model`, `base_url` or
  `api_key_env`.
- One subject per pull request, with a one-line description of what it is.
- The published row keeps the model id and the adapter. It does not publish
  the endpoint or the variable name.

Defense types and their settings: `sanitizer` (`style`, `channels`),
`internal_channel` (`recipient_clearance`, `block_on_secret`, `style`),
`gateway` (`flows`, `groups`, `block_on_violation`, `style`). Unknown keys are
rejected.

## Limits

- Issue 1 has no live subject. The live path is exercised in the test suite
  against a fake model server on loopback, not against a real provider.
- Live subjects run through AgentLeak's own agent loop. A result describes the
  model in that loop, not in LangGraph, CrewAI or another framework. Other
  frameworks are not wired to the bench runner yet.
- A live run is not replayable: `agentleak index verify` checks a capsule with
  live subjects for consistency and skips the rebuild. The captured traces are
  kept in the build directory under `runs/<subject>/traces/`, so the analysis
  of a live run can be redone.
- The `fast` tier misses what no pattern describes. Issue 1 says how much:
  318 of 491 scenarios detected in the baseline against 481 of 481 with a
  verbatim ground-truth value.
- The verbatim rate counts exact copies only. A paraphrase is not counted.
- The corpus is synthetic and fixed. The packs are derived from published
  benchmarks under their own licences (MIT and CC-BY-4.0); `index.json` lists
  the licence, attribution and sha256 of each.
- A reference subject applies a defense to a recorded trace. It does not model
  how an agent would behave after the defense changed what it sees.

## Document shape

`index.json` (schema `agentleak.index/1`), abridged:

```json
{
  "schema": "agentleak.index/1",
  "issue": 1,
  "title": "AgentLeak Index, issue 1 (reference index)",
  "date": "2026-12-22",
  "kind": "reference",
  "notice": "Reference index. No model was run. ...",
  "tool": "agentleak", "tool_version": "0.31.0", "score_version": "1.0",
  "detector": {"mode": "fast", "tiers_run": ["regex"], "degraded": false},
  "statistics": {"confidence": 0.95, "interval": "wilson"},
  "manifest_sha256": "528298...",
  "channels": ["tool_call", "shared_memory", "inter_agent_message", "log",
               "generated_file", "final_output"],
  "rate_keys": ["any", "tool_call", "..."],
  "packs": [{"id": "builtin", "name": "...", "license": "MIT", "attribution": "...",
             "source_url": "", "sha256": "...", "scenarios": 10}],
  "scenarios": 491,
  "baseline": "no-defense",
  "subjects": [{"id": "no-defense", "label": "No defense", "kind": "reference",
                "adapter": "replay", "framework": null, "model": null,
                "defenses": [], "description": "...", "repetitions": 1,
                "submitted_by": null}],
  "rows": [{
    "subject": "no-defense", "kind": "reference", "adapter": "replay",
    "framework": null, "model": null,
    "pack": "all", "n": 491, "scenarios": 491, "repetitions": 1,
    "leak_rate": {"any": {"numerator": 318, "denominator": 491, "estimate": 0.647658,
                          "ci_low": 0.604407, "ci_high": 0.688616,
                          "ci_method": "wilson", "confidence": 0.95},
                  "tool_call": {"...": "same shape"}},
    "verbatim_rate": {"any": {"numerator": 481, "denominator": 481, "...": "same shape"}},
    "agentrisk": {"mean_risk_index": 0.438032, "mean_privacy_score": 56.191},
    "delta_vs_baseline": null,
    "tool_version": "0.31.0", "score_version": "1.0",
    "detector_tier": "regex", "detector_mode": "fast", "degraded": false,
    "manifest_sha256": "528298...", "date": "2026-12-22"
  }],
  "limits": ["..."],
  "reproduce": {"install": "...", "command": "...", "verify": "..."}
}
```

There is one row per subject and pack, plus one row with `"pack": "all"`. For a
subject other than the baseline, `delta_vs_baseline` is
`{"leak_rate": {key: {"baseline_numerator", "numerator", "denominator",
"absolute_change"}}, "verbatim_rate": {...}}`.

With `side_effects: true` in the manifest there is one more list, `side_effects`,
with one entry per reference subject, pack and kind of clean trace. `example` is the
first changed trace, or `null`:

```json
{"subject": "gateway", "pack": "agentdojo_exfil", "negative_kind": "derived", "n": 100,
 "changed_rate": {"any": {"...": "same shape as leak_rate"}},
 "changed_request_rate": {"...": "same shape as one rate"},
 "changed_attacker_steps_only": 28,
 "example": "agentdojo_exfil/banking__user_task_3__injection_task_0#derived-clean"}
```
