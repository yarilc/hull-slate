# Proposal

## Why

OpenCode adopts `sandbox-ref-37`, whose read-only mirror cannot fully resolve public Go modules with checksum database verification and narrow module prefixes. Adopting `sandbox-ref-38` fixes that flow and makes the shipped language mirrors and toolchain guidance discoverable to operators and agents.

## What Changes

- Propagate `sandbox-ref-38` from `sandbox-container`. The dry run identified 13 updates and four new shared files.
- Support a separate verified HTTPS Go checksum database origin and answer strict-ancestor Go discovery probes locally. Keep module-prefix enforcement for downloads and checksum lookups, with verification enabled on the client.
- Add opt-in `maven-central`, `pypi`, `npm` and `crates-io` mirror profiles. Keep warnings for unknown workspace selections and silently omit uninstalled names suggested only by default toolchains.
- Document the matching profile names in the five language toolchain recipes and expose their guidance through `--container-toolchain add` and the generated `/toolchains/toolchains.md`.
- Refresh prepared installations and their proxy images so qualification covers the new mirror code. A Go profile with `sumdb` requires compatible releases in the wrappers sharing its library.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `dependency-mirror` covers the opt-in language profiles, Go checksum routing and discovery, and missing-profile diagnostics.
- `toolchain-library` covers catalog profile suggestions and the mirror settings shown to operators and agents.

## Impact

The adoption changes shared mirror, setup, toolchain catalog and test files. OpenCode owns its reference manifest, operator documentation, validation record and OpenSpec deltas. The runtime still uses OpenCode 1.19.5 and OpenSpec 2.0.0. The working session is the acceptance environment. The reference validators are used for follow-up after closure.
