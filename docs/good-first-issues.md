# Starter issues

Check the [open issues on GitHub](https://github.com/yagobski/agentleak/issues)
before starting work. Version 0.33.0 shipped the other items from this list.

Before you start: [CONTRIBUTING.md](../CONTRIBUTING.md) for the setup,
[AGENTS.md](../AGENTS.md) for the map of the code, and
[stability.md](stability.md) for what must not change by accident. Every
change needs a test that fails without it. Use synthetic data only.

Sizes: **S** is an hour or two, **M** is an afternoon, **L** is a day or more.

## Show the score version in the web interface (M)

The run view does not show `score_version` or `agentleak_version`
(`src/agentleak/web/frontend/src/features/ResultSummary.tsx`; types in
`src/agentleak/web/frontend/src/lib/api.ts`).

- Show both in the summary's details, and nothing for older runs that lack
  the keys.
- Done when: a vitest spec in `src/agentleak/web/frontend/src/test/` covers
  both cases and `npm run build` passes. Ask in the issue who rebuilds the
  committed bundle.

## End a proxy session promptly after an oversize server line (M)

`McpProxy.run` (`src/agentleak/mcp_proxy.py`) stops the server when it sends a
line over the bound, but the main loop keeps waiting for the client's next
line before it returns.

- Make the main loop notice that the reader has stopped (for example by
  closing the proxy's side of the client stream, or a flag checked after each
  line), without adding a busy loop.
- Done when: a test in `tests/test_bounded_io.py` keeps the client's stdin
  open and the proxy still exits within a few seconds.
