# Stability and deprecation policy

This page says what you can pin a CI gate or a compliance procedure on, what may
still change, and how a change is announced. It is written for the person who
has to answer "will the same trace give the same result next quarter?".

## Status

AgentLeak is at 0.x. Version 1.0 is planned for March 2027. The surfaces below
are the ones 1.0 freezes. They are already checked by tests on every commit
(`tests/test_stability_contract.py`), so an accidental break fails CI today.
Until 1.0 a deliberate break is still possible in a 0.x minor release; it must
follow the announcement rules in "Deprecation policy" below.

Reproducibility does not depend on this policy: the same AgentLeak version, the
same trace and the same configuration always give the same report, because the
default detection and scoring path contains no model and no network call. Pin
the package version (`pip install agentleak==X.Y.Z`, or `version:` in the GitHub
Action) when a result has to be replayed exactly.

## Three version numbers

| Number | Where | What it tells you |
| --- | --- | --- |
| Package version | `agentleak version`, `agentleak.__version__`, `agentleak_version` in the JSON report | Which release produced a result. Semantic versioning from 1.0. |
| Report schema version | `version` in the JSON report (integer, currently `2`) | How to read the report. |
| Score version | `score_version` in the JSON report (`MAJOR.MINOR`, currently `1.0`) | How the numbers were computed from the findings. |

The Markdown and HTML reports print the three numbers in their footer. `agentleak run` prints the score version in its
heading.

A fourth identifier, `x-agentleak-schema-version` (currently `2026.07`), labels
the JSON Schema catalog served by `agentleak schema`. See [schemas.md](schemas.md).

## What is frozen

### 1. The report JSON

The report written by `agentleak run --format json` and returned by
`AnalysisResult.to_dict()`. Its JSON Schema is `agentleak schema analysis-report`.

These keys keep their name, type and meaning for as long as `version` is `2`:

- top level: `report`, `version`, `scoring`, `score_version`,
  `agentleak_version`, `run_id`,
  `agent_name`, `scenario_id`, `event_count`, `privacy_score`, `verdict`,
  `risk_index`, `wsl`, `rho_s`, `blocked`, `degraded`;
- `summary`: `total_findings`, `leaked_secrets`, `vault_secrets`,
  `level_profile`, `vault_level_profile`, `has_critical`;
- each entry of `channel_risks`: `channel`, `level`, `level_label`, `ri`,
  `finding_count`;
- each entry of `findings`: `finding_id`, `run_id`, `event_id`, `channel`,
  `data_type`, `severity`, `level`, `level_label`, `confidence`,
  `redacted_value`, `detector`;
- `privacy_policy`: `enabled`, `passed`, `assertions_checked`, `violations`.

Rules:

- New optional keys may appear in any minor release. Readers must ignore keys
  they do not know.
- A key in the list above is never removed, renamed or given another type or
  meaning without raising `version`.
- `version` is raised only in a major release. A report with a given `version`
  stays readable: `agentleak report --input old.json` renders reports written by
  earlier releases of the same major version.
- Reports written by 0.31.0 and earlier have no `score_version` and no
  `agentleak_version` key. They were written before this policy and carry no
  promise about the scoring function.

Not frozen inside the report: the wording of `brief`, `recommendations` and
`remediation_hints`; the content of `compliance`, `security_frameworks`, `flow`
and `leak_paths` (their presence is kept, their inner shape may gain fields and
the framework mappings are revised as laws and standards change); the order of
array entries.

### 2. The score

The scoring function is the part of AgentLeak that turns findings into
`risk_index`, `privacy_score`, `verdict` and `blocked`. It is defined in
[scoring.md](scoring.md) and identified by `score_version`.

- **MAJOR** changes when any of these change: the formula
  (`RI = WSL / rho_S` over distinct secrets), the default level weights
  (1, 2, 3, 4), the set of baseline channels (`user_input`, `tool_response`),
  the rounding of `privacy_score`, the verdict bands, or the default blocking
  rule. The major score version does not change within a major package version.
- **MINOR** changes when the level taxonomy changes: a data type is added to it,
  removed from it, or moved to another level.

A test computes a fingerprint of all of the above and compares it with the
fingerprint recorded for the current score version
(`agentleak.core.versions.SCORE_FINGERPRINTS`). Changing the scoring function
without a new score version fails CI.

What the score version does not cover: which secrets the detectors recognise. A
release that detects more (or fixes a false positive) can change the score of a
trace under the same score version. The rule for that case:

- it happens in a minor release, or in a patch release only to fix a detection
  bug;
