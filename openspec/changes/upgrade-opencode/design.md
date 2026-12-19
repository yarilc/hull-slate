# Design

## Context

The wrapper owns its CLI inputs, provider policy and evidence. The existing narrower traffic policy covers the existing OpenCode provider profiles. Upgrading the CLI also changes the build and qualification identity. See `proposal.md` for the affected input.

## Goals / Non-Goals

**Goals**

- Select and verify an admitted release of OpenCode.
- Preserve the existing acceptance contracts that the updated input serves.

**Non-Goals**

- Unrelated pin changes or publication outside the existing release procedure.

## Decisions

1. **Admission and evidence.** Use the family update admission policy in `hull-core/docs/propagation.md` before editing the pin. The December 19 availability check is a baseline for review. Record the check time, source publication times, any exclusions, package and advisory findings, and the decision in the owning repository's `docs/validation.md`. Exclude 2.6.0, 2.6.1 and 2.6.3 while the younger core regression fix is required by policy. Check the 2.6.4 window from about 23:31 UTC on December 19 and verify `SHA256SUMS` for both Linux arches. The known advisory fixed in 2.2.6 does not include 2.4.4 in its affected range.
2. **Update scope.** Verify default standalone startup, headless inference, provider catalog and profile inventory. Test the restored use of non-default context limits in the regular CLI case while keeping the existing standalone handling. Use the existing pin and policy sources as the source of truth for version checks.
3. **Integration and rollout.** Use the wrapper's existing image maintenance flow. Refresh version-bound setup evidence after a rebuild and distinguish session checks from the later host follow-up.

## Risks / Trade-offs

- A new host, runtime requirement or regression can invalidate the qualification evidence → keep the old pin when compatibility cannot be established, or revise the scope with a reviewed spec delta before allowing new traffic.

## Migration Plan

1. Verify the source and artifact identity before selecting the candidate.
2. Stage the scoped changes and run the applicable session checks before treating the candidate as usable.
3. If validation finds a regression, retain the previous pin and record the failure. If a candidate image or kit was already installed for a smoke run, revert to the last verified installation through its existing rollback or registration procedure.

## Upstream Sources

- [OpenCode 2.6.4 release](https://github.com/anomalyco/opencode/releases/tag/v2.6.4) and [OpenCode security advisories](https://github.com/anomalyco/opencode/security/advisories)
