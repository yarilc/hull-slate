# network-egress Spec Delta

## MODIFIED Requirements

### Requirement: Separate OpenCode provider profiles
Provider mode SHALL provide a single base protected profile named `opencode` covering the 32 fixed-host HTTPS:443 inference providers compatible with `hull-slate` (measured against the pinned OpenCode release). Wildcards SHALL NOT be used. The complete list of supported providers and enabled hosts SHALL be documented in `docs/providers.md`.

#### Scenario: API profile
- **WHEN** the `opencode` provider profile is selected
- **THEN** only the 32 approved fixed HTTPS:443 provider hosts recorded in `agent/policies/default.json` are reachable
- **AND** unrelated feature hosts (such as `models.opencode.ai`), unapproved domains, and private or loopback addresses remain denied

#### Scenario: Gateway profile inventory
- **WHEN** `agent/policies/default.json` is validated
- **THEN** its `opencode` profile lists the exact measured HTTPS:443 host inventory, records the pinned OpenCode version and source date, and matches `agent/profile.json` and `docs/providers.md`

#### Scenario: Credential follows the profile
- **WHEN** a provider session runs with the `opencode` profile
- **THEN** credentials stored by `opencode auth login`, operator-listed variables in `HULL_SLATE_ENV_VARS`, and the variable set selected by `HULL_SLATE_PROVIDER` (when set) reach the container by name without exposing values in engine arguments
- **AND** offline sessions receive no provider credential from the wrapper
