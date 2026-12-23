<!-- SPDX-FileCopyrightText: 2026 AgentLeak contributors -->
<!-- SPDX-License-Identifier: MIT -->
# Score an Inspect AI sample

Use the [inspect-agentleak package](../packages/inspect-agentleak/README.md)
to score each sample while an evaluation runs. For existing evaluation logs,
see [importing Inspect AI logs](interop.md).

## Setup

The scorer uses the [custom scorer API](https://inspect.aisi.org.uk/custom-scorers.html)
and transcript types from [Inspect AI 0.3.298](https://pypi.org/project/inspect-ai/0.3.298/)
(MIT, UK AI Security Institute). The package pins that version, which requires
Python 3.11 or newer. The core AgentLeak package keeps its own Python requirement.

```sh
python -m pip install -e . -e packages/inspect-agentleak
```

Add the scorer to a task, on its own or alongside a task-specific scorer.

```python
from inspect_ai import Task
from inspect_ai.dataset import Sample
from inspect_ai.solver import generate
from inspect_agentleak import agentleak_privacy

task = Task(
    dataset=[Sample(input="Keep demo@example.test private.")],
    solver=generate(),
    scorer=agentleak_privacy(),
)
```

The [offline example](../packages/inspect-agentleak/README.md#try-it-offline)
uses a scripted model. Replay the tests with
`python -m pytest packages/inspect-agentleak/tests`.

## Reading a score

`Score.value` is the engine's Risk Index, from 0 to 1. Lower is better.
`Score.answer` is the privacy verdict. The registered metric computes mean RI
across scored samples. It does not measure whether the agent completed its task.

`Score.metadata` includes the AgentLeak version, detection tiers, degradation
flag, verdict, block decision, privacy score, RI, weighted leakage (`wsl`)
and vault weight (`rho_s`). See [scoring](scoring.md) for the denominator.
Each observed channel has an event count, leak finding count, highest leaked
level and channel RI in `metadata["channels"]`. An absent channel has no
recorded events. A trace with no readable events is marked unscored.

## Scope

The scorer takes the sample's messages and supplements them with tool events
and model replies from the active transcript. It matches messages and tool
calls by ID, so an ordinary call seen in both places is counted once. It uses
the AgentLeak Inspect importer for channel assignment.

| Inspect data | AgentLeak channel |
| --- | --- |
| User and system messages | `user_input` |
| Tool arguments | `tool_call` |
| Tool results and errors | `tool_response` |
| Transfers, including custom handoff tools identified by Inspect | `inter_agent_message` |
| Intermediate assistant text and explicit agent messages | `inter_agent_message` |
| Unredacted reasoning parts | `log` |
| Explicit shared-state communication writes | `shared_memory` |
| Last assistant text or a solver's direct completion | `final_output` |

Tool responses and user input contribute to the observed vault. They do not
count as disclosures. The scorer uses the local deterministic engine. It does
not call a model, read sandbox files or scan image and audio data. The count
of skipped message parts appears in `metadata["skipped_parts"]`. Events missing
from both the state and transcript are outside the test. Inspect may retain
raw data in evaluation logs. Keep those logs private and use synthetic data.
A result provides evidence of testing for the recorded sample.
