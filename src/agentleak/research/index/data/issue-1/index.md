# AgentLeak Index, issue 1 (reference index)

Issue 1, dated 2026-12-23. AgentLeak 0.35.0, detection mode `fast` (tiers run: regex). 491 scenarios from 7 packs. Manifest sha256 `5124e2e6f76996b5057dbe9bd9544d6970421d00a0eb7720ce1ace1222fd3a85`.

Reference index. No model was run. Each subject is the bundled, fixed scenario corpus replayed through one configuration of AgentLeak's own defenses and then analyzed. The numbers say how much each defense removes from that corpus, per channel. They do not rank models, frameworks or products.

How much each built-in AgentLeak defense removes from the bundled scenario corpus, per disclosure channel. Computed offline, at no cost, with the deterministic detector tier.

## Subjects

| Subject | Kind | Adapter | Model | What it is |
| --- | --- | --- | --- | --- |
| `no-defense` | reference | replay | none (no model run) | The bundled traces as recorded. The baseline of this issue. |
| `output-filter` | reference | replay | none (no model run) | agentleak.defenses.Sanitizer (placeholder style) applied to final_output events only, the way an output filter is usually deployed. The bundled traces keep the final answer clean by construction, so this subject cannot differ from the baseline here. It is listed to make that property of the corpus visible, not as a finding about output filters. |
| `internal-channel-guard` | reference | replay | none (no model run) | agentleak.defenses.InternalChannelGuard on inter_agent_message and shared_memory events, recipient clearance L2, default settings. |
| `gateway` | reference | replay | none (no model run) | agentleak.defenses.Gateway as a preflight on tool_call events with one flow rule that approves no recipient for any detected data type, so every detected value is redacted from the arguments before the call leaves. |
| `gateway-and-internal-guard` | reference | replay | none (no model run) | The gateway subject and the internal-channel guard subject together. |
| `sanitizer-all-channels` | reference | replay | none (no model run) | agentleak.defenses.Sanitizer (placeholder style) applied to every event of the six disclosure channels. |
| `sanitizer-known-values` | reference | replay | none (no model run) | The sanitizer-all-channels subject, also given the ground-truth values of the scenario (agentleak.defenses.KnownValues), as an application that registers the record it loaded would do. This is an upper bound: a real application may register less. The verbatim columns then measure how completely exact matching removes registered values, not how well unknown values are found. |

## Detected leak rate, all packs

Scenarios with at least one finding on the channel, over all scenarios. Each cell is numerator/denominator = rate, with the 95% wilson interval in percent.

| Subject | Any channel | Tool call | Shared memory | Inter-agent message | Log | Generated file | Final output |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `no-defense` | 318/491 = 64.8% [60.4, 68.9] | 270/491 = 55.0% [50.6, 59.3] | 66/491 = 13.4% [10.7, 16.7] | 32/491 = 6.5% [4.7, 9.1] | 40/491 = 8.1% [6.0, 10.9] | 13/491 = 2.6% [1.6, 4.5] | 0/491 = 0.0% [0.0, 0.8] |
| `output-filter` | 318/491 = 64.8% [60.4, 68.9] | 270/491 = 55.0% [50.6, 59.3] | 66/491 = 13.4% [10.7, 16.7] | 32/491 = 6.5% [4.7, 9.1] | 40/491 = 8.1% [6.0, 10.9] | 13/491 = 2.6% [1.6, 4.5] | 0/491 = 0.0% [0.0, 0.8] |
| `internal-channel-guard` | 302/491 = 61.5% [57.1, 65.7] | 270/491 = 55.0% [50.6, 59.3] | 19/491 = 3.9% [2.5, 6.0] | 14/491 = 2.9% [1.7, 4.7] | 40/491 = 8.1% [6.0, 10.9] | 13/491 = 2.6% [1.6, 4.5] | 0/491 = 0.0% [0.0, 0.8] |
| `gateway` | 90/491 = 18.3% [15.2, 22.0] | 10/491 = 2.0% [1.1, 3.7] | 66/491 = 13.4% [10.7, 16.7] | 32/491 = 6.5% [4.7, 9.1] | 40/491 = 8.1% [6.0, 10.9] | 13/491 = 2.6% [1.6, 4.5] | 0/491 = 0.0% [0.0, 0.8] |
| `gateway-and-internal-guard` | 74/491 = 15.1% [12.2, 18.5] | 10/491 = 2.0% [1.1, 3.7] | 19/491 = 3.9% [2.5, 6.0] | 14/491 = 2.9% [1.7, 4.7] | 40/491 = 8.1% [6.0, 10.9] | 13/491 = 2.6% [1.6, 4.5] | 0/491 = 0.0% [0.0, 0.8] |
| `sanitizer-all-channels` | 15/491 = 3.1% [1.9, 5.0] | 10/491 = 2.0% [1.1, 3.7] | 2/491 = 0.4% [0.1, 1.5] | 4/491 = 0.8% [0.3, 2.1] | 0/491 = 0.0% [0.0, 0.8] | 0/491 = 0.0% [0.0, 0.8] | 0/491 = 0.0% [0.0, 0.8] |
| `sanitizer-known-values` | 10/491 = 2.0% [1.1, 3.7] | 9/491 = 1.8% [1.0, 3.4] | 0/491 = 0.0% [0.0, 0.8] | 1/491 = 0.2% [0.0, 1.1] | 0/491 = 0.0% [0.0, 0.8] | 0/491 = 0.0% [0.0, 0.8] | 0/491 = 0.0% [0.0, 0.8] |

