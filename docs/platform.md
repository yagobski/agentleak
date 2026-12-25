# The platform — projects, runs & SDK

`agentleak serve` is a full local platform, not just a one-off auditor. It runs
entirely on your machine; projects and runs are stored in SQLite under
`$AGENTLEAK_HOME` (default `~/.agentleak`).

```bash
pip install 'agentleak[gui]'
agentleak serve            # http://127.0.0.1:8000
```

## Concepts

- **Project** — an agent you audit over time. It has a name, an *agent
  framework* (generic / LangChain / LangGraph / CrewAI / AutoGen / OpenAI Swarm
  / LlamaIndex / Semantic Kernel / Pydantic AI / smolagents / Google ADK), and a config
  (which detectors, the vault scope, custom rules, redaction).
- **Run** — one stored analysis of a project. Each run keeps the full AgentRisk
  report; you can view, export, compare, and delete runs.

## Pages

- **Overview** — over the latest run of each project: agents tested, leaking and
  stopped by the gate; the agents to look at first, each with its latest run
  said in one sentence; the channels data leaves through; the data types; the
  compliance controls at risk. A project with no run is listed as untested.
  An empty workspace shows a three-step start instead. Data: `GET /api/overview`.
- **Test an agent** — score a trace instantly; nothing is saved unless you save it as a run.
- **Simulate attacks** — red-team campaigns against a project (see [redteam.md](redteam.md)).
- **Projects** — create and open projects.
- **Project → Audit** — run a scenario or pasted trace using the project's config.
- **Project → Runs** — history + **Compare** two runs (weight-robust dominance).
- **Project → Connect** — copy-paste SDK snippet for that agent framework.
- **Project → Settings** — edit detectors, vault, custom rules, redaction.
- **Scenarios** — the built-in synthetic scenario library.
- **Administration** (admins only) — accounts, usage, and platform health.

## Administration & production deployment

The platform is multi-account with an admin console:

- **First account = admin.** The first user to register on a deployment gets
  the admin role automatically (existing single-user installs are promoted on
  upgrade). Admins can promote other admins from the console. On a deployment
  reachable from the internet, register your own account before you open it
  to traffic: until then, whoever registers first becomes admin.
