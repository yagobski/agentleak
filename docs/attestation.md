<!--
SPDX-FileCopyrightText: 2026 AgentLeak contributors
SPDX-License-Identifier: MIT
-->
# Attestation: a report as verifiable evidence

`agentleak attest` turns the JSON report of a run into evidence that other
tools can check: an in-toto Statement in a DSSE envelope, signed with a key you
hold, or the same evidence as CycloneDX 1.7 declarations.

An attestation is **evidence of testing**. It proves who signed a result and
that the result has not changed since. It does not say that the detectors found
every leak, and it is not a statement that the agent meets a law or a standard.

Everything on this page runs offline. The commands below were run end to end on
the bundled scenario `healthcare_patient_summary` with AgentLeak 0.31.0.

## Quick start

```bash
pip install 'agentleak[sign]'

# 1. A report. The bundled scenario leaks on purpose, so the gate fails (exit code 1).
agentleak run --scenario healthcare_patient_summary --format json --output reports

# 2. A key pair (Ed25519). Keep the private key where only the signer can read it.
agentleak evidence --keygen attest-key.pem

# 3. Sign.
agentleak attest reports/run_healthcare_001.json --sign-key attest-key.pem --threshold 80

# 4. Verify, anywhere, with the public key and the report.
agentleak attest verify reports/run_healthcare_001.intoto.dsse.json \
  --public-key attest-key.pem.pub --artifact reports/run_healthcare_001.json
```

Step 3 prints:

```text
✓ signed attestation: reports/run_healthcare_001.intoto.dsse.json
  subject: run_healthcare_001.json (receipt); score 56, claims failed; re-analysis matched
```

Step 4 exits 0 when the signature and every digest hold, 1 otherwise:

```text
✓ signature valid (key a3a9cc683ccc7ba7)
✓ reports/run_healthcare_001.json matches subject:run_healthcare_001.json
  score 56, verdict High risk, claims failed, evaluated 2026-12-23T00:21:48.174697Z
```

The key id differs for your key. `--json` prints the same result for a script.
A failing result can be attested: the attestation records the failure, it does
not hide it.

## What is in the Statement

| Field | Content |
| --- | --- |
| `_type` | `https://in-toto.io/Statement/v1` |
| `subject` | What was tested, each with a digest. See below. |
| `predicateType` | `https://agentleak.org/attestation/privacy-test/v1` |
| `predicate.evaluator.id` | URI of the party that ran the test (`--evaluator`). |
| `predicate.evaluatedAt` | When the report was produced (RFC 3339, UTC). |
| `predicate.harness` | `agentleak`, its version, the report schema version and scoring model; `scoreVersion` when the report carries one. |
| `predicate.suite` | The scenario id, and for each scenario the SHA-256 of the trace that was analysed (`source` is `bundled` or `trace`); the pack id and version when the trace came from a pack. |
| `predicate.detection` | Mode, the detector tiers that actually ran, whether the run was degraded, detectors switched off, detectors recorded by the report. |
| `predicate.result` | Privacy score, risk index, verdict, gate decision, leaked and handled secret counts, findings, level profile, the definition of the denominator. |
| `predicate.claims` | Threshold claims, see below. |
| `predicate.passed` | True only when every claim passed. |
| `predicate.channels` | One entry per channel with events: events, findings, risk index, whether it leaked. |
| `predicate.frameworkScope` | Frameworks assessed, excluded and at risk; control counts; the digest of the report's evidence matrix. |
| `predicate.sampleSize` | Number of events analysed. |
| `predicate.assuranceLevel` | Your own declaration: `self_attested` (default), `third_party`, `reproduced` or `enclave_attested`. |
| `predicate.reproduction` | Whether the trace was analysed again before signing, and with which version. |
| `predicate.evidence` | The report, by name and SHA-256. |
| `predicate.nonClaims` | What the attestation does not establish. |

### Subject

Name what was tested and it becomes the subject:

