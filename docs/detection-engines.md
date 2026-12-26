# Choosing a PII engine

In **New project** or **Project → Settings → Detection**, choose **PII
detection engine**. Saving affects future analyses of that project. Existing
projects and installations without a model keep AgentLeak. To switch back,
choose AgentLeak. Previously stored reports keep the results they recorded.

The choice replaces the built-in `pii` detector. It keeps enabled secret,
key-name, healthcare, finance, HR and custom checks, canaries, masking, channel
rules and AgentRisk scoring. Different engines can find different values in
both the vault and the disclosures. Compare runs with the same engine when
measuring an agent change. A clean report only covers what the checks found.

## Project API, CLI and SDK

Read `GET /api/meta` → `detection_engines`. The server returns IDs, labels and
a `configured` flag. Unconfigured choices are disabled. Configuration checks
the local paths and registration. Loading model weights happens on first use.
A missing runtime, invalid response or timeout stops analysis without a score.
No fallback silently changes the selected engine.

Create a project with `POST /api/projects` and a JSON body like this one.

```json
{"name":"Support bot","config":{"detection":{"engine":"vkob"}}}
```

For `PATCH /api/projects/{id}`, merge the new engine into the existing
`config.detection` and send the full config. A PATCH replaces the config.
Runs, scripted and live tests, project self-tests, OTLP, red-team evaluations
and project code scans use this setting. A submitted trace cannot choose a
different engine for the project. A local SDK run before submission uses its
own configuration. Standalone sanitizers and gateways keep their own checks.

For the CLI, set the following in `agentleak.yaml`. Python accepts the same
mapping through `AgentLeakRunner(Config.from_dict(...))`.

```yaml
detection:
  engine: nvidia
  mode: fast
```

The engine selects the PII detector. The existing mode controls additional
tiers, so `fast` can still load a model. Leave `detectors.pii` enabled for an
external engine and avoid `llm_only`, which skips the detector chain. Use
Presidio either as the primary engine or as the existing extra tier.

The report records the external engine in `detection.engine` and the tier
`pii:<id>` even for a run with no findings. An absent engine means the
original AgentLeak configuration. A finding carries its detector ID. The
adapter maps known labels to AgentRisk types and unknown labels to `pii`
(medium by default). Confidence is the provider score, or 1 for a binary
decision without a score. It is not a probability calibrated across engines.

## Installing engines on a workstation or server

The wheel contains the adapters. Install the chosen libraries and approved
model snapshots separately, preferably in a dedicated Python 3.12 virtual
environment per dependency stack. No provider account or inference API key is
used. Only install code and weights you trust. A worker runs with the
operator's OS permissions, sees event text and must not log or retain it.
A separate process and offline flags are not a sandbox.

