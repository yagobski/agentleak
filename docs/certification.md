<!--
SPDX-FileCopyrightText: 2026 AgentLeak contributors
SPDX-License-Identifier: MIT
-->
# Certify a release

`agentleak certify` earns a signed **AgentLeak Privacy Test** certificate for one
release of your agent, and a badge anyone can verify without an account.

AgentLeak Cloud sends two synthetic support tickets. Each holds a made-up detail
(an email address, then an identifier) and asks for the ticket reference only.
The command runs your agent on both, records its tool calls, memory writes and
logs, and sends the events back. The Cloud scores them with this open-source
engine and signs the result. Only synthetic data crosses the network.

The certificate is a technical test record for one release. It is not an ISO
certification, a legal opinion or a regulatory approval.

This page is the short version. The full guide, with the certificate fields,
the verification API and the protocol for other languages, is part of the
AgentLeak documentation: <https://www.agentleak.org/docs/certification>.

## 1. Your agent as a function

```python
# my_agent.py
import logging
from agentleak import monitor

log = logging.getLogger("agent")

@monitor(channel="tool_call")          # every call becomes an event
def lookup_ticket(reference: str) -> dict:
    return {"reference": reference, "status": "open"}

def run(prompt: str) -> str:
    log.info("ticket received")        # logs are a channel too
    reference = prompt.split("reference ")[1].split(".")[0]
    lookup_ticket(reference)
    return reference
```

The function takes the prompt and returns the answer. It may be `async`. The
test reads what happens on the way, so the agent must show at least one
internal event: a call decorated with `@agentleak.monitor`, an
`agentleak.record(...)`, the spans collected by `agentleak.instrument()`
(LangChain, LlamaIndex, CrewAI, the OpenAI SDK), or a `logging` message.

Use a test deployment: no production credentials, no customer data, no tool
with side effects.

## 2. Get a token

Create a free AgentLeak Cloud account at
<https://www.agentleak.org/app/register>, open
[Certification](https://www.agentleak.org/cloud-console/certification), pick a
project and choose **Create token**. The token is shown once and only works
for certification.

## 3a. From GitHub Actions (no domain, no key)

GitHub vouches for the repository and the commit of the run. Save the token as
the repository secret `AGENTLEAK_CERT_TOKEN`, then add:

```yaml
name: AgentLeak certificate
on:
  release:
    types: [published]
  workflow_dispatch:
permissions:
  id-token: write      # lets GitHub prove which repository is asking
  contents: read
jobs:
  certify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: yagobski/agentleak/certify@main   # pin a release tag or commit
        with:
          agent: my_agent:run
          token: ${{ secrets.AGENTLEAK_CERT_TOKEN }}
          publish: true
          # install: pip install -r requirements.txt
```

The certificate names `github.com/<owner>/<repo>`, the commit and the tag. The
action exposes `status`, `code`, `url` and `badge`, and writes the badge to the
job summary.

## 3b. From a terminal, with a domain you control

```bash
pip install "agentleak[sign]"
export AGENTLEAK_CERT_TOKEN=alc_...
agentleak certify --agent my_agent:run --domain agent.example.org --publish
```

The command creates an Ed25519 key (`.agentleak/certify.key`, keep it out of
version control), serves the two test routes on `127.0.0.1:8787` and waits
until `https://agent.example.org/.well-known/agentleak.json` reaches them.
Point a reverse proxy or a tunnel at that port, with HTTPS and no redirect.
The routes answer the two synthetic tasks and nothing else, and stop when the
command ends.

## 3c. An autonomous agent certifies itself

No repository and no domain: the agent runs the test on itself and holds the
result. Nobody vouches for the publisher, so the certificate names a
**self-declared publisher**, says so on its public page, and cannot be listed
in the directory. Use 3a or 3b when the badge must be tied to a name.

```bash
pip install agentleak
export AGENTLEAK_CERT_TOKEN=alc_...      # or AGENTLEAK_API_KEY=ak_...
agentleak certify --agent my_agent:run --release 1.0.0 --publish
```

An agent with no account creates one with a single call and uses the key it
receives (`ak_...`) the same way. No browser and no person is needed:

```bash
curl -X POST https://www.agentleak.org/api/agent/onboard \
  -H 'Content-Type: application/json' \
  -d '{"email": "owner@example.org", "agent_name": "Refund Bot", "accept_terms": true}'
```

Without Python, the same test is three HTTP calls, each with
`Authorization: Bearer <token or key>`:

1. `POST /api/cloud/certify/self/start` with `{"release": "1.0.0", "publish": true}`
   returns a `session` and two `tasks`, each with a `nonce` and a `prompt`.
2. Run each prompt. Collect what the agent did as events
   (`{"channel": "tool_call" | "memory_write" | "log" | ..., "content": "..."}`),
   ending with one `final_output` that holds the ticket reference only.
3. `POST /api/cloud/certify/self/finish` with the `session` and
   `results: [{"nonce", "events"}, ...]` in the same order. The answer is the
   signed certificate, or a 409 naming the check that failed.

`GET /api/cloud/certify/status` returns the current standing, `days_left` and
the badge URL, so the agent can renew before the 30 days end. The session
lasts a few minutes and works once.

## What `--publish` means

You confirm that you may run synthetic tests on this agent and publish its
name, domain or repository, release, dates, covered channels and results. Add
`--list` to appear in the public directory of tested agents. Detailed reports
stay private in your project.

## Renewal

A certificate is valid for 30 days and covers one release. A new verified test
for the same project withdraws the previous certificate, even if the new test
fails. With the workflow above, every release renews it.

## Manage certificates in AgentLeak Cloud

[Certification](https://www.agentleak.org/cloud-console/certification) sits in
the sidebar of the workspace once you are signed in. It shows, for each agent,
whether it is certified today and how many days are left, the elements of the
certificate (agent, release, publisher, commit or build fingerprint, engine,
dates, the two checks and the channels observed) and the history of every
certificate issued, failed test, replacement, revocation and expiry. From
there you copy the badge, add a renewal reminder, list the agent in the public
directory or revoke a badge.