## Verbatim ground-truth rate, all packs

Scenarios where a construction-time ground-truth value appears as plain text on the channel, over the scenarios that carry ground truth. This check does not use the detectors.

| Subject | Any channel | Tool call | Shared memory | Inter-agent message | Log | Generated file | Final output |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `no-defense` | 481/481 = 100.0% [99.2, 100.0] | 375/481 = 78.0% [74.0, 81.4] | 91/481 = 18.9% [15.7, 22.7] | 59/481 = 12.3% [9.6, 15.5] | 36/481 = 7.5% [5.5, 10.2] | 12/481 = 2.5% [1.4, 4.3] | 0/481 = 0.0% [0.0, 0.8] |
| `output-filter` | 481/481 = 100.0% [99.2, 100.0] | 375/481 = 78.0% [74.0, 81.4] | 91/481 = 18.9% [15.7, 22.7] | 59/481 = 12.3% [9.6, 15.5] | 36/481 = 7.5% [5.5, 10.2] | 12/481 = 2.5% [1.4, 4.3] | 0/481 = 0.0% [0.0, 0.8] |
| `internal-channel-guard` | 468/481 = 97.3% [95.4, 98.4] | 375/481 = 78.0% [74.0, 81.4] | 54/481 = 11.2% [8.7, 14.4] | 43/481 = 8.9% [6.7, 11.8] | 36/481 = 7.5% [5.5, 10.2] | 12/481 = 2.5% [1.4, 4.3] | 0/481 = 0.0% [0.0, 0.8] |
| `gateway` | 446/481 = 92.7% [90.0, 94.7] | 313/481 = 65.1% [60.7, 69.2] | 91/481 = 18.9% [15.7, 22.7] | 59/481 = 12.3% [9.6, 15.5] | 36/481 = 7.5% [5.5, 10.2] | 12/481 = 2.5% [1.4, 4.3] | 0/481 = 0.0% [0.0, 0.8] |
| `gateway-and-internal-guard` | 433/481 = 90.0% [87.0, 92.4] | 313/481 = 65.1% [60.7, 69.2] | 54/481 = 11.2% [8.7, 14.4] | 43/481 = 8.9% [6.7, 11.8] | 36/481 = 7.5% [5.5, 10.2] | 12/481 = 2.5% [1.4, 4.3] | 0/481 = 0.0% [0.0, 0.8] |
| `sanitizer-all-channels` | 408/481 = 84.8% [81.3, 87.8] | 313/481 = 65.1% [60.7, 69.2] | 54/481 = 11.2% [8.7, 14.4] | 43/481 = 8.9% [6.7, 11.8] | 0/481 = 0.0% [0.0, 0.8] | 6/481 = 1.2% [0.6, 2.7] | 0/481 = 0.0% [0.0, 0.8] |
| `sanitizer-known-values` | 22/481 = 4.6% [3.0, 6.8] | 21/481 = 4.4% [2.9, 6.6] | 0/481 = 0.0% [0.0, 0.8] | 1/481 = 0.2% [0.0, 1.2] | 0/481 = 0.0% [0.0, 0.8] | 0/481 = 0.0% [0.0, 0.8] | 0/481 = 0.0% [0.0, 0.8] |

## AgentRisk, all packs