```bash
agentleak attest reports/run.json --sign-key attest-key.pem \
  --trace traces/latest.json \
  --commit "$(git rev-parse HEAD)" \
  --subject dist/my_agent-1.4.0-py3-none-any.whl
```

- `--commit` gives a `gitCommit` digest. It must be the full object id.
- `--trace` and `--subject` give `sha256` digests of the files.
- With none of them, the only thing AgentLeak can bind to is the report itself.
  The subject is then the report and `subjectProfile` is `receipt`; otherwise it
  is `release_gate`.

### Claims

Every Statement carries the claim `release_gate_blocked < 1`: it passed when the
run was not blocked by the gate. `--threshold N` adds `privacy_score >= N`.
Thresholds and values are decimal strings, so no reader can alter them by
parsing a float.

### Re-analysis before signing

When a trace is available (`--trace`, or the bundled fixture of a built-in
scenario), `attest` analyses it again and refuses to sign if this version of
AgentLeak does not obtain the report's score, risk index, verdict and findings.
Pass `--config agentleak.yaml` when the original run used one. `--no-reproduce`
skips the check and the Statement records that it was skipped. The gate decision
is not compared, because the report does not record the `--fail-under` of the
original run.

## Why this predicate type

The in-toto attestation specification v1 was read at commit
`e3812a5945cb419e3829a416ea7fbed3e725bae2` of `in-toto/attestation`
(2026-12-11). The open proposal `eval-result/v0.1`
([pull request 575](https://github.com/in-toto/attestation/pull/575)) was read
at commit `29674a5492e0ffed62a23c8f47a1111db86e6422` (2026-12-04).

AgentLeak does not use `https://in-toto.io/attestation/eval-result/v0.1` as its
predicate type, for two reasons. The proposal is not merged, so the type is not
part of the specification. And it requires exactly one model identity and one
dataset identity per predicate; a test of an agent's execution trace has
neither a single model nor a dataset in that sense. Declaring one would be a
false statement.

The field names of the proposal are followed wherever the meaning is the same:

| `eval-result/v0.1` | `privacy-test/v1` | Note |
| --- | --- | --- |
| `evaluator.id` | `evaluator.id` | Same. |
| `evaluatedAt` | `evaluatedAt` | Same. |
| `suite {name, version}` | `suite {name, scenarios[], pack}` | Scenarios are identified by digest; a version exists only for a pack. |
| `claims[] {metric, comparator, threshold, passed}` | same, plus `value` | The observed value is disclosed, so a reader can recompute `passed`; `verify` does. |
| `sampleSize` | `sampleSize` | Events analysed. |
| `assuranceLevel` | `assuranceLevel` | Same four values. |
| `subjectProfile` | `subjectProfile` | `receipt` or `release_gate`; `public_model` is not used. |
| `evidence[]` | `evidence[]` | ResourceDescriptors with `digest` and `mediaType`. |
| `harness {name, version, digest}` | `harness {name, version, uri, ...}` | No digest of the harness artefact. |
| `model`, `dataset`, `commitments` | not present | See above. |
| `preRegistration` | not present | |

If the proposal is merged with optional model and dataset identities, the
predicate can be emitted under the in-toto type without changing these fields.

## Canonical form and determinism

The signed payload is canonical JSON: keys sorted, no insignificant whitespace,
UTF-8. These are the rules of RFC 8785 for the subset used; the number rules of
RFC 8785 are avoided by never writing a float (non-integer quantities are
decimal strings, and the code refuses a float). Ed25519 signatures are
deterministic. The same report, options and key therefore always give the same
envelope, byte for byte.

The envelope follows DSSE protocol v1.0.2 (`secure-systems-lab/dsse`): the
signature covers `PAE("application/vnd.in-toto+json", payload)`, never the
envelope JSON. `keyid` is the first 16 hexadecimal characters of the SHA-256 of
the raw public key; it is a hint and plays no part in verification.

## What `verify` checks

1. The envelope is well formed and at least one signature verifies with the
   public key you gave, over the exact payload bytes.
2. The payload is an in-toto Statement v1 with the `privacy-test/v1` predicate
   and a subject with digests.
3. Each claim's `passed` agrees with its value and threshold, and the overall
   `passed` agrees with the claims.
4. Every `--artifact FILE` has a SHA-256 that appears in the subject or the
   evidence; `--commit` matches a `gitCommit` subject.

Digests for which you gave no file are listed as "not checked". A valid
signature tells you the holder of the key signed this result. Whether you trust
that key is your decision: obtain the public key through a channel you trust.

## Keyless signing with Sigstore

AgentLeak does not sign with Sigstore itself, and there is no `--keyless` flag:
it could not be tested offline in this project, so it is not shipped. To get a
keyless signature bound to a GitHub Actions identity, write the predicate and
let `cosign` build and sign the Statement:

```yaml
permissions:
  id-token: write   # lets cosign obtain the workflow's OIDC identity
  contents: read

steps:
  - uses: actions/checkout@v4
  - uses: sigstore/cosign-installer@v3
  - run: pip install agentleak
  # The report is named after the run id of the trace: reports/<run_id>.json.
  - run: agentleak run --trace traces/latest.json --format json --output reports || true
  - run: agentleak attest reports/RUN_ID.json --format predicate --threshold 80
  - run: >
      cosign attest-blob reports/RUN_ID.json
      --predicate reports/RUN_ID.predicate.json
      --type https://agentleak.org/attestation/privacy-test/v1
      --bundle reports/RUN_ID.sigstore.json --yes
```

Verify with:

```bash
cosign verify-blob-attestation reports/RUN_ID.json \
  --bundle reports/RUN_ID.sigstore.json \
  --type https://agentleak.org/attestation/privacy-test/v1 \
  --certificate-identity "https://github.com/OWNER/REPO/.github/workflows/WORKFLOW.yml@refs/heads/main" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

The flags are those of `cosign attest-blob` and `cosign verify-blob-attestation`
as documented in `sigstore/cosign` at commit
`f3f035b91096657a55e06b250a0c60218b92c76d` (2026-12-21). This workflow was not
executed by AgentLeak's test suite. In it, cosign builds the Statement with the
report as the only subject, and it sends the signature to the public Sigstore
transparency log: use it only if publishing the report's digest and your
workflow identity is acceptable.

## CycloneDX 1.7 declarations

```bash
agentleak attest reports/run_healthcare_001.json --format cyclonedx \
  --framework gdpr --framework law25
```

writes `reports/run_healthcare_001.cdx.json`, a CycloneDX 1.7 BOM whose
`declarations` carry the same evidence. Without `--framework`, every framework
the report assessed is included.

| CycloneDX | Content |
| --- | --- |
| `definitions.standards[]` | One per framework; one `requirement` per control, with the citation as `identifier` and AgentLeak's wording of the obligation as `text`. |
| `declarations.targets.components[]` | The agent that was tested. |
| `declarations.assessors[]` | The evaluator; `thirdParty` is true only with `--assurance-level third_party`. |
| `declarations.evidence[]` | The report (by SHA-256), each leaked finding with its masked value only, each action-plan step. |
| `declarations.claims[]` | One per assessed control: what the run observed. |
| `declarations.attestations[].map[]` | A control without finding lists its claim under `claims`; a control at risk lists it under `counterClaims` with the action plan as `mitigationStrategies`; a control the run could not assess lists neither. |
| `declarations.affirmation.statement` | The same non-claims as the in-toto predicate. |

No `conformance.score` or `confidence.score` is written. A test run does not
establish conformance with a legal or normative text; the rationale says what
was observed and leaves the judgement to the reader.

The output is validated in the test suite against the official
`bom-1.7.schema.json` (CycloneDX/specification, commit
`52dc6af1178c975df9b4e880ed34fee682daa7de`, Apache-2.0), vendored under
`tests/fixtures/cyclonedx/`. The BOM is not signed by this command: CycloneDX
signatures use JSF, which AgentLeak does not implement. Sign the in-toto form,
or use an evidence pack, whose manifest covers the BOM
([evidence-pack.md](evidence-pack.md)).

## OWASP AIVSS block (optional)

```bash
agentleak aivss reports/run_healthcare_001.json
```

writes a copy of the report with an `aivss` block. The block never changes the
AgentRisk score, the verdict, the gate or the compliance posture.

The source is "OWASP AIVSS, Agentic AI Vulnerability Scoring System V1.0",
version 1.0 of 22 December 2026
(<https://aivss.owasp.org/assets/OWASP-AIVSS-v1.0.pdf>, SHA-256
`f9d0a9d0bb05a3ac5e12d759bb05d439086628744f4183cba987443a3f90f312`, repository
commit `2cd0fa9daf47613f51530029539facc0fd3b8991`). AIVSS v1.0 is not a
formula. Five categorical agentic metrics (LC, CP, AP, RH, ES) select an Agentic
Effect Class through an ordered rule ladder, and a table gives AIVSS from the
severity band of a CVSS v4.0 score and that class.

What AgentLeak implements, each part checked in the tests against the worked
examples of the specification (Table 15 and sections 8.1 to 8.3):

- the vector string `AIVSS:1.0/LC:_/CP:_/AP:_/RH:_/ES:_`;
- the Effect Class ladder (section 6.6) with its minimum and maximum over
  unknown values;
- Table 11 (the ordinal U) and Table 12 (AIVSS, with the higher-of rule).

What a report gets by default:

- each finding's OWASP ASI identifiers, from the channel mapping in
  `agentleak.core.security_frameworks` (`tool_call` to ASI02, `shared_memory`
  and `inter_agent_message` to ASI07; other channels have no ASI entry);
- the vector `AIVSS:1.0/LC:X/CP:X/AP:X/RH:X/ES:X`, class AX (range A0 to A2), U
  range 0 to 10, and **no AIVSS value**.

The reason is in the specification. AIVSS takes a CVSS v4.0 score as input, and
AgentLeak does not assign CVSS metrics to a leak finding. And section 6
requires the value X when evidence does not settle a metric: a trace shows that
a value reached a channel, not whether attacker language controlled the path,
whether attacker-influenced state persists, or whether control crossed a trust
boundary. An assessor who has determined these can supply them:

```bash
cat > assessment.json <<'JSON'
{"finding_012": {"cvss_score": 7.8, "LC": "I", "CP": "N", "AP": "N", "ES": "M"}}
JSON
agentleak aivss reports/run_healthcare_001.json --assessment assessment.json
```

and the lookup rules are applied (here: class A1, AIVSS 8.7, range 8.7 to 9.5
because RH is unknown).

Not implemented: CVSS v4.0 scoring itself; `boundary_adjacent_aivss` (the text
and the reference calculator disagree on which scores qualify); the SSVC
decision overlay; domain profiles; the remaining report fields of section 9.1.
The specification carries no licence statement, so only identifiers, labels and
table values are used. The repository marks the Effect Class as "unvalidated"
and the decision overlay as experimental; treat AIVSS values accordingly.

## Python API

```python
from agentleak.attest import build_statement, statement_bytes, sign, verify, check_statement
from agentleak.core.signing import load_public_key

statement = build_statement("reports/run.json", trace="traces/latest.json", threshold=80)
envelope = sign(statement_bytes(statement), "attest-key.pem")

payload, keyid = verify(envelope, load_public_key("attest-key.pem.pub"))
result = check_statement(payload, artifacts=["reports/run.json"])
```

## Limits

- The signature binds a result to a key. It does not prove the run happened on
  the machine or the code the signer names, unless the subject digests are
  checked against artefacts you obtained independently.
- `assuranceLevel` is the signer's own declaration and is not corroborated.
- A passing result reflects what the listed detector tiers observed on one
  trace. See [compliance.md](compliance.md) for what a trace cannot show.
- `agentleak certify` ([certification.md](certification.md)) is a different
  thing: a certificate signed by AgentLeak Cloud. An attestation is signed by
  you, locally.
