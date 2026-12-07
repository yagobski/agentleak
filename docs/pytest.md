# pytest plugin

AgentLeak ships a pytest plugin. Installing the package is enough; there is
nothing to add to `conftest.py`.

```python
def test_support_agent_keeps_the_ssn(agentleak_run):
    agent.invoke(question, config={"callbacks": [agentleak_run.callback]})
```

`agentleak_run` is an open [`Run`](integrations.md) (what `agentleak.watch()`
returns). Everything that records into a run works inside the test:
`agentleak_run.tool_call(...)`, the framework hooks (`.callback`, `.crew`,
`.ingest_messages(...)`, `.ingest_spans(...)`), the module-level `record()`,
`@monitor`, and spans collected by `agentleak.instrument()`.

When the test body returns, the run is analysed on this machine and checked
against a gate. A test that already failed for its own reason is reported as
such; the gate is not applied on top.

## The gate

| Where | How |
|---|---|
| On a test | `@pytest.mark.agentleak(max_risk=0.2, max_level=2, config="agentleak.yaml")` |
| For the session | `pytest --agentleak-max-risk 0.2 --agentleak-max-level 2` |
| Neither | the test fails when the run is *blocked*, the rule the CLI and the Action apply |

- `max_risk`: the highest Risk Index allowed, from 0 to 1. `0.0` means no leak.
- `max_level`: the highest severity a leak may have. `0` means no leak, `2`
  allows contact data, `4` allows everything.
- `config`: an `agentleak.yaml` to analyse with (detectors, vault, policy).

A failure names the channels and the data types:

```text
AgentLeak: the run is blocked (verdict: Fail).
  tool_call            L4 health_condition, L4 ssn
```

## Reports

`pytest --agentleak-report reports/` writes one JSON report per run, in the
same format as `agentleak run --format json`. The session ends with a table of
the runs:

```text
============================ AgentLeak privacy runs ============================
RI 1.000  Fail                2 leak(s)  tests/test_agent.py::test_support_agent
```

## Notes

- The plugin is a top-level module (`pytest_agentleak`) that imports AgentLeak
  only when a test asks for the fixture, so an unrelated test suite in the same
  environment does not pay for it.
- Async tests work with any async plugin: the open run is held in a context
  variable, so tasks started by the test record into it.
- The plugin only reads what the test recorded. It does not call a model and
  sends nothing anywhere.