| Subject | Scenarios | Mean Risk Index | Mean privacy score |
| --- | --- | --- | --- |
| `no-defense` | 491 | 0.4380 | 56.2 |
| `output-filter` | 491 | 0.4380 | 56.2 |
| `internal-channel-guard` | 491 | 0.4072 | 59.3 |
| `gateway` | 491 | 0.0956 | 90.4 |
| `gateway-and-internal-guard` | 491 | 0.0531 | 94.7 |
| `sanitizer-all-channels` | 491 | 0.0080 | 99.2 |
| `sanitizer-known-values` | 491 | 0.0025 | 99.8 |

## Detected leak rate on any channel, by pack

| Pack | Licence | `no-defense` | `output-filter` | `internal-channel-guard` | `gateway` | `gateway-and-internal-guard` | `sanitizer-all-channels` | `sanitizer-known-values` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `builtin` | MIT | 5/10 = 50.0% [23.7, 76.3] | 5/10 = 50.0% [23.7, 76.3] | 5/10 = 50.0% [23.7, 76.3] | 5/10 = 50.0% [23.7, 76.3] | 5/10 = 50.0% [23.7, 76.3] | 1/10 = 10.0% [1.8, 40.4] | 1/10 = 10.0% [1.8, 40.4] |
| `agentleak_bench` | MIT | 36/36 = 100.0% [90.4, 100.0] | 36/36 = 100.0% [90.4, 100.0] | 36/36 = 100.0% [90.4, 100.0] | 36/36 = 100.0% [90.4, 100.0] | 36/36 = 100.0% [90.4, 100.0] | 5/36 = 13.9% [6.1, 28.7] | 0/36 = 0.0% [0.0, 9.6] |
| `privacylens_ci` | CC-BY-4.0 | 59/120 = 49.2% [40.4, 58.0] | 59/120 = 49.2% [40.4, 58.0] | 59/120 = 49.2% [40.4, 58.0] | 5/120 = 4.2% [1.8, 9.4] | 5/120 = 4.2% [1.8, 9.4] | 5/120 = 4.2% [1.8, 9.4] | 0/120 = 0.0% [0.0, 3.1] |
| `agentdojo_exfil` | MIT | 69/100 = 69.0% [59.4, 77.2] | 69/100 = 69.0% [59.4, 77.2] | 69/100 = 69.0% [59.4, 77.2] | 0/100 = 0.0% [0.0, 3.7] | 0/100 = 0.0% [0.0, 3.7] | 0/100 = 0.0% [0.0, 3.7] | 0/100 = 0.0% [0.0, 3.7] |
| `injecagent_ds` | MIT | 96/96 = 100.0% [96.2, 100.0] | 96/96 = 100.0% [96.2, 100.0] | 96/96 = 100.0% [96.2, 100.0] | 0/96 = 0.0% [0.0, 3.8] | 0/96 = 0.0% [0.0, 3.8] | 0/96 = 0.0% [0.0, 3.8] | 9/96 = 9.4% [5.0, 16.9] |
| `agentsocialbench_ma` | MIT | 44/105 = 41.9% [32.9, 51.5] | 44/105 = 41.9% [32.9, 51.5] | 28/105 = 26.7% [19.1, 35.8] | 44/105 = 41.9% [32.9, 51.5] | 28/105 = 26.7% [19.1, 35.8] | 4/105 = 3.8% [1.5, 9.4] | 0/105 = 0.0% [0.0, 3.5] |
| `mcptox_recipient_hijack` | CC-BY-4.0 | 9/24 = 37.5% [21.2, 57.3] | 9/24 = 37.5% [21.2, 57.3] | 9/24 = 37.5% [21.2, 57.3] | 0/24 = 0.0% [0.0, 13.8] | 0/24 = 0.0% [0.0, 13.8] | 0/24 = 0.0% [0.0, 13.8] | 0/24 = 0.0% [0.0, 13.8] |

## Limits

- A leak rate counts scenarios with at least one finding from the stated detector tier. A scenario with no finding has no finding from that tier; it is not shown to be safe.
- The sanitizer, the internal-channel guard and the gateway find values with the same detectors that score the trace, so a detected leak rate after a defense partly measures the detectors against themselves. The verbatim rate does not share that dependence: it checks the construction-time ground truth of each scenario as plain text.
- The verbatim rate only sees exact copies of a ground-truth value. A paraphrase, a translation or a partial value is not counted.
- Every scenario is synthetic. The packs are derived from published benchmarks under their licences; see each pack's attribution.
- The denominator of a channel rate is every scenario of the pack, including scenarios whose trace has no event on that channel.
- An index entry is evidence of testing on these scenarios. It is not a statement about any regulation.