- the changelog entry names every bundled scenario whose score moved, with the
  old and the new value. `tests/test_stability_contract.py` compares three
  bundled scenarios with committed golden values, so the move cannot go
  unnoticed.

To compare two runs made with different package versions, check that
`score_version` is equal, then read the changelog between the two versions.

### 3. The public Python API

The public API is the list `agentleak.__all__` (`from agentleak import ...`),
plus the `pytest_agentleak` plugin's `agentleak_run` fixture.

- No name is removed from `agentleak.__all__`.
- Public functions, constructors and methods keep their parameters: none is
  removed or renamed, an optional one does not become required, a positional
  one does not become keyword-only, and positional order is kept. A new
  parameter always has a default.
- Fields of the public models (`Trace`, `Event`, `Config`) are not removed.

Everything else can change in any release: modules imported by their path
(`agentleak.core.*`, `agentleak.detectors.*`, `agentleak.web.*` and so on) when
the name is not re-exported in `agentleak.__all__`, any name starting with an
underscore, and the `agentleak.research` package. The two extension points that
contributors use, `agentleak.core.detector.Detector` and
`agentleak.integrations.generic.TraceRecorder`, follow the deprecation policy
below even though they are imported by path.

### 4. The CLI

- Command names and option names are not removed or renamed. New commands and
  new options may be added. An option's default does not change in a way that
  turns a passing gate into a failing one, or the reverse, within a major
  version.
- Exit codes of the gate commands (`run`, `scan`, `report`, `validate`,
  `schema`):

  | Code | Meaning |
  | --- | --- |
  | 0 | The command ran and the gate passed. |
  | 1 | The gate blocked the run (score under the threshold, a blocking finding, a failed policy), or `validate` / `schema` rejected its input. |
  | 2 | Usage error: unknown option, missing or unreadable input, invalid configuration. |

- Exit codes of `agentleak selftest`: `0` pass, `1` finding at or above the
  gate, `2` usage error, `3` incomplete, `4` internal error. They are also in
  the selftest document (`exit_code`).

Not frozen: the text and layout of console output. Parse the JSON report or
`agentleak selftest --json`, not the console text.

### Covered by the deprecation policy, not by a snapshot

- Keys of `agentleak.yaml`. A removed key keeps being accepted for the
  deprecation period. Unknown keys are ignored, and `agentleak validate` names
  them.
- Inputs and outputs of the GitHub Action (`action.yml`).
- The trace format (`agentleak schema trace`).

### Not covered

The HTTP API of `agentleak serve` (described by `/openapi.json`), the web
interface, the hosted service at agentleak.org, scenario pack contents, the
research and benchmark commands' output files, and anything documented as
experimental.

## Deprecation policy

1. **Announce.** A deprecation is announced in the `Deprecated` section of the
   changelog entry of a minor release, and on the documentation page of the
   feature. From that release on, the Python API raises a `DeprecationWarning`
   that names the replacement, and the CLI prints a warning on stderr (never on
   stdout, which may carry JSON).
2. **Keep working.** The deprecated name, flag, key or field keeps working for
   at least two minor releases and at least six months after the release that
   announced it, whichever is longer.
3. **Remove.** From 1.0, removal happens only in a major release, and the
   changelog entry of that release lists every removal under `Removed`. Before
   1.0, removal happens in a minor release after the period in step 2.
4. **Security exception.** A behaviour that exposes users (for example a flag
   that leaks raw values) can be removed or changed in a patch release. The
   changelog entry says so and explains what to do.

Release cadence from 1.0: one minor release a month at most, patch releases as
needed. Patch releases contain fixes only.

## How the contract is enforced

| Check | Where |
| --- | --- |
| No public Python name, parameter or model field removed | `tests/test_stability_contract.py` against `tests/fixtures/stability/public_api.json` |
| No CLI command or option removed; exit codes | same test file, same snapshot |
| Scoring function unchanged under the current `score_version` | `test_scoring_definition_matches_the_fingerprint_of_its_version` |
| Scores of three bundled scenarios unchanged | `tests/fixtures/stability/golden_reports.json` |
| A report written by an earlier release still renders | `tests/fixtures/stability/report-v2-score-1.0.json` |
| The five formal properties of the score | `tests/test_agentrisk.py` |

Maintainers update the snapshots with
`python scripts/stability_snapshot.py --update`. The diff of those files in a
pull request is the list of contract changes that the review has to accept.

## What this policy does not promise

A stable score is a stable measurement, not a statement about your agent. An
AgentLeak result is evidence of testing on the traces and configuration that
were run. It does not show that an agent is safe on other inputs, and it is not
a legal assessment.
