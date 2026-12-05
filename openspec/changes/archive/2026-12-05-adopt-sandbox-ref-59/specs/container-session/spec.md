# Spec Delta

## ADDED Requirements

### Requirement: A released name is created once more
When create fails without publishing a container ID and the engine then reports the name absent, the wrapper SHALL create the same name once more within its bounded attempts. A second such failure for that name SHALL be reported with that attempt's diagnostics and status. A name the engine cannot confirm absent, because the lookup timed out or failed, SHALL NOT be retried. A name whose ownership lookup fails SHALL count as released only when a second existence lookup reports it absent.

#### Scenario: Colliding container removed before the lookup
- **WHEN** create fails because another session's container holds the name, and that container is removed before the wrapper's existence lookup
- **THEN** the wrapper creates the same name once more and starts the session, without deleting another container

#### Scenario: Failure unrelated to the name
- **WHEN** create fails for the same name twice without publishing an ID, and the name is absent after each failure
- **THEN** the wrapper has run create exactly twice and reports the second attempt's diagnostics once, with its status

#### Scenario: Name taken again before the retry
- **WHEN** the second create of a released name fails and the name now holds another session's container
- **THEN** the wrapper tries the next numeric name

#### Scenario: Existence lookup fails
- **WHEN** create fails and the existence lookup times out or exits with an engine error
- **THEN** the wrapper reports the create failure with its status after one create

#### Scenario: Name removed between the lookups
- **WHEN** create fails, the existence lookup finds the name, its ownership lookup fails, and a second existence lookup reports the name absent
- **THEN** the wrapper creates the same name once more

## MODIFIED Requirements

### Requirement: Restricted launches require current local qualification
Before ordinary offline, mirror or provider execution, the wrapper SHALL validate a protected successful qualification report matching the effective launch inputs and current Linux boot, using the resolved mode including OpenCode's provider default. A protected managed launch SHALL run the fixed gate if matching evidence is absent. Direct manual launches without evidence SHALL stop with qualification guidance. Per-launch enforcement checks remain mandatory, and unrestricted launches and help skip it.

#### Scenario: Changed environment or artifacts
- **WHEN** a managed restricted launch has a different eligible boot, engine, code, launcher core or agent part, image, mode, profile, policy or hardening identity
- **THEN** the bootstrap runs the credential-free gate using the effective identity and starts OpenCode only after it succeeds
- **AND** the current report identifies what actually passed

#### Scenario: No matching report for a direct manual launch
- **WHEN** an operator starts a manually prepared restricted installation with no current report outside the managed bootstrap
- **THEN** ordinary restricted startup fails before application execution and requests `--container-qualify`
- **AND** changing environment variables never suppresses that failure

#### Scenario: Missing prerequisites or unsafe evidence
- **WHEN** required prepared assets are missing or ineligible, the qualification report path is unsafe, or an existing report for the current identity is invalid
- **THEN** startup fails before application execution with a diagnostic and no unrestricted fallback
- **AND** bootstrap does not repair permissions or replace unsafe evidence

#### Scenario: Gate fails during bootstrap
- **WHEN** a managed restricted launch cannot complete all mandatory gate checks for its effective identity
- **THEN** startup reports the failed qualification, cleans up owned gate resources, and never starts OpenCode

#### Scenario: Concurrent launches require the same evidence
- **WHEN** two managed launches need new reusable evidence for the same identity in the same release
- **THEN** one runs the gate at a time and the other checks for its successful report before running a gate of its own

#### Scenario: Default mode is qualified as provider
- **WHEN** `OPENCODE_CONTAINER_NETWORK` is unset and the provider settings are present
- **THEN** the launcher and every Python helper check or qualify the provider report for the active OpenCode provider profile

#### Scenario: Matching evidence
- **WHEN** a trusted complete report matches the effective restricted workflow and all per-launch checks pass
- **THEN** OpenCode starts with its existing argument, stdin, terminal and exit-status semantics
- **AND** a locally qualified combination without release acceptance is visibly identified as not release-measured

#### Scenario: Explicit qualification operation
- **WHEN** the operator runs `--container-qualify` without a current report
- **THEN** only the protected gate fixtures run through normal confinement and resource preparation
- **AND** no supplied application command or writable fixture can execute through the report-check exception

#### Scenario: No restricted session is requested
- **WHEN** the operator invokes help, a host management command that starts no session, or an unrestricted session
- **THEN** startup does not run restricted qualification

#### Scenario: Missing or stale mirror qualification
- **WHEN** a restricted mirror launch has no current qualified report
- **THEN** managed bootstrap runs the fixed mirror gate before OpenCode starts, or a direct manual launch stops and requests explicit qualification
- **AND** failure leaves the mirror launch blocked

#### Scenario: Explicit mirror mode requires qualification
- **WHEN** an operator launches directly outside managed bootstrap with `OPENCODE_CONTAINER_NETWORK=mirror` and no matching mirror qualification report
- **THEN** startup fails before application execution and requests `--container-qualify`

### Requirement: Qualification binds agent hardening settings
The qualification identity of a restricted installation SHALL include agent capability and no-new-privileges settings, selected memory/CPU/process budgets, enforced agent and proxy budgets determined by delegated engine controllers, each process budget enforcement mechanism (cgroup controller, process rlimit, or none), and session lifetime. Different effective settings SHALL require new qualification evidence before OpenCode executes.

#### Scenario: Budget changed after qualification
- **WHEN** an installation was qualified with default budgets and the operator launches through the managed command with `OPENCODE_CONTAINER_PIDS_LIMIT=2048`
- **THEN** the managed bootstrap qualifies the effective 2048-process budget and starts OpenCode only after qualification succeeds

#### Scenario: Direct manual launch with changed budget
- **WHEN** an operator starts a direct manual restricted launch outside managed bootstrap with `OPENCODE_CONTAINER_PIDS_LIMIT=2048`
- **THEN** the qualification check reports mismatched evidence and OpenCode does not start

#### Scenario: Matching settings
- **WHEN** the operator qualifies and launches with the same budgets and lifetime
- **THEN** the qualification check accepts the report

#### Scenario: Controller delegation changed after qualification
- **WHEN** an installation was qualified while `cpu` was not delegated and the engine later delegates `cpu`
- **THEN** the previous report does not qualify the new enforcement configuration and startup requires a new successful gate

#### Scenario: Process budget mechanism changed after qualification
- **WHEN** an installation was qualified with the agent process budget on the process rlimit fallback and the engine later delegates `pids`
- **THEN** the previous report does not qualify the new enforcement configuration and startup requires a new successful gate

### Requirement: First-user setup guidance

README, wrapper help and setup guidance SHALL name `--container-setup` as the first step for new users, `--container-install` as the Windows installation entry, and `--container-advanced-setup` for explicit mode and identity choices. They SHALL explain the managed launcher and the explicit operator alternative. They SHALL state that provider is the default mode, and that offline and mirror sessions cannot reach any model provider.

#### Scenario: User follows first-run guidance

- **WHEN** a new user reads the help or the README
- **THEN** they find how to run setup and then use its managed launcher
- **AND** they learn that offline has no external access, mirror mode serves approved dependency reads, and neither falls back to unrestricted

#### Scenario: Operator chooses a mode explicitly

- **WHEN** an operator reads the guidance
- **THEN** it explains that `OPENCODE_CONTAINER_NETWORK` selects offline, mirror, provider or unrestricted, that builds need `OPENCODE_CONTAINER_MAINTENANCE=1`, and that selecting a mode does not prove restricted readiness