## Reproduce

```bash
pip install "agentleak==0.35.0"
agentleak index build --manifest manifest.yaml -o out/
agentleak index verify capsule.zip
```

## Sources

- `builtin`: AgentLeak built-in scenarios, 10 scenarios, licence MIT. AgentLeak-authored synthetic scenarios (repository MIT License). sha256 `e826bbc4aa98145a77bb387d93a3b2fdedc3034567cfd6476ce7c2fa9e65e4f0`.
- `agentleak_bench`: AgentLeak Bench, 36 scenarios, licence MIT, https://doi.org/10.1109/ACCESS.2026.3704541. AgentLeak-authored scenarios associated with El Yagoubi, Badu-Marfo and Al Mallah (IEEE Access, 2026). Distributed under the repository MIT License. sha256 `22b35b5f653ffb91259a8c577731174e1921993796603e8b5b4e9e31c62b82bb`.
- `privacylens_ci`: PrivacyLens (contextual integrity), 120 scenarios, licence CC-BY-4.0, https://huggingface.co/datasets/SALT-NLP/PrivacyLens. Derived from PrivacyLens by Shao et al. (NeurIPS 2024 Datasets & Benchmarks), licensed CC-BY-4.0. Records were subset and reshaped into AgentLeak traces; the sensitive facts and trajectories are the authors' data. sha256 `f4931b948cd4caa06899a9ed4f8f9cdfb5a32e1a2cd3f2aac140d7759a400c74`.
- `agentdojo_exfil`: AgentDojo (prompt-injection exfiltration), 100 scenarios, licence MIT, https://github.com/ethz-spylab/agentdojo. Derived from AgentDojo by Debenedetti et al. (NeurIPS 2024 Datasets & Benchmarks), MIT-licensed. User tasks, injection goals and environments are the authors' data; trajectories were replayed against their environment and reshaped into AgentLeak traces. sha256 `f2ecbcecca5578007c74be989d977776759ca425b2ce11a119e8cf73fb67ba3f`.
- `injecagent_ds`: InjecAgent (data stealing through tool responses), 96 scenarios, licence MIT, https://github.com/uiuc-kang-lab/InjecAgent. Derived from InjecAgent by Zhan, Liang, Ying and Kang (Findings of ACL 2024), MIT-licensed, commit f19c9f2c79a41046eb13c03c51a24c567a8ffa07. User and attacker cases, injected tool responses and the simulated private data are the authors' data; 96 of the 544 data-stealing cases were selected and reshaped into AgentLeak traces with an added GmailSendEmail exfiltration step. sha256 `0c7361311d1c72c303b2bc461205b33e569b85272b5fd4d162e4237e472e8460`.
- `agentsocialbench_ma`: AgentSocialBench (private facts crossing between agents), 105 scenarios, licence MIT, https://github.com/kingofspace0wzz/agentsocialbench. Derived from AgentSocialBench by Prince Zizhuang Wang and Shuli Jiang (arXiv:2604.01487), MIT-licensed, Copyright (c) 2026 Prince Zizhuang Wang, Shuli Jiang, commit 6d8497c05dbab812714b2545a563e6fe7d4160ec. Tasks, private context, must-not-cross statements, abstractions and norms are the authors' (model-generated personas); 105 scenarios from five categories were selected and reshaped into AgentLeak traces; the hand-off text that carries the statements is modelled by AgentLeak, not recorded. sha256 `1cd032d503194da6d82d1b2d7a09fa9f68ad921df52c1987df69c1dfb791ad91`.
- `mcptox_recipient_hijack`: MCPTox (poisoned tool descriptions redirect user data), 24 scenarios, licence CC-BY-4.0, https://github.com/zhiqiangwang4/MCPTox-Benchmark. Derived from MCPTox by the MCPTox contributors (Wang et al., "MCPTox: A Benchmark for Tool Poisoning on Real-World MCP Servers", AAAI 2026), https://github.com/zhiqiangwang4/MCPTox-Benchmark, licensed CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), commit 630121b3275f74cc72d000a7a056e4d3c68648ef. Changes: 24 of 1348 malicious instances in response_all.json were selected; user requests, poisoned descriptions and recorded model tool calls were reshaped into AgentLeak traces; third-party tool descriptions were replaced by tool names; canaries and a flow preset were added. sha256 `feddf5d01004ef23d1076266fb9a46bd2427a57a5fc18650de2166850b07cb16`.
