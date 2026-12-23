<!--
SPDX-FileCopyrightText: 2026 AgentLeak contributors
SPDX-License-Identifier: MIT
-->
# Evidence pack and privacy impact assessment drafts

Two commands turn a report into documents a compliance officer or an auditor
can file:

- `agentleak evidence-pack` writes one dossier per framework, with the
  attestation, CycloneDX declarations and a manifest of SHA-256 digests.
- `agentleak pia` prefills a draft privacy impact assessment: a Québec Law 25
  "évaluation des facteurs relatifs à la vie privée" or a GDPR Article 35 DPIA.

Both produce **evidence of testing**. A dossier does not say the agent meets a
framework, and a draft assessment is not legal advice. Both run offline and
carry masked values only.

The commands below were run end to end on the bundled scenario
`healthcare_patient_summary` with AgentLeak 0.31.0.

## Evidence pack

```bash
pip install 'agentleak[sign]'
agentleak run --scenario healthcare_patient_summary --format json --output reports   # exits 1: the scenario leaks
agentleak evidence --keygen attest-key.pem

agentleak evidence-pack reports/run_healthcare_001.json \
  --framework gdpr --framework law25 --framework eu_ai_act \
  --sign-key attest-key.pem -o evidence-pack

agentleak evidence-pack verify evidence-pack --public-key attest-key.pem.pub
```

```text
✓ evidence pack: evidence-pack (13 files, 3 framework(s))
  attestation: attestation.intoto.dsse.json (signed)
✓ 13 file(s) match manifest.json (sha256 b7168df8...)
✓ manifest and attestation signed by key a3a9cc683ccc7ba7
```

Use `--all-in-scope` instead of `--framework` for every framework the report
assessed (24 unless the project narrowed its scope). The framework ids are
those of [compliance.md](compliance.md): `gdpr`, `law25`, `eu_ai_act`, `hipaa`,
`iso_42001`, `pipeda`, `ccpa`, and so on. `--trace`, `--commit`, `--subject`
and `--threshold` have the same meaning as for
[`agentleak attest`](attestation.md).

### Language

Use `--lang fr` for a French index and French Markdown and HTML dossiers.
The headings, tables, result descriptions, notes and limits use French.
Each dossier explains that the original catalogue text stays in English,
including the control names, obligations, reasons for findings and suggested
fixes. The JSON dossiers and the report keep their original keys and values.

English is the default. The manifest records `lang` for French packs and
packs with exports. A missing `lang` means `en`. This keeps English packs
without exports byte-identical to earlier packs, including with `--lang en`.

### Layout

```text
evidence-pack/
  report.json                     the report, byte for byte
  attestation.intoto.dsse.json    in-toto Statement in a DSSE envelope (attestation.intoto.json when unsigned)
  evidence.cdx.json               CycloneDX 1.7 declarations for the chosen frameworks
  controls.csv                    control inventory with --export csv
  assessment-results.oscal.json   OSCAL assessment results with --export oscal
  frameworks/gdpr.json            the dossier as data (schema agentleak.evidence-dossier/1)
  frameworks/gdpr.md              the dossier as Markdown
  frameworks/gdpr.html            the dossier as one self-contained HTML file
  index.md                        what the pack holds
  manifest.json                   SHA-256 and size of every file above
  manifest.dsse.json              the manifest signed with the same key (signed packs only)
```

The output directory must be new or empty. There is no PDF: print the HTML file
from a browser when a paper copy is needed. The HTML loads nothing from the
network.

### What a dossier contains

1. **Scope of the framework**: name, reference and who it binds, as the
   catalogue states it. Whether it applies to you is not something a run can
   establish.
2. **What was tested**: tool and version, run, scenario, report digest,
   detection mode and the tiers that ran, events analysed, channels with
   events, the number of sensitive values that left the agent (numerator) over
   the number it handled (denominator), with the definition of the denominator,
   risk index, score and verdict.
3. **Controls**: every control of the framework in the catalogue, with the
   citation of the article or clause, the obligation in AgentLeak's wording,
   the result (at risk, no finding, not assessed, informational), the number of
   findings matched over the leaked findings of the run, the severity, and the
   notification deadline the disclosure would start in production.
4. **Findings behind the controls at risk**: finding id, event, channel, sender,
   recipient, data type, level, masked value and detector. Never the raw value.
5. **Action plan**: the steps of the report's action plan that clear a control
   of this framework.
6. **What this test does not cover**: the general limits of a run, the channels
   with no event in the trace, the controls not assessed, and the framework's
   own list of duties that a trace cannot show.
