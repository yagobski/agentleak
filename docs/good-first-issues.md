# Starter issues

Twenty changes that are small, useful and well bounded. Each one names the
files to read, what "done" means and how to test it. They are listed here so
that a maintainer can open them as GitHub issues with the `good first issue`
label; if you want one that is not opened yet, open it yourself and say you
are taking it.

Before you start: [CONTRIBUTING.md](../CONTRIBUTING.md) for the setup,
[AGENTS.md](../AGENTS.md) for the map of the code, and
[stability.md](stability.md) for what must not change by accident. Every
change needs a test that fails without it. Use synthetic data only.

Sizes: **S** is an hour or two, **M** is an afternoon, **L** is a day or more.

## Detection

### 1. Add a regex-tier detector for vehicle identification numbers (M)

A VIN is recognised only by the optional Presidio tier
(`src/agentleak/detectors/presidio_detector.py`, the `VIN` entry of the entity
map). The default tier misses it.
[`examples/contributing/vin_detector.py`](../examples/contributing/vin_detector.py)
is a working draft written for the guide.

- Read the specification of the check digit, cite it with its version or date
  in the module docstring, and correct the draft where it differs.
- Move it to `src/agentleak/detectors/`, register it and add the toggle, as
  [contributing-detectors.md](contributing-detectors.md) describes.
- Done when: tests cover valid values, look-alikes and malformed input;
  `python scripts/detection_quality.py` shows no new false positive; the pull
  request lists the bundled scenarios whose score moved (probably none).

### 2. Add a check-digit validator for one more national identifier (M)

`src/agentleak/detectors/checksums.py` validates identifiers for about a dozen
countries; the rules that use them are in
`src/agentleak/detectors/national_ids.py` (`RULES`). Pick one that is missing,
for example the Portuguese NIF or the Swiss AHV number.

- Implement the validator from the issuing authority's published rule, and
  name the source in the docstring. Do not copy another library's code.
- Add a rule to `RULES` and cases to `tests/test_checksums.py`: one valid
  value, and the same value with one digit changed.
- Done when: `pytest tests/test_checksums.py tests/test_checksums_unicode_digits.py`
  passes and the detection-quality script shows no new false positive.

### 3. Check the time budget inside the post-detection passes (M)

`AgentLeakRunner.analyze` (`src/agentleak/core/runner.py`) checks the analysis
time budget between events and once before each later pass
(`_add_obscured_copies`, `_add_verbatim_copies`, `_annotate_provenance`). On a
trace with many findings those passes loop for a long time between two checks.

- Call `agentleak.core.budget.check()` inside their outer loops.
- Done when: a test in the style of
  `test_runner_stops_between_events_and_leaves_no_thread`
  (`tests/test_analysis_limits.py`) shows that a budget which expires during a
  pass stops it, and results without a budget are unchanged
  (`tests/test_stability_contract.py` still passes).

## Reports and versions

### 4. Put the score version in the selftest document (S)

The report has `score_version` and `agentleak_version`
(`src/agentleak/core/report.py`). The document printed by
`agentleak selftest --json` does not (`src/agentleak/selftest/document.py`,
`build_document`).

- Add both keys, declare them in `src/agentleak/selftest/schema.py`, raise the
  document's `SCHEMA_VERSION` to `1.1` (an added optional field), and document
  them in `docs/selftest-agents.md`.
- Done when: `tests/test_selftest.py` asserts the keys and the schema test
  still validates the document.

### 5. Put the score version in SARIF run properties (S)

`src/agentleak/interop/sarif.py` writes `privacyScore`, `riskIndex`, `verdict`
and `blocked` in the run's `properties`, without saying which scoring function
produced them.

- Add `scoreVersion` when the report has `score_version`.
- Done when: `tests/test_sarif_trace.py` covers a report with and without the
  key.

### 6. Show the score version in the web interface (M)

The run view does not show `score_version` or `agentleak_version`
(`src/agentleak/web/frontend/src/features/ResultSummary.tsx`; types in
`src/agentleak/web/frontend/src/lib/api.ts`).

- Show both in the summary's details, and nothing for older runs that lack
  the keys.
- Done when: a vitest spec in `src/agentleak/web/frontend/src/test/` covers
  both cases and `npm run build` passes. Ask in the issue who rebuilds the
  committed bundle.

### 7. Warn when `agentleak compare` compares two score versions (S)

`agentleak compare RUN_A RUN_B` (`src/agentleak/cli.py`, `compare`; data from
`Store.compare_runs` in `src/agentleak/core/store.py`) prints score deltas. If
the two stored reports have different `score_version` values, the delta mixes
two scoring functions.

- Print a warning on stderr naming both versions. Treat a missing key as
  "unknown".
- Done when: a test in `tests/test_cli.py` stores two runs, edits one
  report's `score_version`, and asserts the warning.

### 8. Say which score version a re-rendered report used (S)

`agentleak report --input old.json` (`src/agentleak/cli.py`, `report`)
renders a stored report with the current templates. When the stored
`score_version` differs from `agentleak.core.versions.SCORE_VERSION`, say so
in one line on stderr, so nobody reads old numbers as current ones.

- Done when: a test covers equal, different and missing versions, and the
  exit code stays 0.

## Server

### 9. Publish the analysis limits in `/api/meta` (S)

`AnalysisLimits.describe()` (`src/agentleak/web/analysis_limits.py`) returns
the body cap and the time budget, and nothing calls it. A client cannot learn
the limits before it hits them.

- Add them to `GET /api/meta` in `src/agentleak/web/app.py` under an
  `analysis_limits` key, and document the key in `docs/public-api.md`.
- Done when: `tests/test_analysis_limits.py` asserts the values for the
  default, a configured and a local-mode server.

### 10. Count traces the OTLP receiver could not analyze (M)

