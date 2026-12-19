# Proposal

## Why

`hull-slate` pins OpenCode 2.4.4. Upstream has published newer Linux releases that can be taken once the admission and provider compatibility evidence is current.

## What Changes

- Move OpenCode from `2.4.4` to 2.5.1 as fallback or 2.6.4 and later once admitted, subject to the update admission policy.
- Update `OPENCODE_VERSION` and both Linux archive URLs and SHA-256 values in `Containerfile`. Bind the selected CLI, evidence and revision to `agent/policies/default.json` and refresh the wrapper's current notes, changelog and parity record.
- Link the wrapper's existing pinned-input procedure to the family admission policy.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None. Existing requirements cover the maintenance change.

## Impact

- Affected repository — `hull-slate`. The wrapper owns its CLI inputs, provider policy and evidence. The existing narrower traffic policy covers the existing OpenCode provider profiles. Upgrading the CLI also changes the build and qualification identity.
- On an authorized operator host, perform the maintenance rebuild and setup or qualification as applicable, and record authenticated and interactive behavior separately. Sync the wrapper-owned parity row using the family procedure.