7. **Attestation**: file, whether it is signed, key id and digest.

A report written with redaction off holds raw values; `evidence-pack` refuses
it instead of copying them into a file meant to be shared.

### Verification

`agentleak evidence-pack verify DIR` checks that every file listed in
`manifest.json` exists with the listed SHA-256 and that the directory holds no
other file. That shows the files agree with each other. With
`--public-key`, it also checks the signature on the manifest, the signature on
the attestation, and that the attestation names the digest of `report.json`. A
person who edits a dossier and rewrites the manifest passes the first check and
fails the second, so share the public key through a channel the reader trusts.
Exit code 0 when valid, 1 otherwise.

The same report, options and key give the same pack, byte for byte.

### OSCAL assessment results

`--export oscal` writes `assessment-results.oscal.json`, in the format of the
NIST Open Security Controls Assessment Language, release 1.2.3. It holds one
result per framework. The output was validated against the JSON schema of that
release for all 24 frameworks.

- **A control at risk** has an observation and a finding. The finding targets
  AgentLeak's own test objective (`<control>.agentleak-no-disclosure`), not the
  provision, and its state is `not-satisfied`.
- **A control without finding** has an observation and no finding. OSCAL offers
  only `satisfied` and `not-satisfied`, and a test that found nothing does not
  show that a provision is satisfied.
- **A control not assessed** is listed under `exclude-controls`.
- OSCAL requires a link to an assessment plan. The run has none, so the link
  points to a note in the same file that says so.

Control ids are those of AgentLeak's catalogue. They do not resolve in a NIST
or other published OSCAL catalogue.

### Putting evidence into a GRC tool

Generate the pack and verify it before uploading any files.

```bash
agentleak evidence-pack reports/run_healthcare_001.json \
  --framework law25 --framework gdpr --lang fr \
  --export csv -o review
agentleak evidence-pack verify review
```

You can upload these files as evidence of testing. No vendor was tested.
AgentLeak does not connect to a GRC tool or send it any data.

1. Import `controls.csv` as UTF-8 with comma separators. Each selected
   framework contributes one row per control. Map `framework_id` and
   `control_id` together to the corresponding record. Keep `citation` for review.
2. Keep `status` and `finding_count` together. The count is the number of
   findings the report links to that control. `at_risk` calls for review.
   `ok` means the run found no matching disclosure. `info` is informational
   and `not_assessed` means the run did not assess the control. A zero count
   does not establish that the control is met.
3. Attach the HTML dossier named by `evidence_file`, a path relative to the
   pack directory. Retain `run_id`, `report_sha256`, `engine_version` and
   `date` with the attachment. The date is the report's generation timestamp.
   The engine version comes from the report and is blank if absent.
4. Keep the original pack and its manifest together for verification. A
   spreadsheet may rewrite the CSV when saving it. Work on a copy.

The exporter prefixes text that could start a spreadsheet formula with an
apostrophe. Import identifiers as text to preserve their spelling.

## Privacy impact assessment drafts

```bash
agentleak pia reports/run_healthcare_001.json --template law25
agentleak pia reports/run_healthcare_001.json --template gdpr-dpia --format html
```

```text
✓ draft (law25, fr): reports/run_healthcare_001.pia-law25.fr.md
  21 field(s) left for the organisation. Draft prepared from test evidence, not legal advice.
```

| Option | Values |
| --- | --- |
| `--template` | `law25` (Québec EFVP) or `gdpr-dpia` (GDPR Art. 35). |
| `--lang` | `fr` or `en`. Default: `fr` for `law25`, `en` for `gdpr-dpia`. |
| `--format` | `markdown` (default), `html`, `json`. |
| `--config` | The `agentleak.yaml` of the agent, to prefill the defences configured. |
| `-o` | Output file, or `-` for standard output. |

### What is prefilled, and what is not

Prefilled from the report:

- the system as the trace shows it (agent, components, channels with events);
- the data categories that left the agent, with their AgentRisk level, their
  sensitivity group, where they entered and the channels they left by;
- the flows per channel, sender and recipient;
- the sensitive categories observed;
- the measures the run can show: the test itself, the declared privacy policy,
  the cross-session check, and with `--config` the runtime sanitizer, value
  masking, raw-trace storage and the release gate;
- the result per provision of Law 25 or of the GDPR;
- one risk per observed flow, with the mitigation strategy of the action plan;
- the action plan.