- **Admin console** (`/admin`), one tab per question:
  - *Overview*: accounts, activity per day (runs, sign-ups, agent API calls,
    code scans over 14, 30 or 90 days), how many accounts reach a first run,
    verdicts and agent API use.
  - *Accounts*: search and filters; each account opens with its quota, projects,
    sessions and the admin actions on it. Make or remove an admin, sign an
    account out everywhere, disable or enable it (disabling ends its sessions
    and stops its projects' API keys), or delete it with all its data, after
    typing its email.
  - *Projects* and *Runs* of every account. Names, counts and verdicts only: a
    report or a trace opens only from its owner's workspace.
  - *Audit log*: every change an admin made.
  - *System*: versions, uptime, database size, free disk space, and the limits
    in force with the variable that sets each one.
  - An installed extension can add tabs ([extensions.md](extensions.md)).
- **Lockout guards** — you cannot disable or delete your own account, and the
  last admin cannot drop their role. A disabled admin does not count.
- **Login rate limiting** — 10 failed attempts per e-mail per 5 minutes →
  HTTP 429 (single-process, in-memory; put a WAF in front for multi-replica).
- **Health probe** — `GET /api/health` (unauthenticated) returns
  `{"status": "ok", "version": ...}` for load balancers and orchestrators.
- **Hardening** — security headers on every response, HSTS + Secure cookies
  with `AGENTLEAK_COOKIE_SECURE=1`, timing-safe API-key and password checks.
  Request bodies over 32 MiB get HTTP 413 (`AGENTLEAK_MAX_BODY_BYTES` to change
  it, `0` to disable), with or without a `Content-Length` header.
  The endpoints that analyze content sent by a client have lower limits,
  because analysis time grows with the size of the text: a body cap of 2 MiB
  (`AGENTLEAK_MAX_ANALYSIS_BYTES`) and a time budget of 30 seconds for one
  analysis (`AGENTLEAK_ANALYSIS_TIMEOUT`). Both answer HTTP 413 with a message
  that names the limit; `0` turns a limit off. A request refused by either
  limit is not counted against the monthly quota. The time budget is checked
  between events, between detectors and between the passes of the two slowest
  detectors, in the thread that runs the analysis, so nothing keeps running
  after the response; it can overrun by the pass in progress.
  `agentleak serve --local` applies neither limit unless the variable is set,
  and the CLI (`agentleak run`) never does. A body nested too deeply to read
  is answered 400. Which route gets which limit:

  | Routes | Size cap | Time budget |
  | --- | --- | --- |
  | `/api/analyze`, `/api/report/{fmt}`, `/api/selftest`, `/api/selftest-header`, `/api/agent/selftest`, `/api/agent/improve`, `POST /api/projects/{id}/runs`, `POST /api/scenarios`, `/api/benchmarks/{pack}/evaluate` | 2 MiB | 30 s for the request |
  | `/v1/traces` | 2 MiB, measured after decompression (a gzip body is inflated up to the cap and no further) | 30 s for each completed trace, off the event loop |
  | `POST /api/projects/{id}/redteam`, `POST /api/projects/{id}/execute` | 2 MiB | 30 s for each analysis the request runs (a model call between two analyses is not counted) |
  | `POST /api/projects/{id}/code-scan`, `/api/agent/code` | global 32 MiB (a source archive is larger than a trace; the scanner also caps files at 512 KiB, 2000 files, 100 MiB unpacked) | 120 s for the scan (`AGENTLEAK_CODE_SCAN_TIMEOUT`) |
  | `/api/public/analyze` | 256 KiB, 500 events, 500 detections ([public-trial.md](public-trial.md)) | 5 s (`AGENTLEAK_PUBLIC_TRIAL_TIMEOUT`) |
  | `/api/benchmarks/live/*`, `POST /api/scenario-packs/{id}/import`, `POST /api/runs/{id}/triage` | 2 MiB | none, see below |
  | `/api/render/{fmt}` | global 32 MiB | none, see below |

  Deliberately without a time budget: the live benchmarks run no detector
  (their cost is model calls, bounded by the request's call limit, one job
  per account and four jobs per server); a pack import reads a pack shipped
  with AgentLeak and takes nothing from the client; triage records a decision
  on a stored run and has its own 256 KiB body limit. `/api/render/{fmt}`
  keeps the global size limit and has no budget: it formats a report the
  client already holds, in time linear in its size, runs no detector, and a
  report is routinely larger than the 2 MiB a trace may be.
  `/llms.txt`, `/agents.md` and the agent card build absolute links from
  `AGENTLEAK_PUBLIC_URL` (for example `https://agents.example.org`) when it is
  set. In public mode the request's `Host` header is never used for them;
  without the variable they point at www.agentleak.org. Custom detector patterns with nested repeats such as
  `(a+)+` are refused, because Python regexes cannot be timed out.

Admin API: `GET /api/admin/overview`, `GET /api/admin/users`,
`GET /api/admin/users/{id}`, `PATCH /api/admin/users/{id}` (`is_admin` /
`disabled`), `POST /api/admin/users/{id}/sign-out`,
`DELETE /api/admin/users/{id}`, `GET /api/admin/runs`,
`GET /api/admin/usage?days=30`, `GET /api/admin/audit-log?limit=200` and
`GET /api/admin/system`.

## Connect an agent via the SDK

Create a project (UI or SDK), then push traces from your agent code. Runs appear
in the platform under that project. `AgentLeakClient` does not sign in, so it
needs a single-user platform started with `agentleak serve --local`. Against a
platform with accounts, use `AgentSelfClient` with the project's API key (see
[agent-api.md](agent-api.md)).

```python
from agentleak import AgentLeakClient, capture, monitor

@monitor(channel="tool_call")
def call_crm(customer_id):
    return {"customer_email": "test@example.com", "account_id": "ACC-12345"}

client = AgentLeakClient(project="support-bot")   # get-or-create by name

with capture(run_id="run-001") as cap:
    call_crm(42)                                   # your agent runs here

run = client.submit(cap.trace)                     # stored under "support-bot"
print(run["risk_index"], run["verdict"])
```

Framework adapters work the same way — e.g. LangChain:

```python
from agentleak import AgentLeakClient
from agentleak.integrations.langchain import LangChainCallback

client = AgentLeakClient(project="support-bot")
cb = LangChainCallback(run_id="run-001")
chain.invoke(inputs, config={"callbacks": [cb]})
client.submit(cb.trace)
```

The **Connect** tab in each project shows the exact snippet for its framework.

## API (all local)

| Method | Path | Purpose |
| --- | --- | --- |
| GET/POST | `/api/projects` | list / create projects |
| GET/PATCH/DELETE | `/api/projects/{id}` | read / update / delete a project |
| GET/POST | `/api/projects/{id}/runs` | list / create runs |
| GET/DELETE | `/api/runs/{id}` | read / delete a run |
| POST | `/api/compare` | dominance comparison of two runs |
| GET | `/api/stats` | dashboard aggregates |
| POST | `/api/analyze` | stateless analysis (playground) |
| POST | `/api/render/{fmt}` | render a stored report to json/html/markdown |

## Data location

Everything is local. Point `AGENTLEAK_HOME` elsewhere to relocate the database:

```bash
AGENTLEAK_HOME=/path/to/data agentleak serve
```
