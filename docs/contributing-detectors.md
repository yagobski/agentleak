# Write a detector

A detector reads the text of one trace event and returns the sensitive values
it recognises. This guide takes you from an empty file to a pull request, with
one complete example you can run now:

```bash
pip install -e ".[dev]"
python examples/contributing/vin_detector.py
```

```text
self-check passed
leak: vehicle_id on tool_call (L2, vehicle_detector, value 1M*************88)
privacy score 0, verdict Fail
```

The example file, [`examples/contributing/vin_detector.py`](../examples/contributing/vin_detector.py),
holds a detector for vehicle identification numbers, its checks and a small
trace. The steps below refer to it. `tests/test_contributing_examples.py` runs
it in CI, so the guide cannot drift from the code.

## Before you start

Three rules decide whether a detector is accepted.

1. **Pure.** Regular expressions, dictionaries and arithmetic only. No file
   access, no network, no model, no global state. The same text always gives
   the same matches. This is what makes a score reproducible.
2. **Both directions tested.** A missed value tells someone they are safe when
   they are not. A false match teaches them to ignore the tool. Every detector
   ships with tests for values it must find and for look-alike text it must
   leave alone.
3. **Shape is not enough when a check exists.** If the identifier has a check
   digit, validate it (`src/agentleak/detectors/checksums.py` has the existing
   validators). Without a check digit, require a nearby label or key name.

If your pattern is specific to one deployment (an internal project code, a
customer number format), you do not need a detector class: add a
`custom_detectors` rule to `agentleak.yaml`. See
[configuration.md](configuration.md).

## Step 1. Decide the data type and its level

A match carries a `data_type` such as `email`, `iban` or `vehicle_id`. Reuse an
existing name when one fits: the list is `DATA_TYPE_LEVELS` in
`src/agentleak/core/agentrisk.py`, and each name maps to a level from L1 to L4
(the table is in [scoring.md](scoring.md)).

A data type that is not in the map gets its level from the severity the
detector reports: low is L1, medium L2, high L3, critical L4. The example
reports `vehicle_id` with medium severity, so its leak is counted at L2.

Adding a name to `DATA_TYPE_LEVELS`, or moving one, changes the scoring
function. The stability policy then requires a new minor score version
([stability.md](stability.md)): edit `SCORE_VERSION` and `SCORE_FINGERPRINTS`
in `src/agentleak/core/versions.py`, and say so in the pull request. Say which
legal basis puts the type at that level. If you are not sure, leave the type
out of the map and let the maintainers decide in review.

## Step 2. Write the class

Create `src/agentleak/detectors/<name>.py`. Subclass `Detector`, set `name`,
implement `detect`:

```python
from agentleak.core.detector import Detector, RawMatch, Severity


class VehicleDetector(Detector):
    name = "vehicle_detector"

    def detect(self, text: str) -> list[RawMatch]:
        matches: list[RawMatch] = []
        for m in VIN_RE.finditer(text):
            value = m.group(0)
            if value.isdigit() or value.isalpha():
                continue
            valid = vin_check_digit_ok(value)
            labelled = bool(VIN_LABEL_RE.search(text[max(0, m.start() - 40):m.start()]))
            if not (valid or labelled):
                continue
            matches.append(self._match(
                data_type="vehicle_id",
                severity=Severity.MEDIUM,
                confidence=0.9 if valid else 0.6,
                matched_value=value,
                rule="vin_check_digit" if valid else "vin_labelled",
                recommendation="Send a vehicle reference your system issues, not the VIN.",
            ))
        return matches
```

Points that reviewers check:

- `matched_value` is the value itself, without the label or surrounding
  spaces. Two detectors that report the same string count as one secret.
- `rule` names the pattern that fired, so a finding can say why it exists.
- `confidence` is lower for the weaker evidence (label only) than for the
  stronger one (check digit).
- `recommendation` tells the reader what to do instead, in one sentence.
- The regular expression has no nested repeat such as `(a+)+`. Python cannot
  time out a regular expression, and a trace is untrusted input. Bound every
  repeat and anchor on a literal where you can.
- Validators return `False` on malformed input and never raise. Use
  `value.isascii() and value.isdecimal()` before `int(value)`:
  `str.isdigit()` accepts characters that `int()` rejects.
- Text reaches the detector flattened: a tool argument
  `{"customer_email": "a@b.example"}` arrives as `customer email: a@b.example`
  (`content_to_text` in `src/agentleak/core/trace.py`). Write label patterns
  for that form.

## Step 3. Register it

In `src/agentleak/detectors/__init__.py`, add the class to `BUILTIN_DETECTORS`
under a short flag name, and to `__all__`:

```python
BUILTIN_DETECTORS: dict[str, type[Detector]] = {
    ...
    "vehicle": VehicleDetector,
}
```

Add the same flag to `DetectorToggles` in `src/agentleak/core/config.py`
(`vehicle: bool = True`), so that `agentleak.yaml` can switch it off.

The built-in PII detector already recognises VINs. The example uses a temporary
registry to show the teaching detector in isolation for one run.

```python
from unittest.mock import patch

with patch.dict(BUILTIN_DETECTORS, {"vehicle": VehicleDetector}, clear=True):
    result = AgentLeakRunner().analyze(trace)
```

## Step 4. Test both directions

Add tests to `tests/test_detectors.py` (or a new `tests/test_<name>.py`). The
example's `self_check()` shows the four groups to cover:

| Group | In the example |
| --- | --- |
| Values that must be found | a valid VIN in a sentence |
| The weaker path, and its lower confidence | a VIN with a wrong check digit, found only after the label `VIN:` |
| Look-alikes that must not be found | 17 digits, 17 letters, a longer run of the same alphabet, ordinary prose |
| Malformed input to the validator | empty string, superscript digits, 16 characters, excluded letters |

Then check the detector inside a trace, as `demo()` does: the value arrives on
`tool_response` (a source, not a leak), leaves on `tool_call` (a leak), and the
final answer stays clean. Use `result.leaked_findings()` and assert on the
channel and the level.

Use synthetic values only. A value shaped like a live credential must be
built at run time in the test (for example by joining two halves), because
GitHub push protection rejects the literal.

## Step 5. Run the checks

```bash
pytest tests/test_detectors.py tests/test_stability_contract.py
python scripts/detection_quality.py          # recall and false positives on the labelled corpus
ruff check .
mypy src/agentleak/
pytest
```

A new detector usually changes the score of some bundled scenario, because it
finds something the others did not. `tests/test_stability_contract.py` then
fails on the golden reports. That is expected. Look at the difference, confirm
that each new finding is correct, run
`python scripts/stability_snapshot.py --update`, and list the scenarios whose
score moved in the pull request description, with the old and the new value.

## Step 6. Open the pull request

Say in the description:

- the specification you implemented (name, version or date read, link), and
  that no code or data was copied from another implementation, or the licence
  of what was reused;
- the data type, its level and why;
- what the detector does not cover (countries, formats, languages);
- the before and after score of every bundled scenario that moved.

The example names no specification because none was read to write it. It
would not be accepted as it is; issue 1 in
[good-first-issues.md](good-first-issues.md) is to turn it into a real one.
