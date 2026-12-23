# CycloneDX JSON schemas (vendored for tests)

These four files are unmodified copies from the CycloneDX specification
repository, used only by `tests/test_attest_cyclonedx.py` to validate the
output of `agentleak attest --format cyclonedx`. They are not shipped in the
wheel.

- Source: https://github.com/CycloneDX/specification, directory `schema/`
- Commit: 52dc6af1178c975df9b4e880ed34fee682daa7de (2026-12-10)
- Licence: Apache-2.0 (see `LICENSES/Apache-2.0.txt`)
- Copyright: OWASP Foundation and the CycloneDX contributors

| File | SHA-256 |
|---|---|
| `bom-1.7.schema.json` | `73308edec3ab2d38bfffd993e96a042b594314143b6971a6e9ed98bbb6bd76ce` |
| `cryptography-defs.schema.json` | `0f551d632ed351ffdadfec6f3f4c0583d80f5d21fe9e7abeea310578f0fd3eb5` |
| `jsf-0.82.schema.json` | `8bae002c25e723db7ee1f26afde680ae1a2b1a8f6b4b4b0fd65dc3becb090aae` |
| `spdx.schema.json` | `4b345e2329f209f34e960ae2a8e7cb46a166907e6a45e94978565925dc47b359` |