`OtlpIngest.finalize` (`src/agentleak/web/otlp_api.py`) skips a trace whose
analysis raises, including one stopped by the time budget, and leaves no
record of it.

- Count skipped traces per project, with the exception class as the reason
  (never the trace content), and return the count in the JSON
  `partialSuccess` message of the request that triggered the analysis.
- Done when: `tests/test_otlp_api.py` covers a failing analysis and shows that
  the other traces of the batch are still stored.

### 11. End a proxy session promptly after an oversize server line (M)

`McpProxy.run` (`src/agentleak/mcp_proxy.py`) stops the server when it sends a
line over the bound, but the main loop keeps waiting for the client's next
line before it returns.

- Make the main loop notice that the reader has stopped (for example by
  closing the proxy's side of the client stream, or a flag checked after each
  line), without adding a busy loop.
- Done when: a test in `tests/test_bounded_io.py` keeps the client's stdin
  open and the proxy still exits within a few seconds.

## CLI

### 12. `agentleak init` should not rewrite the sample trace (S)

`init` (`src/agentleak/cli.py`) writes `traces/example_trace.json` on every
run, even when the file exists and `--force` is not given. The configuration
file next to it is protected; the trace is not.

- Keep an existing file unless `--force` is given, and say which happened.
- Done when: `tests/test_cli.py` covers both cases.

### 13. `agentleak scenarios --json` (S)

`agentleak scenarios` (`src/agentleak/cli.py`) prints text for people. A
script that wants the list has to parse it.

- Add `--json`, valid with no option, `--packs` and `--pack ID`, printing one
  JSON document on stdout and nothing else.
- Done when: tests parse the output for the three forms. The new flag makes
  `tests/test_stability_contract.py` fail until you run
  `python scripts/stability_snapshot.py --update`; that is expected.

### 14. Check a scenario pack file from the CLI (M)

[`examples/contributing/check_pack.py`](../examples/contributing/check_pack.py)
checks a pack file against the rules of the bundled packs. It is an example
script, not an installed command.

- Move `check_pack` into `src/agentleak/scenarios/` and expose it as
  `agentleak scenarios --check FILE` (exit 0, or 1 with the problems listed).
  Keep the example script as a thin wrapper so the guide still runs.
- Done when: `tests/test_contributing_examples.py` still passes and new tests
  cover the command.

### 15. Run a scenario from a pack file (M)

`agentleak run --pack ID --scenario SID` reads bundled packs only
(`load_pack` in `src/agentleak/scenarios/packs/__init__.py`). Someone who
writes their own pack cannot run it from the CLI.

- Accept a path to a JSON file wherever a pack id is accepted (`run --pack`,
  `scenarios --pack`). A path is recognised by its `.json` suffix. The file is
  data: nothing in it is executed.
- Done when: tests run a scenario of `examples/contributing/example_pack.json`
  and cover a missing file and a file that is not a pack (exit 2).

### 16. A third provider for `agentleak init --ci` (M)

`src/agentleak/ci_scaffold.py` writes a GitHub Actions workflow or a GitLab CI
job. `examples/ci/Jenkinsfile` shows a Jenkins pipeline by hand.

- Add `jenkins` (or `circleci`) to `PROVIDERS`, with the same rules: the
  pinned AgentLeak version, the same policy file, no overwrite without
  `--force`.
- Done when: `tests/test_init_ci.py` has the equivalent of
  `test_gitlab_provider_writes_an_includable_job` for the new provider and
  `docs/ci-gate.md` mentions it.

### 17. Use the repository's default branch in `init --ci` (S)

The generated workflow triggers on `main` and `master`, and the GitLab badge
URL assumes `main` (`github_workflow` and `badge_markdown` in
`src/agentleak/ci_scaffold.py`).

- Read the default branch from `.git/refs/remotes/origin/HEAD` when it exists
  (a text file; do not run `git`), fall back to the current behaviour
  otherwise. Accept only branch names made of letters, digits, `.`, `_`, `-`
  and `/`: the value is written into YAML and Markdown.
- Done when: tests cover a repository with `develop` as default, one without
  the file, and a hostile branch name.

## Documentation

### 18. Fix the commands in `docs/releasing.md` (S)

The release steps still use paths from before the `src/` layout:
`$EDITOR pyproject.toml agentleak/__init__.py`, `ruff check agentleak/ tests/
scripts/` and `mypy agentleak/`. The files are under `src/agentleak/`, and CI
runs `ruff check .` and `mypy src/agentleak/` (`.github/workflows/ci.yml`).

- Correct the commands, and run each one once to confirm.

### 19. One set of numbers for coverage and lint (S)

`CONTRIBUTING.md` asks for coverage "at or above 70%" and `AGENTS.md` says CI
enforces 70% and that the suite has 203 tests. CI fails under 85%
(`--cov-fail-under=85` in `.github/workflows/ci.yml`), and the suite is much
larger. The pull request template and `CONTRIBUTING.md` give lint commands
that differ from the one CI runs (`ruff check .`).

- Make the three files agree with `ci.yml`, and remove the test count instead
  of updating it.
- Optional: a test that reads the coverage threshold from `ci.yml` and checks
  that `CONTRIBUTING.md` quotes the same number, in the style of
  `tests/test_published_counts.py`.

### 20. Update the hand-written workflow in `docs/ci-gate.md` (S)

The example under "To write the workflow by hand" installs
`agentleak==0.9.1`, a version from long before the current one.

- Replace the literal with a placeholder such as `agentleak==X.Y.Z` and one
  sentence telling the reader to pin the version they tested with, or generate
  the block from `agentleak.ci_scaffold.github_workflow()` in a test so that it
  cannot go stale.
- Done when: no documentation page quotes a version number that a test does
  not check.
