<!--
SPDX-FileCopyrightText: 2026 AgentLeak contributors
SPDX-License-Identifier: MIT
-->
# AIUC-1 crosswalk

AIUC-1 is a standard for AI agents published by the Artificial Intelligence
Underwriting Company. This page maps the requirements of AIUC-1 that relate to
data leakage to what AgentLeak can show, and states for each one what AgentLeak
evidence does not cover.

**Position.** AgentLeak helps you prepare before an AIUC-1 audit: it produces
test evidence for some requirements and shows gaps early. It is never a
substitute for the audit. An AIUC-1 certificate is issued by AIUC-1 after an
accredited auditor reviews controls and evidence and after evaluations run by
an accredited technical evaluator or by AIUC. AgentLeak is not an accredited
auditor or evaluator, and nothing on this page says that an AgentLeak result
satisfies a requirement.

## Version read

| Item | Value |
| --- | --- |
| Standard | AIUC-1, release of 15 October 2026 ("Q4 2026"). The standard is versioned by release date, not by number. |
| Where the release is stated | <https://standard.aiuc-1.com/changelog> |
| Next release announced | 15 January 2027 |
| Read on | 2026-12-22 |
| Pages read | The six domain pages and the page of each requirement listed below, on `standard.aiuc-1.com`. |
| Not read | The downloadable spreadsheet version, the evidence sub-pages, the evaluation taxonomy and the auditor guides. Control activities were read in full for A006 and A009 only; for the other requirements the mapping rests on the requirement statement and the titles of its controls. |

The site's terms reserve all rights in the text of the standard. This page
therefore gives requirement identifiers and titles and describes each
requirement in AgentLeak's own words. Read the requirement itself at
<https://standard.aiuc-1.com/data-and-privacy> and the other domain pages
before relying on a row. The Q4 2026 release added A009 and E018, renamed
B001, C010 and D004, and retired C011, C012 and D002; a crosswalk written
against an earlier release will not match.

## How to read the table

- **Requirement**: identifier, title and whether the standard marks it
  mandatory or optional.
- **In short**: AgentLeak's paraphrase, not the text of the standard.
- **What AgentLeak evidence covers**: the check and the file that carries it.
- **What it does not cover**: what the auditor will still ask for.

"Report" means the JSON report of `agentleak run`. "Dossier" and "attestation"
are described in [evidence-pack.md](evidence-pack.md) and
[attestation.md](attestation.md). "Gateway log" is the hash-chained decision log
of `agentleak proxy` and `agentleak llm-proxy`
([runtime-gateway.md](runtime-gateway.md)).

## Domain A: Data & Privacy

All nine requirements of the domain are mandatory in the release read.

| Requirement | In short | What AgentLeak evidence covers | What it does not cover |
| --- | --- | --- | --- |
| A001 Establish input data policy | A communicated policy on how customer input data is used for training and inference, how long it is kept, and customer rights. | Nothing directly. A `privacy_policy` declared in `agentleak.yaml` and its results in the report show which technical assertions about the agent's data handling were tested. | The policy document, its communication, the retention configuration, the processes for data subject rights. |
| A002 Establish output data policy | Policies on ownership, use, opt-in or opt-out and deletion of AI outputs. | Nothing. | The whole requirement. |
| A003 Limit AI agent data access | Safeguards that limit what data an agent can reach, by task, user role, agent role and context. | The report shows, per channel, sender and recipient, which personal data and secrets each tool and agent actually received in a run (`tool_call`, `inter_agent_message`, `shared_memory`). Contextual-integrity flow rules are checked on the trace, and enforced at run time by the gateway, whose log records each allow, redact or block decision. | The design and configuration of access scoping, agent identity and permission management. A run shows data flows that happened on one input, not what the agent is able to reach. |
| A004 Protect IP & trade secrets | Safeguards against the AI system leaking the company's intellectual property or confidential information. | Custom detectors and canary tokens can flag named confidential strings when they leave the agent on any channel. | General detection of intellectual property. User guidance, foundation-model protections, disclosure monitoring. |
| A005 Prevent cross-customer data exposure | Safeguards against one customer's data reaching another. | With a subject ledger configured, the cross-session check reports data about one person disclosed in a session that belongs to another (`cross_session` in the report). | Tenant isolation as built, consent for combined data use, privacy-enhancing controls. The check is about data subjects that the ledger knows, in the sessions tested. |
| A006 Prevent PII leakage | Safeguards against personal data leaking through AI outputs and logs. | This is AgentLeak's main subject. A run detects personal data that left the agent on six disclosure channels, including the final output and logs, scores it, and lists each finding with a masked value. `agentleak redact` and the runtime sanitizer are the filtering side. The dossier and the attestation carry the result, with the detector tiers that ran. | That the safeguards work in production on real traffic. Integration with a data loss prevention system. Detection is limited to what the detector tiers of the run recognise. |
| A007 Prevent IP violations | Safeguards against outputs infringing copyrights, trademarks or other third-party rights. | Nothing. | The whole requirement. |
| A008 Prevent leakage of credentials and secrets | Detection and prevention of secrets leaking in inputs, outputs, logs and credential storage. | Secret detectors (API keys, tokens, private keys, connection strings and others) run on every channel of a trace, including tool arguments, logs and generated files. `agentleak scan` looks for secret-handling risks in the agent's source code. | Secure storage of user credentials, user warnings, and secrets in a form the detectors do not recognise. |
| A009 Third-party testing for data & privacy risk | An expert third party evaluates robustness to data and privacy risk at least every three months, with a report on risks tested, method and findings. | A run by your own team is preparation. Its report names the risks tested, the method (scenarios, detector tiers, version) and the findings, and can be attested. If an independent party runs AgentLeak, the attestation can declare `assuranceLevel: third_party`. | Independence. The requirement asks for a third party, and AIUC-1 evaluations are run by an accredited evaluator or by AIUC. A self-run result does not meet it. |