Left as marked blanks ("TO BE COMPLETED BY THE ORGANISATION", in French "À
COMPLÉTER PAR L'ORGANISATION"), because a test cannot know them: the purpose of
the project, the legal basis, necessity and proportionality, the categories of
persons concerned, storage periods, roles, consultations (the person in charge
of the protection of personal information, the data protection officer, the
people concerned), the likelihood and severity of each risk, and approval.

Without `--config`, the runtime defences are reported as not recorded in the
report, never as absent.

### Structure and sources

The section structure follows official guidance, read on 2026-12-22. The
guidance is used as an outline. Its text is not reproduced, and the drafts are
neither produced nor endorsed by the publishers.

**Law 25 template.** Section order of the report template of the Commission
d'accès à l'information du Québec: summary, 1. description of the project and
of the object of the assessment, 2. roles and responsibilities, 3. personal
information involved and extent of the assessment, 4. conformity with the
obligations and principles, 5. risks and mitigation strategies (by phase:
collection, use, communication, retention and destruction), 6. action plan,
7. approval and versions, attached documents.

- Commission d'accès à l'information du Québec, "Modèle de rapport
  d'évaluation des facteurs relatifs à la vie privée", version 1.1, April 2024.
  <https://www.cai.gouv.qc.ca/uploads/pdfs/CAI_GAB_RAP_EFVP.docx>
- Commission d'accès à l'information du Québec, "Réaliser une évaluation des
  facteurs relatifs à la vie privée. Guide d'accompagnement à la démarche et à
  sa documentation", version 3.1, April 2024.
  <https://www.cai.gouv.qc.ca/uploads/pdfs/CAI_GU_EFVP.pdf>
- Act respecting the protection of personal information in the private sector,
  CQLR c. P-39.1, sections 3.3, 17 and 21, French text updated to 15 October
  2026. <https://www.legisquebec.gouv.qc.ca/fr/document/lc/P-39.1>

The guide states that it is not mandatory and that the Act prescribes neither
the content nor the form of the report. It may be reproduced with attribution
for non-commercial use; AgentLeak reuses its section headings only. The English
headings of the `--lang en` variant are AgentLeak's translation. The grouping
of channels into the template's phases (messages between agents as use; tool
calls and the final answer as communication; shared memory, logs and generated
files as retention) is AgentLeak's, and the draft says so.

**GDPR template.** The four points of Article 35(7): (a) a systematic
description of the processing and its purposes, (b) an assessment of necessity
and proportionality, (c) an assessment of the risks to the rights and freedoms
of data subjects, (d) the measures envisaged to address the risks. The fields
inside each point, the section on interested parties (Article 35(2) and 35(9))
and the risk table follow Annex 2 of WP 248 rev.01. A screening table lists the
nine criteria of WP 248 rev.01 for processing "likely to result in a high
risk"; the run can give an indication for one of them (sensitive data).

- Regulation (EU) 2016/679, Articles 35 and 36.
  <https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0679>
- Article 29 Data Protection Working Party, "Guidelines on Data Protection
  Impact Assessment (DPIA) and determining whether processing is 'likely to
  result in a high risk' for the purposes of Regulation 2016/679", WP 248
  rev.01, adopted 4 April 2017, last revised and adopted 4 October 2017,
  endorsed by the European Data Protection Board.
  <https://ec.europa.eu/newsroom/article29/items/611236>

The run covers disclosure only. Annex 2 of WP 248 also asks for undesired
modification and disappearance of data to be assessed; those are blanks.

## Limits

- A dossier or a draft rests on one run on one input. Bundled scenarios use
  synthetic data, so the categories observed are those of the scenario.
- Only data the detectors of the run recognise is reported. A control without
  finding is not shown to be met.
- The mapping of a finding to a provision is AgentLeak's reading, made to help
  a reviewer. Whether a provision applies and is met is a judgement for the
  organisation and its advisers.
- The French privacy impact assessment drafts include French wording for
  obligations, the action plan and duties a trace cannot show for Law 25 and
  the GDPR. Evidence dossiers retain the original catalogue text.

## Python API

```python
import json, hashlib
from agentleak.evidence_pack import build_pack, verify_pack, build_pia, to_markdown

manifest = build_pack("reports/run.json", "evidence-pack", frameworks=["gdpr", "law25"])
verify_pack("evidence-pack")

raw = open("reports/run.json", "rb").read()
draft = build_pia(json.loads(raw), hashlib.sha256(raw).hexdigest(), "law25", "fr")
print(to_markdown(draft["document"]))
```