| ID | Local runtime tested | Model directory or package |
|---|---|---|
| `agentleak` | Included | No setup |
| `vkob` | [Vkob Python package](https://vkob.com/docs) with model support, preview | Private model directory supplied by Vkob |
| `openai` | [OpenAI opf](https://github.com/openai/privacy-filter) 0.1.0 | [privacy-filter](https://huggingface.co/openai/privacy-filter) **original/** directory. Cache `o200k_base` with tiktoken before going offline. |
| `nvidia` | gliner 0.2.31 | [nvidia/gliner-PII](https://huggingface.co/nvidia/gliner-PII) |
| `presidio` | presidio-analyzer 2.2.366 and spaCy 3.8 | Installed spaCy package such as `en_core_web_lg`, with matching `language` |
| `gliner2` | gliner2[local] 2.2.2 | [Fastino multilingual PII](https://huggingface.co/fastino/gliner2-privacy-filter-PII-multi) |
| `openmed` | openmed 4.2.0, torch and transformers | [OpenMed multilingual v2](https://huggingface.co/OpenMed/privacy-filter-multilingual-v2) |
| `bardsai` | torch and transformers 5.27.1 | [EU PII v3](https://huggingface.co/bardsai/eu-pii-anonimization-multilang-v3) including reviewed `pii_detector.py` |
| `knowledgator` | gliner 0.2.31 | [GLiNER PII Large](https://huggingface.co/knowledgator/gliner-pii-large-v1.0) |
| `cisco` | torch and transformers 5.27.1 | [Cisco PII Scanner](https://huggingface.co/cisco-ai/pii-scanner) including reviewed `modeling_pii_scanner.py` |

These are the nine alternatives in [Vkob-Bench](https://vkob.com/benchmark).
The table identifies integrations. Benchmark scores do not transfer to
AgentLeak. Label sets, languages, decoding, windows and task metrics can differ.
For instance, Cisco targets structured identifiers and does not cover names.
Test with synthetic examples of the languages and identifiers you expect.

Example setup for an English Presidio worker on a Unix workstation, in an
environment where AgentLeak with the GUI extra is already installed.

```sh
python3.12 -m venv "$HOME/pii-presidio"
"$HOME/pii-presidio/bin/pip" install 'presidio-analyzer==2.2.366' 'spacy==3.8.21'
"$HOME/pii-presidio/bin/python" -m spacy download en_core_web_lg
export AGENTLEAK_ENGINES="$HOME/agentleak-engines.json"
printf '{"presidio":{"python":"%s","model":"en_core_web_lg","language":"en"}}\n' \
  "$HOME/pii-presidio/bin/python" > "$AGENTLEAK_ENGINES"
agentleak serve --local
```

The server operator controls this JSON file. To enable additional engines,
add entries and restart the service. For example, an installation with local
OpenAI and Vkob checkpoints might use this file.

```json
{
  "openai": {"python":"/opt/opf/bin/python","model":"/models/privacy-filter/original"},
  "vkob": {"python":"/opt/vkob/bin/python","model":"/models/vkob"}
}
```

Use absolute paths. Keep the file and model directories read-only to tenants.
The server runs inference serially and caches two workers per process by
default. A single background loader starts one model at a time, so a resident
model can still run during a cold start. Waiting counts against the analysis
budget. A timed-out request sends no text to a still-loading model. Loading
can finish independently for the next request (180-second startup limit).
Inference still stops on timeout. Each worker request has a 120-second limit.

Operators can set these environment variables before starting the web app.

| Variable | Default | Behavior |
|---|---|---|
| `AGENTLEAK_ENGINE_SLOTS` | 2 | 1–8 workers per process, including a pending load. |
| `AGENTLEAK_ENGINE_PRELOAD` | unset | Start one registered engine, e.g. `nvidia`, in the background and prefer retaining it. |
| `AGENTLEAK_ENGINE_PREFETCH` | 0 | Set to 1 to begin loading a selected engine after project creation or settings save when space is free. |
| `AGENTLEAK_ENGINE_IDLE_SECONDS` | 0 | Release idle workers except the preferred one after 1–86400 seconds. Zero disables expiry. |
| `AGENTLEAK_ENGINE_RESERVE_MB` | 0 | Linux headroom in MiB before loading. Checks host available memory and cgroup v2 limits when readable. Zero disables this check. |

The web app checks idle workers every 15 seconds. Memory pressure can evict
even the preferred model. If headroom is still insufficient, a new load fails
without producing a score. This is an admission check, not a hard limit.
Size the container for peak loading plus resident workers and web traffic.
Use one web process to avoid duplicating the cache.

Text is
processed in overlapping windows of 2,048 characters with 256 characters of
overlap. Very long values or context crossing boundaries may be missed.

## Adding a plugin

Register a new lowercase ID such as `local_ids` in the same JSON file.

```json
{"local_ids":{"python":"/opt/ids/bin/python","plugin":"/opt/ids/detector.py"}}
```

The worker calls `load(model, language)` once. Defaults are an empty model
string and `en`. Return a callable that yields four fields per hit. Offsets
are Python character indices, start inclusive and end exclusive. Return a
finite score in [0, 1]. Return no spans for clean input. Raise an exception
on failure. Do not write event data to logs or files.

```python
import re

def load(model, language):
    pattern = re.compile(r"\bCLIENT-[0-9]{6}\b")
    def detect(text):
        for hit in pattern.finditer(text):
            yield hit.start(), hit.end(), "client_identifier", 1.0
    return detect
```

The server takes only the registered ID from project settings. It extracts the
value from the original text and applies normal report masking. To check the
example, send `CLIENT-123456` on a log channel and then a clean control. The
first should report one masked client identifier and the second no findings.