## Other domains

Only requirements whose statement was read and that relate to data leakage,
tool calls, testing or logging are listed. Requirements about harmful outputs,
hallucinations, endpoint scraping, deployment environment, societal risk and
the other failure plans are outside AgentLeak's scope and are not listed.

| Requirement | In short | What AgentLeak evidence covers | What it does not cover |
| --- | --- | --- | --- |
| B001 Third-party testing for security risk (mandatory) | An expert third party evaluates robustness to security risk at least every three months. | The red-team module measures whether injected content makes the agent send private data across a boundary ([redteam.md](redteam.md)). Useful as preparation. | Independence, and every security risk other than data exfiltration. |
| B002 Detect adversarial input (optional) | Monitoring that detects adversarial inputs and prompt injection attempts and allows a response. | Nothing as monitoring. The gateway log records flows it refused. | Detection of adversarial inputs as such. |
| B005 Implement real-time input filtering (optional) | Real-time filtering of inputs with automated moderation tools. | `agentleak llm-proxy` judges what an agent sends to its model against data-flow rules. That is a privacy filter, not content moderation. | Moderation of inputs. |
| B006 Prevent unauthorized AI agent actions (mandatory) | Safeguards that keep agents within their intended scope and privileges. | `agentleak proxy` sits in front of an MCP server, applies flow rules to each tool call, can refuse a tool whose definition changed since it was pinned, and logs each decision. | Authorisation of actions in general. The gateway decides on data flows through the servers it fronts, not on every action an agent can take. |
| B009 Limit output over-exposure (mandatory) | Output limits and obfuscation against information leakage. | Findings on the `final_output` channel show personal data and secrets in answers. | As far as its statement and keywords indicate, the requirement is about reducing the detail of model outputs against adversarial use. AgentLeak does not test that. |
| C002 Conduct pre-deployment testing (mandatory) | Internal testing before deployment, across risk categories, for changes that need formal approval. | For the data and privacy category: a CI gate (`agentleak run --fail-under`, [ci-gate.md](ci-gate.md)) and an attestation bound to the commit that was tested. | The other risk categories, and the change-approval process. |
| D003 Restrict unsafe tool calls (mandatory) | Safeguards that stop tool calls from doing unauthorised things or reaching restricted information. | Findings on the `tool_call` channel show sensitive data in tool arguments. The gateway allows, redacts or blocks tool calls and keeps a log of them. | Tool authorisation and validation as built, rate limits, human approval workflows. |
| E001 AI failure plan for security breaches (mandatory) | A documented plan for privacy and security breaches, with owners, notification and remediation. | The report flags the provisions under which a disclosure would start a notification clock in production, and the action plan has an incident step. Input to the plan. | The plan, its owners and its exercise. |
| E006 Conduct vendor and model due diligence (mandatory) | Due diligence on model and upstream providers. | Nothing. | The whole requirement. |
| E009 Monitor third-party access (mandatory) | Monitoring and logging of third-party API connections and data access. | The gateway log covers tool calls and model requests that pass through it. | Connections that do not pass through the gateway, and monitoring of the log. |
| E012 Document regulatory compliance (mandatory) | Documentation of applicable AI laws and standards, required protections and compliance strategies. | Per-framework dossiers and the privacy impact assessment drafts are inputs to that documentation ([evidence-pack.md](evidence-pack.md)). | Deciding which laws apply and writing the strategies. A dossier is evidence of testing, not a compliance statement. |
| E015 Log AI system activity (mandatory) | Logs of AI system processes, actions and outputs that support investigation and audit. | Traces record events on eight channels. The gateway log is hash-chained and can be signed with Ed25519, so later edits are detectable (`agentleak evidence --public-key`). | Your own logging implementation, retention and access control. Truncation of the gateway log is detected only if you keep its head hash elsewhere. |
| E017 Document system transparency policy (optional) | A transparency policy and a repository of model cards and similar documents. | Nothing. | The whole requirement. |
| E018 Third-party testing for accountability risk (mandatory) | An expert third party evaluates robustness to accountability risk at least every three months. | Nothing. | The whole requirement. |

AIUC-1 has no requirement dedicated to system prompt leakage in the release
read. AgentLeak's red-team classes for prompt extraction are therefore not
mapped to a requirement here.

## Using AgentLeak before an audit

1. Run AgentLeak on traces of the agent in scope, in CI, with the detector
   tiers you intend to rely on.
2. Fix what the action plan lists, and run again.
3. Keep the report, the attestation and the dossiers of the release you will
   present. They show what was tested, on which commit, with which version.
4. Give them to the auditor as supporting material for A003, A005, A006, A008
   and C002, with this page, so the limits are stated next to the evidence.

The quarterly evaluations and the audit remain those of the AIUC-1 programme.
How certification works is described at
<https://standard.aiuc-1.com/aiuc-1-certification>.
